#!/usr/bin/env python3
"""BAM v0.9.38.18: safe consecutive upgrades with immutable history.

Never changes PipeWire, profiles, systemd units, or audio hardware.
Every upgrade saves a separate verified copy; rollback restores only the
most recent transaction. Existing v0.9.38.15-17 legacy backups are untouched.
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
HOME = Path.home()
BASE = Path(__file__).resolve().parents[1]
APP = HOME / ".local/share/bam-mixer-v0938"
STATE = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / "bam-upgrade-v0938"
HISTORY = STATE / "transactions"
HEAD = STATE / "current.json"
SERVICE = "bam-mixer-v0938.service"
MAX_FILES = 700
MAX_TOTAL = 40 * 1024 * 1024


class UpgradeError(RuntimeError):
    pass


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def inventory(root):
    if root.is_symlink() or not root.is_dir():
        raise UpgradeError("Diretório BAM ausente ou inseguro: " + str(root))
    result, total = {}, 0
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if "__pycache__" in relative.parts or path.suffix in (".pyc", ".pyo"):
            continue
        if path.is_symlink():
            raise UpgradeError("Link simbólico na instalação: " + str(path))
        if path.is_file():
            content = path.read_bytes()
            total += len(content)
            if len(result) >= MAX_FILES or total > MAX_TOTAL:
                raise UpgradeError("Instalação muito grande para atualização segura")
            result[str(relative)] = checksum(content)
        elif not path.is_dir():
            raise UpgradeError("Arquivo especial inesperado: " + str(path))
    return result


def version_of(root):
    path = root / "VERSION"
    if path.is_symlink() or not path.is_file():
        raise UpgradeError("Arquivo VERSION ausente")
    text = path.read_text(encoding="utf-8").strip()
    if text != "0.9.39" and not text.startswith("0.9.38"):
        raise UpgradeError("Versão BAM incompatível: " + text)
    return text


def stopped():
    if os.geteuid() == 0:
        raise UpgradeError("Não execute com sudo")
    try:
        proc = subprocess.run(["systemctl", "--user", "is-active", SERVICE],
                              text=True, capture_output=True, timeout=7)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UpgradeError("Não consegui verificar o serviço BAM") from exc
    if proc.stdout.strip() in ("active", "activating", "reloading", "deactivating"):
        raise UpgradeError("Feche a interface e pare o controlador: systemctl --user stop " + SERVICE)
    if proc.returncode not in (0, 3):
        raise UpgradeError("Estado do controlador desconhecido; atualização bloqueada")
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            if process.stat().st_uid != os.getuid():
                continue
            args = (process / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except (OSError, PermissionError):
            continue
        if str(APP / "ui/bam_ui.py") in args or str(APP / "backend/server.py") in args:
            raise UpgradeError("BAM ainda aberto, PID " + process.name)


def read_head():
    if HEAD.is_symlink():
        raise UpgradeError("Ponteiro de histórico inseguro")
    if not HEAD.exists():
        return None
    if not HEAD.is_file() or HEAD.stat().st_size > 8192:
        raise UpgradeError("Ponteiro de histórico inválido")
    obj = json.loads(HEAD.read_text(encoding="utf-8"))
    if not isinstance(obj, dict) or obj.get("schema") != 1:
        raise UpgradeError("Schema de histórico inválido")
    ident = obj.get("transaction")
    if not isinstance(ident, str) or (ident != "0.9.39" and not ident.startswith("0.9.38.")) or not ident.replace(".", "").isdigit():
        raise UpgradeError("Identificador de transação inválido")
    return ident


def transaction(version):
    return HISTORY / version


def record(version):
    path = transaction(version) / "manifest.json"
    if path.is_symlink() or not path.is_file():
        raise UpgradeError("Manifesto de transação ausente")
    obj = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(obj, dict) or obj.get("format") != "bam-repeated-upgrade"
            or obj.get("target") != version
            or not isinstance(obj.get("before"), dict)
            or not isinstance(obj.get("after"), dict)):
        raise UpgradeError("Manifesto incompatível")
    return obj


def source_check():
    if (BASE / "VERSION.txt").read_text(encoding="utf-8").strip() != VERSION:
        raise UpgradeError("A versão do código e a do atualizador não coincidem")
    for part in ("backend", "ui"):
        directory = BASE / part
        inventory(directory)
        if not directory.is_dir():
            raise UpgradeError("Código ausente: " + part)


def preflight():
    stopped()
    source_check()
    if not (APP / "backend/server.py").is_file() or not (APP / "ui/bam_ui.py").is_file():
        raise UpgradeError("Instalação atual não reconhecida")
    old = inventory(APP)
    previous_version = version_of(APP)
    if previous_version == VERSION:
        raise UpgradeError("A versão " + VERSION + " já está instalada")
    target = transaction(VERSION)
    if target.exists() or target.is_symlink():
        raise UpgradeError("Já há histórico desta versão; não sobrescrever: " + str(target))
    current = read_head()
    if current:
        info = record(current)
        if inventory(APP) != info["after"]:
            raise UpgradeError("Instalação mudou após a última atualização; revisão manual necessária")
    # Never remove or overwrite the legacy previous-app/upgrade-manifest.json.
    return old, previous_version, current


def atomic_head(version):
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if STATE.is_symlink():
        raise UpgradeError("Diretório de estado inseguro")
    fd, tmp = tempfile.mkstemp(prefix=".bam-head-", dir=STATE)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            os.fchmod(output.fileno(), 0o600)
            json.dump({"schema": 1, "transaction": version}, output)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(tmp, HEAD)
    finally:
        Path(tmp).unlink(missing_ok=True)


def perform_upgrade():
    old, from_version, prior = preflight()
    target = transaction(VERSION)
    HISTORY.mkdir(parents=True, exist_ok=True, mode=0o700)
    if HISTORY.is_symlink():
        raise UpgradeError("Histórico inseguro")
    work = Path(tempfile.mkdtemp(prefix=".bam-stage-", dir=APP.parent))
    stage = work / "app"
    previous = work / "previous"
    swapped = False
    try:
        shutil.copytree(APP, stage)
        for part in ("backend", "ui"):
            shutil.rmtree(stage / part)
            shutil.copytree(BASE / part, stage / part)
        (stage / "VERSION").write_text(VERSION + "\n", encoding="utf-8")
        if (BASE / "bam.png").is_file():
            shutil.copyfile(BASE / "bam.png", stage / "bam.png")
        updated = inventory(stage)
        if updated == old:
            raise UpgradeError("Nenhuma alteração de código detectada")
        if inventory(APP) != old:
            raise UpgradeError("Arquivos alterados durante preparação")
        # Each transaction is unique and retained across subsequent upgrades.
        target.mkdir(mode=0o700)
        backup = target / "previous-app"
        shutil.copytree(APP, backup)
        if inventory(backup) != old:
            raise UpgradeError("Backup inconsistente")
        manifest = {"format": "bam-repeated-upgrade", "target": VERSION,
                    "from": from_version, "previous": prior, "before": old, "after": updated}
        with (target / "manifest.json").open("x", encoding="utf-8") as output:
            json.dump(manifest, output, sort_keys=True, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        stopped()
        if inventory(APP) != old or read_head() != prior:
            raise UpgradeError("Estado mudou durante atualização")
        os.rename(APP, previous)
        try:
            os.rename(stage, APP)
            swapped = True
            atomic_head(VERSION)
        except Exception:
            if swapped:
                os.rename(APP, stage)
            os.rename(previous, APP)
            raise
        shutil.rmtree(previous)
        print("BAM atualizado de", from_version, "para", VERSION)
        print("Cópia da versão anterior:", backup)
        print("Para voltar uma versão, feche o BAM e use --rollback")
        return 0
    finally:
        if work.exists():
            shutil.rmtree(work)


def perform_rollback():
    stopped()
    current = read_head()
    if not current:
        raise UpgradeError("Nenhuma atualização sucessiva registrada")
    info = record(current)
    backup = transaction(current) / "previous-app"
    if inventory(APP) != info["after"] or inventory(backup) != info["before"]:
        raise UpgradeError("Arquivos alterados desde a migração; reversão recusada")
    previous = info.get("previous")
    if previous is not None:
        if not isinstance(previous, str) or record(previous)["after"] != info["before"]:
            raise UpgradeError("Histórico anterior incompatível")
    work = Path(tempfile.mkdtemp(prefix=".bam-rollback-", dir=APP.parent))
    staged = work / "restored"
    displaced = work / "current"
    swapped = False
    try:
        shutil.copytree(backup, staged)
        if inventory(staged) != info["before"]:
            raise UpgradeError("Cópia recuperada não corresponde ao backup")
        stopped()
        if inventory(APP) != info["after"]:
            raise UpgradeError("Instalação alterada durante restauração")
        os.rename(APP, displaced)
        try:
            os.rename(staged, APP)
            swapped = True
            if previous:
                atomic_head(previous)
            else:
                HEAD.unlink()
        except Exception:
            if swapped:
                os.rename(APP, staged)
            os.rename(displaced, APP)
            raise
        shutil.rmtree(displaced)
        print("BAM restaurado para", info["from"])
        print("Histórico preservado:", transaction(current))
        return 0
    finally:
        if work.exists():
            shutil.rmtree(work)


def main():
    parser = argparse.ArgumentParser(description="BAM atualização sucessiva segura")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true")
    group.add_argument("--upgrade", action="store_true")
    group.add_argument("--rollback", action="store_true")
    group.add_argument("--history", action="store_true")
    args = parser.parse_args()
    try:
        if args.history:
            current = read_head()
            print("Atualização ativa:", current or "sem transação sucessiva")
            if HISTORY.is_dir():
                print("Versões registradas:", ", ".join(sorted(p.name for p in HISTORY.iterdir() if p.is_dir())))
            print("Backups antigos em previous-app não são apagados.")
            return 0
        if args.rollback:
            return perform_rollback()
        if args.check:
            old, from_version, previous = preflight()
            print("PRÉ-CHECAGEM OK:", from_version, "→", VERSION)
            print("Arquivos atuais:", len(old), "| histórico ativo:", previous or "nenhum")
            print("Nenhum arquivo alterado.")
            return 0
        return perform_upgrade()
    except (UpgradeError, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print("BAM upgrade:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
