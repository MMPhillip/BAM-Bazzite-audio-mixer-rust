#!/usr/bin/env python3
"""BAM single-file updater bootstrap (stdlib only).

Downloads the PUBLIC main ZIP over HTTPS, validates the expected source files,
then calls the project's version-matched repeatable updater. It never stops or
starts a service itself and never runs arbitrary content from ZIP entries.
Download this file alone; no git checkout, unzip or manual cd is necessary.
"""
from __future__ import annotations

import argparse
import io
import json
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

REPOSITORY = "MMPhillip/BAM-Bazzite-audio-mixer-rust"
ARCHIVE_URL = "https://github.com/" + REPOSITORY + "/archive/refs/heads/main.zip"
ROOT = "BAM-Bazzite-audio-mixer-rust-main"
MAX_ZIP_BYTES = 35 * 1024 * 1024
MAX_UNCOMPRESSED = 30 * 1024 * 1024
MAX_MEMBERS = 1600
REQUIRED = frozenset(("VERSION.txt", "tools/bam-upgrade-repeatable.py",
                      "tools/bam-enable-chat.py",
                      "backend/core.py", "backend/server.py",
                      "backend/manager.py", "ui/bam_ui.py",
                      "ui/bam_transport.py"))


class BootstrapError(RuntimeError):
    pass


def fetch_archive(url=ARCHIVE_URL, opener=urllib.request.urlopen):
    if url != ARCHIVE_URL or not url.startswith("https://github.com/"):
        raise BootstrapError("Endereço de download inesperado")
    request = urllib.request.Request(url, headers={"User-Agent": "BAM-Updater/0.9"})
    try:
        with opener(request, timeout=30) as response:
            data = response.read(MAX_ZIP_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise BootstrapError("Não foi possível baixar o repositório público: " + str(exc)) from exc
    if len(data) > MAX_ZIP_BYTES:
        raise BootstrapError("Download excede o limite de tamanho")
    return data


def unpack_checked(data, dest):
    """Strict allowlist: only backend/ui Python source, version and updater.

    The archive contains the entire repository but only a small, safe subset
    is needed for this update. Never extract paths, symlinks or executable bits
    taken from the archive without validation.
    """
    if dest.exists() or dest.is_symlink():
        raise BootstrapError("Destino temporário já existente")
    dest.mkdir(mode=0o700, parents=True)
    seen, total = set(), 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_MEMBERS:
                raise BootstrapError("ZIP contém arquivos demais")
            for entry in entries:
                path = PurePosixPath(entry.filename)
                if (path.is_absolute() or ".." in path.parts or
                        not path.parts or path.parts[0] != ROOT):
                    raise BootstrapError("Entrada ZIP inesperada: " + entry.filename)
                relative = path.parts[1:]
                if not relative or entry.is_dir():
                    continue
                rel = "/".join(relative)
                if rel in seen:
                    raise BootstrapError("Entrada ZIP duplicada: " + rel)
                seen.add(rel)
                if (len(relative) != 1 or relative[0] not in ("VERSION.txt", "bam.png")) and not (
                    len(relative) >= 2 and relative[0] in ("backend", "ui", "tools")
                    and relative[-1].endswith(".py")
                ):
                    continue
                # Reject ZIP symlinks and non-regular POSIX file entries.
                mode = (entry.external_attr >> 16)
                kind = stat.S_IFMT(mode)
                if kind not in (0, stat.S_IFREG):
                    raise BootstrapError("Entrada ZIP não regular: " + rel)
                total += entry.file_size
                if entry.file_size > 2 * 1024 * 1024 or total > MAX_UNCOMPRESSED:
                    raise BootstrapError("Conteúdo ZIP excede limite seguro")
                path_out = dest.joinpath(*relative)
                path_out.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as src, path_out.open("xb") as target:
                    shutil.copyfileobj(src, target)
        missing = sorted(REQUIRED - seen)
        if missing:
            raise BootstrapError("Pacote BAM incompleto: " + ", ".join(missing))
        version = (dest / "VERSION.txt").read_text(encoding="utf-8").strip()
        if version != "0.9.39" and not (version.startswith("0.9.38.") and version[7:].isdigit()):
            raise BootstrapError("Versão inválida no repositório")
        if version == "0.9.39":
            extras = {"ui/visual.py", "ui/layout.py", "backend/plugins.py",
                      "backend/ladspa_host.py", "backend/vlc_direct.py", "bam.png"}
            if extras - seen:
                raise BootstrapError("Pacote 0.9.39 incompleto: " + ", ".join(sorted(extras - seen)))
        return version
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        if isinstance(exc, BootstrapError):
            raise
        raise BootstrapError("Pacote ZIP inválido: " + str(exc)) from exc


def run(mode, download=fetch_archive):
    if mode not in ("inspect", "check", "upgrade", "chat-check", "chat-install", "chat-verify"):
        raise BootstrapError("Ação desconhecida")
    data = download()
    with tempfile.TemporaryDirectory(prefix="bam-safe-download-") as temp:
        directory = Path(temp) / "source"
        version = unpack_checked(data, directory)
        installed = Path.home() / ".local/share/bam-mixer-v0938/VERSION"
        current = installed.read_text(encoding="utf-8").strip() if installed.is_file() else "não detectada"
        print("Versão do GitHub:", version)
        print("Versão instalada:", current)
        if mode == "inspect":
            print("Download e verificação OK; nenhum arquivo instalado foi modificado.")
            return 0
        if mode.startswith("chat-"):
            command = {"chat-check":"--check", "chat-install":"--install",
                       "chat-verify":"--verify"}[mode]
            result = subprocess.run(
                [sys.executable, str(directory / "tools/bam-enable-chat.py"), command],
                cwd=directory, check=False)
            return result.returncode
        action = "--check" if mode == "check" else "--upgrade"
        print("Executando pré-checagem" if mode == "check" else "Aplicando atualização com backup")
        result = subprocess.run([sys.executable, str(directory / "tools/bam-upgrade-repeatable.py"), action],
                                cwd=directory, check=False)
        return result.returncode


def main():
    parser = argparse.ArgumentParser(description="BAM — baixar e atualizar sem clonar repositório")
    group = parser.add_mutually_exclusive_group(required=True)
    for mode in ("inspect", "check", "upgrade", "chat-check", "chat-install", "chat-verify"):
        group.add_argument("--" + mode, action="store_true")
    args = parser.parse_args()
    mode = next(name for name in ("inspect", "check", "upgrade", "chat_check",
                                "chat_install", "chat_verify") if getattr(args, name))
    mode = mode.replace("_", "-")
    try:
        return run(mode)
    except (BootstrapError, OSError, ValueError, UnicodeError) as exc:
        print("BAM download:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
