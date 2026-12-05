#!/usr/bin/env python3
"""Safely add only the ninth BAM Chat sink to an existing PipeWire pool.

Never replaces the eight existing sinks, loads modules, runs systemctl,
restarts PipeWire, or changes audio during a live session.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

FILENAME = "97-bam-chat.conf"
CHAT_SINK = "bam_chat"
CONFIG = (
    '# BAM Chat ninth independent sink; keep the existing 96-bam-fixed-sinks.conf intact.\n'
    'pulse.cmd = [\n'
    '    { cmd = "load-module" args = "module-null-sink '
    'sink_name=bam_chat sink_properties=device.description=BAM_CHAT" flags = [ ] }\n'
    ']\n'
)


class ChatPoolError(RuntimeError):
    pass


def pool_dir():
    return (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") /
            "pipewire/pipewire-pulse.conf.d")


def inspect(target):
    if os.geteuid() == 0:
        raise ChatPoolError("Execute sem sudo")
    folder = target.parent
    if target.is_symlink() or folder.is_symlink():
        raise ChatPoolError("Destino não pode ser um link simbólico")
    original = folder / "96-bam-fixed-sinks.conf"
    if original.is_symlink() or not original.is_file():
        raise ChatPoolError("Pool original dos oito canais não encontrado; não alterei nada")
    original_text = original.read_text(encoding="utf-8")
    base = ("bam_browser", "bam_music", "bam_system", "bam_game",
            "bam_aux_1", "bam_aux_2", "bam_aux_3", "bam_aux_4")
    if not all("sink_name=" + name in original_text for name in base):
        raise ChatPoolError("Pool original incompleto; não alterei nada")
    if "sink_name=bam_chat" in original_text:
        raise ChatPoolError("bam_chat já declarado no pool original; não duplique")
    # Scan user overrides for duplicate bam_chat declarations. Refuse unknown
    # declarations instead of creating multiple sinks on the next login.
    for candidate in sorted(folder.glob("*.conf")):
        if candidate == target or candidate == original:
            continue
        if candidate.is_symlink():
            raise ChatPoolError("Configuração de PipeWire insegura: " + str(candidate))
        if re.search(r"\bsink_name\s*=\s*['\"]?bam_chat\b",
                     candidate.read_text(encoding="utf-8", errors="replace")):
            raise ChatPoolError("bam_chat já declarado em " + str(candidate))
    # Also inspect system-wide declarations to avoid a duplicate node name.
    for root in (Path("/etc/pipewire"), Path("/usr/share/pipewire")):
        for candidate in [root / "pipewire-pulse.conf", *(root / "pipewire-pulse.conf.d").glob("*.conf")]:
            if not candidate.is_file():
                continue
            if candidate.stat().st_size > 1024 * 1024:
                continue
            data = candidate.read_text(encoding="utf-8", errors="replace")
            if re.search(r"\\bsink_name\\s*=\\s*['\\\"]?bam_chat\\b", data):
                raise ChatPoolError("bam_chat já declarado no sistema: " + str(candidate))
    if target.exists():
        if not target.is_file() or target.read_text(encoding="utf-8") != CONFIG:
            raise ChatPoolError("Configuração Chat existente é diferente; não sobrescrever")
        return "installed"
    return "ready"


def install(target):
    status = inspect(target)
    if status == "installed":
        print("Configuração Chat já instalada, sem alterações.")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive create: cannot silently overwrite the existing eight-sink pool.
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(CONFIG)
        out.flush()
        os.fsync(out.fileno())
    print("Nono sink Chat preparado:", target)
    print("Nenhuma rota, canal ativo ou serviço foi reiniciado.")
    print("O sink bam_chat entra na próxima sessão PipeWire/login.")
    return 0


def verify(target):
    status = inspect(target)
    proc = subprocess.run(["pactl", "list", "short", "sinks"],
                          capture_output=True, text=True, timeout=6)
    if proc.returncode:
        raise ChatPoolError("Não foi possível consultar os sinks PipeWire")
    present = any(
        len(cols) >= 2 and cols[1] == CHAT_SINK
        for line in proc.stdout.splitlines()
        if (cols := line.split())
    )
    print("Configuração Chat:", status)
    print("Sink bam_chat:", "ATIVO" if present else "AINDA NÃO CARREGADO")
    return 0 if status == "installed" and present else 1


def rollback(target):
    if os.geteuid() == 0:
        raise ChatPoolError("Execute sem sudo")
    if target.is_symlink():
        raise ChatPoolError("Arquivo Chat é link simbólico")
    if not target.is_file():
        print("Nenhuma configuração Chat a remover.")
        return 0
    if target.read_text(encoding="utf-8") != CONFIG:
        raise ChatPoolError("Configuração foi alterada; remoção recusada")
    target.unlink()
    print("Somente a declaração adicional bam_chat foi removida.")
    print("Sink em execução não foi tocado; efeito na próxima sessão de áudio.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="BAM — declaração segura do nono canal Chat")
    group = parser.add_mutually_exclusive_group(required=True)
    for name in ("check", "install", "verify", "rollback"):
        group.add_argument("--" + name, action="store_true")
    args = parser.parse_args()
    target = pool_dir() / FILENAME
    try:
        if args.rollback:
            return rollback(target)
        if args.verify:
            return verify(target)
        if args.check:
            state = inspect(target)
            print("PRÉ-CHECAGEM CHAT OK:", state)
            print("A instalação não reiniciará PipeWire nem mudará o pool atual.")
            return 0
        return install(target)
    except (ChatPoolError, OSError, ValueError, UnicodeError,
            subprocess.TimeoutExpired) as exc:
        print("BAM Chat:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
