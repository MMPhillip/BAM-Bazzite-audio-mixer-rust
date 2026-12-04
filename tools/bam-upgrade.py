#!/usr/bin/env python3
"""BAM 0.9.38.15: opt-in, reversible in-place APP update.

No PipeWire, systemd, GNOME, service, pool or profile mutations.
User must stop BAM controller and UI first. Previous app is retained in
a persistent state backup; rollback requires hashes from this transaction.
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

VERSION = "0.9.38.15"
BASE = Path(__file__).resolve().parents[1]
HOME = Path.home()
APP = HOME / ".local/share/bam-mixer-v0938"
STATE = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / "bam-upgrade-v0938"
RECORD = STATE / "upgrade-manifest.json"
BACKUP = STATE / "previous-app"
UNIT = "bam-mixer-v0938.service"
MANAGED = ("backend", "ui", "VERSION")
MAX_FILES = 500
MAX_BYTES = 20 * 1024 * 1024


class UpgradeError(RuntimeError):
    pass


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def inventory(root):
    if root.is_symlink() or not root.is_dir():
        raise UpgradeError("Diretório BAM inválido ou link simbólico: " + str(root))
    files = {}
    size = 0
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise UpgradeError("Link simbólico encontrado, atualização recusada: " + str(path))
        # Python regenerates bytecode after the first run; it is not a
        # user-modified source and must not make rollback impossible.
        if "__pycache__" in path.relative_to(root).parts or path.suffix in (".pyc", ".pyo"):
            continue
        if path.is_file():
            relative = str(path.relative_to(root))
            content = path.read_bytes()
            size += len(content)
            if len(files) >= MAX_FILES or size > MAX_BYTES:
                raise UpgradeError("Instalação maior que o limite de migração segura")
            files[relative] = sha(content)
        elif not path.is_dir():
            raise UpgradeError("Entrada especial na pasta BAM: " + str(path))
    return files


def systemctl(*args):
    p = subprocess.run(["systemctl", "--user", *args],
                       capture_output=True, text=True, errors="replace", timeout=8)
    return p


def check_inactive():
    p = systemctl("is-active", UNIT)
    if p.stdout.strip() in ("active", "activating", "reloading", "deactivating"):
        raise UpgradeError("Pare o controlador primeiro: systemctl --user stop " + UNIT)
    if p.returncode not in (0, 3):
        raise UpgradeError("Não foi possível confirmar que o controlador está parado")
    # Refuse to swap files while any UI or backend is using the app directory.
    proc = Path("/proc")
    for entry in proc.iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            cmd = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace")
        except (OSError, PermissionError):
            continue
        if (str(APP / "ui/bam_ui.py") in cmd or
            str(APP / "backend/server.py") in cmd):
            raise UpgradeError("Interface/controlador BAM ainda em execução (PID " + entry.name + ")")
    return True


def sources():
    for name in ("backend", "ui"):
        path = BASE / name
        if not path.is_dir() or path.is_symlink():
            raise UpgradeError("Fontes incompletas: " + str(path))
        inventory(path)
    if not (BASE / "VERSION.txt").is_file():
        raise UpgradeError("VERSION.txt ausente")
    actual = (BASE / "VERSION.txt").read_text().strip()
    if actual != VERSION:
        raise UpgradeError("Fonte e versão do atualizador divergentes: " + actual)


def preflight():
    if os.geteuid() == 0:
        raise UpgradeError("Execute como usuário comum, sem sudo")
    if RECORD.exists() or RECORD.is_symlink() or BACKUP.exists() or BACKUP.is_symlink():
        raise UpgradeError("Backup ou migração anterior detectada. Não sobrescrever.")
    sources()
    if not (APP / "backend/server.py").is_file() or not (APP / "ui/bam_ui.py").is_file():
        raise UpgradeError("Instalação atual não reconhecida")
    existing = inventory(APP)
    if len(existing) < 4:
        raise UpgradeError("Instalação atual incompleta")
    if not (APP / "VERSION").is_file():
        raise UpgradeError("Instalação antiga sem arquivo VERSION, revisão manual necessária")
    check_inactive()
    return existing


def stage_current(newroot):
    shutil.copytree(APP, newroot, symlinks=False)
    for part in ("backend", "ui"):
        shutil.rmtree(newroot / part)
        shutil.copytree(BASE / part, newroot / part, symlinks=False)
    (newroot / "VERSION").write_text(VERSION + "\n", encoding="utf-8")


def backup_original():
    """Backup is in persistent state, not cache, and must survive interruption."""
    STATE.mkdir(parents=True, exist_ok=True)
    if STATE.is_symlink():
        raise UpgradeError("Pasta de backup é link simbólico")
    shutil.copytree(APP, BACKUP, symlinks=False)
    return inventory(BACKUP)


def upgrade():
    old = preflight()
    temp_root = Path(tempfile.mkdtemp(prefix=".bam-upgrade-stage-", dir=APP.parent))
    stage = temp_root / "app"
    try:
        stage_current(stage)
        new = inventory(stage)
        if new == old:
            raise UpgradeError("Nenhuma alteração detectada")
        if old != inventory(APP):
            raise UpgradeError("Arquivos antigos mudaram durante a preparação")
        if old != backup_original():
            raise UpgradeError("Backup não corresponde à instalação atual")
        # Commit point: stop/review is mandatory, and backup is on persistent disk.
        if not check_inactive() or old != inventory(APP):
            raise UpgradeError("Instalação mudou; abortando")
        previous = APP.with_name(APP.name + ".migration-old")
        if previous.exists() or previous.is_symlink():
            raise UpgradeError("Destino temporário ocupado: " + str(previous))
        os.rename(APP, previous)
        try:
            os.rename(stage, APP)
        except Exception:
            os.rename(previous, APP)
            raise
        try:
            record = {"format": "bam-upgrade", "version": VERSION,
                      "original": old, "updated": new}
            fd = os.open(RECORD, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(record, out, sort_keys=True, indent=2)
                out.write("\n")
                out.flush()
                os.fsync(out.fileno())
        except Exception:
            # The live destination is new; undo transaction without deleting backup.
            os.rename(APP, stage)
            os.rename(previous, APP)
            raise
        shutil.rmtree(previous)
        print("BAM atualizado:", VERSION)
        print("BACKUP PERMANENTE:", BACKUP)
        print("Para reverter, pare a API/UI e execute --rollback.")
        print("Pool, perfis, PipeWire, systemd e GNOME não foram alterados.")
        return 0
    finally:
        if temp_root.exists():
            shutil.rmtree(temp_root)
        # A failed upgrade leaves the verified backup, never deletes it.


def rollback():
    if os.geteuid() == 0:
        raise UpgradeError("Execute sem sudo")
    if RECORD.is_symlink() or not RECORD.is_file() or BACKUP.is_symlink() or not BACKUP.is_dir():
        raise UpgradeError("Manifesto ou backup inexistente")
    record = json.loads(RECORD.read_text())
    if record.get("format") != "bam-upgrade" or record.get("version") != VERSION:
        raise UpgradeError("Manifesto de outra versão")
    if not isinstance(record.get("original"), dict) or not isinstance(record.get("updated"), dict):
        raise UpgradeError("Manifesto incompleto")
    check_inactive()
    if inventory(APP) != record["updated"] or inventory(BACKUP) != record["original"]:
        raise UpgradeError("Arquivos modificados desde a atualização; reversão recusada")
    staging = APP.with_name(APP.name + ".migration-rollback")
    if staging.exists() or staging.is_symlink():
        raise UpgradeError("Pasta temporária ocupada")
    os.rename(APP, staging)
    try:
        shutil.copytree(BACKUP, APP)
    except Exception:
        if APP.exists():
            shutil.rmtree(APP)
        os.rename(staging, APP)
        raise
    if inventory(APP) != record["original"]:
        shutil.rmtree(APP)
        os.rename(staging, APP)
        raise UpgradeError("Restauração não corresponde ao backup")
    shutil.rmtree(staging)
    print("Versão anterior restaurada. Backup preservado em:", BACKUP)
    print("O manifesto foi preservado para auditoria.")
    return 0


def main():
    p = argparse.ArgumentParser(description="BAM — atualização in-place com backup")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true")
    g.add_argument("--upgrade", action="store_true")
    g.add_argument("--rollback", action="store_true")
    a = p.parse_args()
    try:
        if a.rollback:
            return rollback()
        if a.check:
            old = preflight()
            print("PRÉ-CHECAGEM OK:", len(old), "arquivos na instalação atual")
            print("Nenhuma alteração feita. Para atualizar, use --upgrade.")
            return 0
        return upgrade()
    except (UpgradeError, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print("BAM upgrade:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
