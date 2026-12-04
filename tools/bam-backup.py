#!/usr/bin/env python3
"""BAM portable profile export/import. Stdlib only; no audio or PipeWire changes.

Only allowlisted JSON configuration is archived. Never archive runtime module
IDs, sockets, caches, executable code or arbitrary user filesystem paths.
"""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

VERSION = "0.9.38.13"
FILES = ("channels.json", "audio.json", "known-apps.json")
MAX_FILE = 1024 * 1024
MAX_ARCHIVE = 4 * 1024 * 1024
SLOTS = {"browser", "music", "system", "game", "aux_1", "aux_2", "aux_3", "aux_4"}
APP_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,100}$")
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "bam-mixer-v0938"


class BackupError(RuntimeError):
    pass


def json_bytes(obj):
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def parse_config(name, raw):
    if len(raw) > MAX_FILE:
        raise BackupError("Arquivo de configuração muito grande: " + name)
    try:
        obj = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise BackupError("JSON inválido: " + name) from exc
    if not isinstance(obj, dict):
        raise BackupError("Estrutura inválida: " + name)
    if name == "channels.json":
        if type(obj.get("schema")) is not int or obj["schema"] != 1:
            raise BackupError("Schema de canais incompatível")
        channels = obj.get("channels")
        if not isinstance(channels, dict) or len(channels) > 8:
            raise BackupError("Canais inválidos")
        used, members = set(), set()
        for key, profile in channels.items():
            if not isinstance(key, str) or not APP_ID.fullmatch(key) or not isinstance(profile, dict):
                raise BackupError("Identificador/perfil inválido")
            slot = profile.get("slot")
            if slot not in SLOTS or slot in used:
                raise BackupError("Slot duplicado ou ausente: " + key)
            used.add(slot)
            name_value = profile.get("name")
            if not isinstance(name_value, str) or not 1 <= len(name_value.strip()) <= 64:
                raise BackupError("Nome de canal inválido")
            apps = profile.get("apps", [])
            if not isinstance(apps, list) or len(apps) > 8:
                raise BackupError("Lista de aplicativos inválida")
            for app in apps:
                if not isinstance(app, str) or not APP_ID.fullmatch(app) or app in members:
                    raise BackupError("Aplicativo inválido/duplicado")
                members.add(app)
            for field in ("monitor_volume", "stream_volume"):
                if type(profile.get(field)) is not int or not 0 <= profile[field] <= 100:
                    raise BackupError("Volume inválido: " + field)
            for field in ("enabled", "stream_enabled"):
                if type(profile.get(field)) is not bool:
                    raise BackupError("Estado inválido: " + field)
    elif name == "audio.json":
        masters = obj.get("masters")
        if not isinstance(masters, dict):
            raise BackupError("Masters ausentes")
        for field in ("monitor", "stream"):
            if type(masters.get(field)) is not int or not 0 <= masters[field] <= 100:
                raise BackupError("Master inválido: " + field)
        target = obj.get("monitor_output")
        if target is not None and (not isinstance(target, str) or not 1 <= len(target) <= 256):
            raise BackupError("Saída Monitor inválida")
    elif name == "known-apps.json":
        if obj.get("schema") != 1 or not isinstance(obj.get("apps"), dict) or len(obj["apps"]) > 256:
            raise BackupError("Histórico de aplicativos inválido")
        for key, value in obj["apps"].items():
            if not isinstance(key, str) or not APP_ID.fullmatch(key) or not isinstance(value, str) or len(value) > 128:
                raise BackupError("Histórico de aplicativos incompatível")
    return obj


def read_local(name):
    path = CONFIG / name
    if path.is_symlink():
        raise BackupError("Link simbólico proibido: " + str(path))
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > MAX_FILE:
        raise BackupError("Arquivo inválido: " + str(path))
    raw = path.read_bytes()
    parse_config(name, raw)
    return raw


def exported(output):
    if output.exists() or output.is_symlink():
        raise BackupError("Arquivo de destino já existe; não sobrescrever.")
    if not output.parent.is_dir() or output.parent.is_symlink():
        raise BackupError("Escolha um diretório existente e seguro para o backup.")
    contents = {name: read_local(name) for name in FILES}
    contents = {name: raw for name, raw in contents.items() if raw is not None}
    if "channels.json" not in contents:
        raise BackupError("Não encontrei channels.json. Backup interrompido.")
    manifest = {"format": "bam-portable-profile", "schema": 1,
                "created_by": VERSION,
                "files": {name: hashlib.sha256(raw).hexdigest() for name, raw in contents.items()}}
    fd, temporary = tempfile.mkstemp(prefix=".bam-export-", dir=output.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", json_bytes(manifest))
                for name, raw in contents.items():
                    archive.writestr(name, raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.link(temporary, output)  # no overwrite on race
    finally:
        Path(temporary).unlink(missing_ok=True)
    print("Backup portátil criado:", output)
    print("Conteúdo:", ", ".join(contents))
    print("Guarde uma cópia fora do disco que pretende formatar.")
    return 0


def inspect(archive_path):
    if archive_path.is_symlink() or not archive_path.is_file() or archive_path.stat().st_size > MAX_ARCHIVE:
        raise BackupError("Arquivo de backup inválido, grande ou link simbólico.")
    with zipfile.ZipFile(archive_path, "r") as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise BackupError("ZIP contém nomes duplicados.")
        if not names or "manifest.json" not in names or any(n not in (*FILES, "manifest.json") for n in names):
            raise BackupError("ZIP contém arquivos inesperados.")
        manifest_raw = archive.read("manifest.json")
        if len(manifest_raw) > 8192:
            raise BackupError("Manifesto excessivamente grande.")
        manifest = json.loads(manifest_raw)
        if not isinstance(manifest, dict) or manifest.get("format") != "bam-portable-profile" or manifest.get("schema") != 1:
            raise BackupError("Formato de backup não reconhecido.")
        digests = manifest.get("files")
        if not isinstance(digests, dict) or "channels.json" not in digests or set(digests) != set(names) - {"manifest.json"}:
            raise BackupError("Manifesto não corresponde aos arquivos.")
        contents = {}
        for name in digests:
            info = archive.getinfo(name)
            if info.file_size > MAX_FILE or info.compress_size > MAX_ARCHIVE:
                raise BackupError("Entrada grande demais: " + name)
            raw = archive.read(name)
            if hashlib.sha256(raw).hexdigest() != digests[name]:
                raise BackupError("Integridade falhou: " + name)
            parse_config(name, raw)
            contents[name] = raw
        return contents


def active_service():
    try:
        p = subprocess.run(["systemctl", "--user", "is-active", "bam-mixer-v0938.service"],
                           capture_output=True, text=True, timeout=5)
        return p.stdout.strip() in ("active", "activating", "deactivating", "reloading")
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BackupError("Não consegui consultar o serviço BAM") from exc


def restore(archive_path, apply=False):
    contents = inspect(archive_path)
    existing = {name: read_local(name) for name in contents}
    collisions = [name for name, value in existing.items() if value is not None]
    print("Backup validado:", ", ".join(contents))
    print("Destino:", CONFIG)
    print("Arquivos existentes (NÃO serão sobrescritos):", ", ".join(collisions) or "nenhum")
    if collisions:
        raise BackupError("Restauração bloqueada: arquivos atuais existem. Preserve-os e faça a migração manual.")
    if not apply:
        print("PRÉ-CHECAGEM OK; use --restore para instalar os perfis.")
        return 0
    if active_service():
        raise BackupError("Pare o controlador BAM antes de restaurar: systemctl --user stop bam-mixer-v0938.service")
    if CONFIG.is_symlink():
        raise BackupError("Diretório de configuração é link simbólico.")
    CONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
    created = []
    try:
        for name, raw in contents.items():
            path = CONFIG / name
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            created.append(path)
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
    except Exception:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    print("Perfis restaurados. A seleção de Monitor pode precisar ser refeita se a saída física mudou.")
    print("Instale o pool e inicie o BAM separadamente. Nenhum serviço foi reiniciado.")
    return 0


def main():
    p = argparse.ArgumentParser(description="BAM v0.9.38.13 — backup portátil de perfis")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--export", type=Path, metavar="ARQUIVO.zip")
    g.add_argument("--check", type=Path, metavar="ARQUIVO.zip")
    g.add_argument("--restore", type=Path, metavar="ARQUIVO.zip")
    args = p.parse_args()
    try:
        if os.geteuid() == 0:
            raise BackupError("Execute sem sudo.")
        if args.export is not None:
            return exported(args.export.expanduser().absolute())
        return restore((args.restore or args.check).expanduser().absolute(), apply=args.restore is not None)
    except (BackupError, OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        print("BAM backup:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
