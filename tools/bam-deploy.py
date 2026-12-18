#!/usr/bin/env python3
"""BAM v0.9.38.14 — unified, conservative FRESH install for GNOME/Bazzite.

Stages persistent pool, app, systemd unit, launcher and GNOME autostart
without starting services or restarting audio. Refuses to replace an
existing installation. No sudo. --rollback only removes verified-owned files.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

VERSION = "0.9.39"
BASE = Path(__file__).resolve().parents[1]
HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
STATE = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state")
APP = DATA / "bam-mixer-v0938"
POOL = CONFIG / "pipewire/pipewire-pulse.conf.d/96-bam-fixed-sinks.conf"
UNIT = CONFIG / "systemd/user/bam-mixer-v0938.service"
LAUNCHER = HOME / ".local/bin/bam-mixer-v0938"
DESKTOP = DATA / "applications/io.github.bam.AudioMixer.v0938.desktop"
AUTOSTART = CONFIG / "autostart/io.github.bam.AudioMixer.v09389-after-login.desktop"
STARTUP = DATA / "bam-startup-v09389/startup.py"
MANIFEST = STATE / "bam-unified-installer/manifest.json"
SERVICE = "bam-mixer-v0938.service"
LEGACY_PREFIXES = ("bam-rust-", "bam-audio", "bam-mixer-v0937", "bam-mixer-boot-")
REQUIRED = ("backend/core.py", "backend/server.py", "backend/manager.py",
            "ui/bam_ui.py", "ui/bam_transport.py", "startup/startup.py",
            "pool/configuracao-exemplo.conf")
def deploy_paths():
    return (APP, POOL, UNIT, LAUNCHER, DESKTOP, AUTOSTART, STARTUP)


class InstallError(RuntimeError):
    pass


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def command(*args):
    try:
        return subprocess.run(args, text=True, capture_output=True, timeout=12)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InstallError("Comando indisponível: " + " ".join(args)) from exc


def desired():
    service = (
        "[Unit]\nDescription=BAM Mixer v0.9.38 independent pool controller\n"
        "After=pipewire-pulse.service wireplumber.service\n"
        "Wants=pipewire-pulse.service wireplumber.service\n"
        "StartLimitIntervalSec=120\nStartLimitBurst=1\n\n"
        "[Service]\nType=simple\n"
        f'ExecStart=/usr/bin/python3 "{APP}/backend/server.py"\n'
        "Restart=no\nTimeoutStopSec=20s\nUMask=0077\n"
        "NoNewPrivileges=true\n\n[Install]\nWantedBy=default.target\n"
    )
    launcher = (
        "#!/bin/sh\n# BAM 0.9.38.14 — GNOME login or manual\n"
        f'exec /usr/bin/python3 "{STARTUP}" "$@"\n'
    )
    desktop = (
        "[Desktop Entry]\nType=Application\nName=BAM Mixer\n"
        "Comment=Monitor/Stream audio mixer (PipeWire)\n"
        f'Exec="{LAUNCHER}"\nTerminal=false\n'
        "Categories=AudioVideo;Audio;Mixer;\nStartupNotify=true\n"
    )
    autostart = (
        "[Desktop Entry]\nType=Application\n"
        "Name=BAM Mixer (GNOME, apos login)\n"
        "Comment=Start BAM only after the GNOME session is available\n"
        f'Exec="{LAUNCHER}" --after-login\n'
        "OnlyShowIn=GNOME;\nTerminal=false\nNoDisplay=true\n"
        "X-GNOME-Autostart-enabled=true\n"
    )
    return {
        POOL: (BASE / "pool/configuracao-exemplo.conf").read_bytes(),
        UNIT: service.encode(),
        LAUNCHER: launcher.encode(),
        DESKTOP: desktop.encode(),
        AUTOSTART: autostart.encode(),
        STARTUP: (BASE / "startup/startup.py").read_bytes(),
    }


def unit_enabled(unit):
    p = command("systemctl", "--user", "is-enabled", unit)
    return p.stdout.strip() in ("enabled", "enabled-runtime", "linked", "linked-runtime")


def active_legacy():
    p = command("systemctl", "--user", "list-units", "--all", "--plain",
                "--no-legend", "--type=service", "--type=timer")
    if p.returncode:
        raise InstallError("Não foi possível consultar serviços do usuário")
    found = []
    for line in p.stdout.splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue
        name, _, active, _ = fields[:4]
        if name.startswith(LEGACY_PREFIXES) and active in ("active", "activating", "reloading"):
            found.append(name)
    return found


def preflight():
    if os.geteuid() == 0:
        raise InstallError("Execute sem sudo")
    if MANIFEST.exists() or MANIFEST.is_symlink():
        raise InstallError("Manifesto de outra instalação presente: " + str(MANIFEST))
    for name in REQUIRED:
        file = BASE / name
        if file.is_symlink() or not file.is_file():
            raise InstallError("Fonte ausente ou link simbólico: " + name)
    occupied = [str(p) for p in deploy_paths() if p.exists() or p.is_symlink()]
    if occupied:
        raise InstallError("Instalação existente detectada; não sobrescrever: " + ", ".join(occupied))
    if unit_enabled(SERVICE):
        raise InstallError("Serviço atual está habilitado; não duplicar inicialização")
    active = command("systemctl", "--user", "is-active", SERVICE)
    if active.stdout.strip() in ("active", "activating", "reloading"):
        raise InstallError("API BAM já está em execução")
    legacy = active_legacy()
    if legacy:
        raise InstallError("Serviços legados ativos: " + ", ".join(legacy))
    conflicts = []
    for folder in (CONFIG / "pipewire", Path("/etc/pipewire")):
        paths = [folder / "pipewire-pulse.conf"] + list((folder / "pipewire-pulse.conf.d").glob("*.conf"))
        for path in paths:
            if not path.is_file() or path.stat().st_size > 1048576:
                continue
            data = path.read_text(encoding="utf-8", errors="replace")
            if "sink_name=bam_" in data:
                conflicts.append(str(path))
    if conflicts:
        raise InstallError("Outra configuração já declara pool BAM: " + ", ".join(conflicts))
    return True


def atomically_new(path, raw, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def stage_app():
    APP.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=".bam-unified-stage-", dir=APP.parent))
    try:
        for name in ("backend", "ui"):
            shutil.copytree(BASE / name, temp / name)
        shutil.copyfile(BASE / "bam.png", temp / "bam.png")
        (temp / "VERSION").write_text(VERSION + "\n", encoding="utf-8")
        os.rename(temp, APP)  # must be same filesystem, destination absent
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def apply():
    preflight()
    data = desired()
    installed = []
    try:
        stage_app()
        installed.append(APP)
        for path, raw in data.items():
            atomically_new(path, raw, 0o700 if path in (LAUNCHER, STARTUP) else 0o600)
            installed.append(path)
        manifest = {"version": VERSION,
                    "files": {str(p): digest(raw) for p, raw in data.items()},
                    "app_files": app_hashes()}
        atomically_new(MANIFEST, (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode(), 0o600)
        reload_result = command("systemctl", "--user", "daemon-reload")
        if reload_result.returncode:
            raise InstallError("systemd daemon-reload falhou")
    except Exception:
        # Only remove paths we created, and never touch an unexpected file.
        for path in reversed(installed):
            if path == APP:
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        if MANIFEST.is_file():
            MANIFEST.unlink()
        raise
    print("BAM instalado sem iniciar áudio, serviços ou UI.")
    print("Pool 9/9 será carregado no próximo início do pipewire-pulse.")
    print("GNOME iniciará BAM após o login (+10 segundos); serviço systemd não habilitado.")
    print("Antes de reiniciar, guarde backup portátil dos seus perfis fora do disco.")
    return 0


def app_hashes():
    result = {}
    for path in sorted(APP.rglob("*")):
        if path.is_symlink():
            raise InstallError("Arquivo de aplicativo é link simbólico")
        if path.is_file():
            result[str(path.relative_to(APP))] = digest(path.read_bytes())
    return result


def rollback():
    if os.geteuid() == 0:
        raise InstallError("Execute sem sudo")
    if MANIFEST.is_symlink() or not MANIFEST.is_file():
        raise InstallError("Manifesto ausente ou inválido")
    record = json.loads(MANIFEST.read_text())
    if record.get("version") != VERSION or not isinstance(record.get("files"), dict):
        raise InstallError("Manifesto não corresponde a esta versão")
    if unit_enabled(SERVICE):
        raise InstallError("Serviço habilitado; desabilite manualmente antes da reversão")
    active = command("systemctl", "--user", "is-active", SERVICE)
    if active.stdout.strip() in ("active", "activating", "reloading", "deactivating"):
        raise InstallError("Pare o BAM antes de reverter")
    data = desired()
    for path, raw in data.items():
        if path.is_symlink() or not path.is_file() or digest(path.read_bytes()) != record["files"].get(str(path)) or digest(raw) != record["files"].get(str(path)):
            raise InstallError("Arquivo modificado; não apagar: " + str(path))
    if APP.is_symlink() or not APP.is_dir() or app_hashes() != record.get("app_files"):
        raise InstallError("Aplicativo modificado; não apagar")
    for path in data:
        path.unlink()
    shutil.rmtree(APP)
    MANIFEST.unlink()
    command("systemctl", "--user", "daemon-reload")
    print("Arquivos pertencentes a esta instalação removidos.")
    print("Configurações pessoais mantidas; reinicie a sessão de áudio antes de novo pool.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="BAM unified fresh Bazzite installer")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--install-fresh", action="store_true")
    group.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    try:
        if args.rollback:
            return rollback()
        preflight()
        if args.check:
            print("PRÉ-CHECAGEM OK: ambiente livre para instalação limpa.")
            print("Instalação apenas será feita com --install-fresh.")
            return 0
        return apply()
    except (InstallError, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print("BAM installer:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
