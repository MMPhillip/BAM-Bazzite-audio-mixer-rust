"""Native Linux plugin catalog and per-channel DSP chain *configuration*.

This deliberately does NOT load shared libraries or modify PipeWire. No plugin
is executed until a separate, tested audio-host implementation is available.
All searches are limited to one user-selected folder and its subdirectories.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
import threading

LOCK = threading.RLock()
MAX_ENTRIES = 2000
MAX_CHAIN = 16
FORMATS = {".so": "ladspa", ".clap": "clap", ".vst3": "vst3", ".lv2": "lv2"}
SUPPORTED_DSP = frozenset()  # Catalog only; deliberately no audio host yet.

class PluginError(ValueError):
    pass


def settings_path():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "bam-mixer-v0938/plugins.json"


def _initial():
    return {"schema": 1, "folder": None, "chains": {}, "presets": {}}


def _atomic(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink() or path.parent.is_symlink():
        raise PluginError("Caminho de configurações inseguro")
    fd, temp = tempfile.mkstemp(prefix=".bam-plugins-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o600)
            json.dump(payload, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def read(path=None):
    path = Path(path) if path is not None else settings_path()
    if path.is_symlink():
        raise PluginError("Arquivo de plugins é link simbólico")
    if not path.exists():
        return _initial()
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise PluginError("Configuração de plugins inválida")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise PluginError("Versão da configuração de plugins inválida")
    if not isinstance(data.get("chains"), dict) or not isinstance(data.get("presets"), dict):
        raise PluginError("Cadeias ou presets inválidos")
    if data.get("folder") is not None and not isinstance(data["folder"], str):
        raise PluginError("Pasta de plugins inválida")
    return data


def _folder(path):
    folder = Path(path).expanduser()
    if not folder.is_absolute() or folder.is_symlink() or not folder.is_dir():
        raise PluginError("Selecione uma pasta absoluta existente, sem link simbólico")
    return folder.resolve(strict=True)


def set_folder(folder, path=None):
    target = Path(path) if path is not None else settings_path()
    selected = _folder(folder)
    with LOCK:
        conf = read(target)
        conf["folder"] = str(selected)
        _atomic(target, conf)
    return str(selected)


def _members(folder):
    """Never descend into a symlink, even when it resolves inside the folder."""
    stack = [folder]
    seen = 0
    while stack:
        directory = stack.pop()
        for item in sorted(directory.iterdir(), key=lambda p: p.name.casefold()):
            seen += 1
            if seen > MAX_ENTRIES:
                raise PluginError("Pasta contém entradas demais; limite de segurança excedido")
            if item.is_symlink():
                continue
            yield item
            if item.is_dir() and item.suffix.lower() not in (".lv2", ".vst3"):
                stack.append(item)


def scan(path=None):
    config = read(path)
    selected = config.get("folder")
    if not selected:
        return []
    root = _folder(selected)
    plugins = []
    for entry in _members(root):
        suffix = entry.suffix.lower()
        fmt = FORMATS.get(suffix)
        if not fmt:
            continue
        # LV2 and Linux VST3 are bundles. Never import or execute their code.
        if fmt in ("lv2", "vst3") and not entry.is_dir():
            continue
        if fmt == "lv2" and not (entry / "manifest.ttl").is_file():
            continue
        if fmt in ("ladspa", "clap") and not entry.is_file():
            continue
        rel = entry.relative_to(root).as_posix()
        plugins.append({"id": fmt + ":" + rel, "name": entry.stem,
                        "format": fmt, "path": str(entry),
                        "status": "catalogado; DSP indisponível"})
    return plugins


def _channel(channel):
    if not isinstance(channel, str) or not re.fullmatch(r"ch-[a-z0-9_-]{1,80}", channel):
        raise PluginError("ID de canal inválido")
    return channel


def _chain(data, channel):
    items = data["chains"].get(channel, [])
    if not isinstance(items, list) or len(items) > MAX_CHAIN:
        raise PluginError("Cadeia inválida")
    return items


def add(channel, plugin_id, path=None):
    channel = _channel(channel)
    target = Path(path) if path is not None else settings_path()
    with LOCK:
        available = {p["id"] for p in scan(target)}
        if plugin_id not in available:
            raise PluginError("Plugin fora da pasta selecionada ou não encontrado")
        data = read(target)
        chain = _chain(data, channel)
        if len(chain) >= MAX_CHAIN:
            raise PluginError("Limite de 16 plugins por cadeia")
        # Bypass by default prevents silently claiming an effect is running.
        chain.append({"plugin": plugin_id, "bypass": True})
        data["chains"][channel] = chain
        _atomic(target, data)
        return chain


def bypass(channel, position, enabled, path=None):
    channel = _channel(channel)
    if type(enabled) is not bool or type(position) is not int:
        raise PluginError("Parâmetros inválidos")
    target = Path(path) if path is not None else settings_path()
    with LOCK:
        data = read(target)
        chain = _chain(data, channel)
        if not 0 <= position < len(chain):
            raise PluginError("Posição inválida")
        if not enabled:
            raise PluginError("DSP ainda indisponível; não é possível ativar efeitos")
        chain[position]["bypass"] = True
        _atomic(target, data)
        return chain


def remove(channel, position, path=None):
    channel = _channel(channel)
    if type(position) is not int:
        raise PluginError("Posição inválida")
    target = Path(path) if path is not None else settings_path()
    with LOCK:
        data = read(target)
        chain = _chain(data, channel)
        if not 0 <= position < len(chain):
            raise PluginError("Posição inválida")
        chain.pop(position)
        _atomic(target, data)
        return chain


def save_preset(channel, name, path=None):
    channel = _channel(channel)
    if not isinstance(name, str) or not re.fullmatch(r"[\w -]{1,64}", name):
        raise PluginError("Nome de preset inválido")
    target = Path(path) if path is not None else settings_path()
    with LOCK:
        data = read(target)
        chain = _chain(data, channel)
        data["presets"][name] = [{**entry, "bypass": True} for entry in chain]
        _atomic(target, data)


def load_preset(channel, name, path=None):
    channel = _channel(channel)
    target = Path(path) if path is not None else settings_path()
    with LOCK:
        data = read(target)
        preset = data["presets"].get(name)
        if not isinstance(preset, list) or len(preset) > MAX_CHAIN:
            raise PluginError("Preset ausente ou inválido")
        available = {entry["id"] for entry in scan(target)}
        if any(type(x) is not dict or x.get("plugin") not in available for x in preset):
            raise PluginError("Preset referencia plugin indisponível")
        data["chains"][channel] = [{"plugin": e["plugin"], "bypass": True} for e in preset]
        _atomic(target, data)
        return data["chains"][channel]


def status(path=None):
    data = read(path)
    return {"folder": data.get("folder"), "plugins": scan(path),
            "chains": data["chains"], "presets": sorted(data["presets"]),
            "dsp_enabled": False, "supported_host_formats": [],
            "offline_render_formats": ["ladspa-mono", "ladspa-stereo"]}
