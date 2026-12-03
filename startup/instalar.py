#!/usr/bin/env python3
"""BAM v0.9.38.9: reversible GNOME XDG login +10s launch installation.

No sudo, no changes to any PipeWire config, core, master or bridge.
Only BAM v0.9.38's user service is disabled (not stopped) if it was enabled.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
APP = HOME / '.local/share/bam-mixer-v0938'
SERVICE_FILE = HOME / '.config/systemd/user/bam-mixer-v0938.service'
LAUNCHER = HOME / '.local/bin/bam-mixer-v0938'
RUNTIME_SCRIPT = HOME / '.local/share/bam-startup-v09389/startup.py'
AUTOSTART = HOME / '.config/autostart/io.github.bam.AudioMixer.v09389-after-login.desktop'
STATE = HOME / '.local/state/bam-startup-v09389'
MANIFEST = STATE / 'manifest.json'
LEGACY_UNITS = ('bam-audio', 'bam-rust-', 'bam-mixer-boot-', 'bam-mixer-v0937')


def digest(content):
    return hashlib.sha256(content).hexdigest()


def read_file(path):
    if path.is_symlink() or not path.is_file():
        raise RuntimeError('Arquivo ausente ou link simbólico: ' + str(path))
    return path.read_bytes()


def launcher_text():
    return ('#!/bin/sh\n# BAM 0.9.38.9: manual=open now; GNOME autostart=wait 10 seconds\n'
            f'exec /usr/bin/python3 "{RUNTIME_SCRIPT}" "$@"\n').encode('utf-8')


def desktop_text():
    # Desktop-entry Exec uses double quotes around a potentially spaced HOME path.
    target = str(LAUNCHER).replace('\\', '\\\\').replace('"', '\\"')
    return ('[Desktop Entry]\nType=Application\nName=BAM Mixer (10 segundos após login)\n'
            'Comment=Inicia o mixer apenas depois de entrar na sessão GNOME\n'
            f'Exec="{target}" --after-login\n'
            'OnlyShowIn=GNOME;\nTerminal=false\nNoDisplay=true\n'
            'X-GNOME-Autostart-enabled=true\n').encode('utf-8')


def atomic_write(path, content, mode):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise RuntimeError('Recusado sobrescrever link simbólico: '+str(path))
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.bam-v09389-', delete=False) as tmp:
        tempfile_path = Path(tmp.name)
        os.fchmod(tmp.fileno(), mode)
        try:
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        finally:
            pass
    try:
        os.replace(tempfile_path, path)
    finally:
        tempfile_path.unlink(missing_ok=True)


def systemd(*args):
    return subprocess.run(['systemctl','--user',*args], capture_output=True,
                          text=True, errors='replace',timeout=10)


def unit_state():
    return systemd('is-enabled', 'bam-mixer-v0938.service').stdout.strip()


def systemd_other_enabled():
    result = systemd('list-unit-files', '--no-pager', '--no-legend')
    if result.returncode:
        raise RuntimeError('Não foi possível consultar systemd --user: '+result.stderr.strip()[:250])
    enabled = []
    for row in result.stdout.splitlines():
        fields = row.split()
        if len(fields) < 2:
            continue
        name, state = fields[:2]
        if name == 'bam-mixer-v0938.service':
            continue
        if (name.startswith(LEGACY_UNITS) or name.lower().startswith('bam-')) and state in ('enabled','enabled-runtime','linked','linked-runtime'):
            enabled.append(name)
    return enabled


def check():
    if os.geteuid() == 0:
        raise RuntimeError('Execute como usuário comum, nunca com sudo')
    if not (APP / 'ui/bam_ui.py').is_file() or not (APP / 'backend/server.py').is_file():
        raise RuntimeError('BAM v0.9.38 não encontrado em '+str(APP))
    unit = read_file(SERVICE_FILE).decode('utf-8')
    # Accept correctly quoted or unquoted ExecStart; do not modify the unit.
    if not re.search(r'(?m)^ExecStart=.*backend/server\.py["\']?\s*$', unit):
        raise RuntimeError('Unidade do controlador não aponta para backend/server.py; não vou alterá-la')
    read_file(LAUNCHER)
    if not os.access(LAUNCHER, os.X_OK):
        raise RuntimeError('Lançador não é executável')
    existing = systemd_other_enabled()
    if existing:
        raise RuntimeError('Outros serviços BAM habilitados antes do login: '+', '.join(existing)+'; revise primeiro')
    if (AUTOSTART.is_symlink() or RUNTIME_SCRIPT.is_symlink()):
        raise RuntimeError('Destino é link simbólico; instalação recusada')
    if MANIFEST.exists():
        raise RuntimeError('Versão de atraso já instalada; use --status ou --restore')
    if AUTOSTART.exists() or RUNTIME_SCRIPT.exists():
        raise RuntimeError('Entrada/arquivo de atraso já existe sem manifesto; não sobrescreverei')
    return unit_state()


def apply():
    enabled_before = check()
    original = read_file(LAUNCHER)
    STATE.mkdir(parents=True,mode=0o700,exist_ok=True)
    if (STATE / 'launcher.backup').exists() or MANIFEST.exists():
        raise RuntimeError('Backup/manifesto existente: interrompendo para preservar dados')
    atomic_write(STATE / 'launcher.backup', original, 0o600)
    record = {'version':'0.9.38.9', 'launcher_before':digest(original),
              'launcher_after':digest(launcher_text()), 'runtime':digest(read_file(ROOT/'startup.py')),
              'autostart':digest(desktop_text()), 'unit_enabled_before':enabled_before,
              'launcher_mode': (LAUNCHER.stat().st_mode & 0o777)}
    try:
        atomic_write(RUNTIME_SCRIPT, read_file(ROOT/'startup.py'), 0o700)
        atomic_write(LAUNCHER, launcher_text(), 0o700)
        # Crucial: don't enable the user service at boot. Existing service remains running
        # in THIS login if active. Autostart only uses the XDG graphical session.
        disable = systemd('disable','bam-mixer-v0938.service')
        if disable.returncode:
            raise RuntimeError('Não consegui desabilitar autostart systemd: '+(disable.stderr or disable.stdout)[:250])
        if unit_state() in ('enabled','enabled-runtime'):
            raise RuntimeError('Serviço ainda habilitado no systemd --user')
        atomic_write(AUTOSTART, desktop_text(), 0o644)
        atomic_write(MANIFEST, json.dumps(record,indent=2,ensure_ascii=False).encode(),0o600)
    except Exception:
        # Only revert files if they still match our version; keep service disabled for boot safety.
        if LAUNCHER.is_file() and not LAUNCHER.is_symlink() and read_file(LAUNCHER) == launcher_text():
            atomic_write(LAUNCHER,original,0o700)
        if AUTOSTART.is_file() and not AUTOSTART.is_symlink() and read_file(AUTOSTART)==desktop_text():
            AUTOSTART.unlink()
        if RUNTIME_SCRIPT.is_file() and not RUNTIME_SCRIPT.is_symlink() and read_file(RUNTIME_SCRIPT)==read_file(ROOT/'startup.py'):
            RUNTIME_SCRIPT.unlink()
        raise
    print('BAM: autostart gráfico instalado, com atraso real de 10 segundos após login GNOME.')
    print('Serviço BAM desabilitado no default.target (sem parar a instância atual).')
    print('O atraso entra em vigor no próximo login GNOME. Para iniciar manualmente: bam-mixer-v0938')
    print('Nenhum arquivo PipeWire, ponte de áudio ou núcleo do mixer foi alterado.')
    return 0


def restore():
    record=json.loads(read_file(MANIFEST))
    if record.get('version') != '0.9.38.9':
        raise RuntimeError('Backup pertence a outra versão')
    original=read_file(STATE/'launcher.backup')
    if digest(original)!=record['launcher_before']:
        raise RuntimeError('Backup alterado, reversão recusada')
    for path,key in ((LAUNCHER,'launcher_after'),(RUNTIME_SCRIPT,'runtime'),(AUTOSTART,'autostart')):
        if digest(read_file(path))!=record[key]:
            raise RuntimeError('Arquivo alterado depois da instalação: '+str(path))
    # Disable autostart immediately by first removing the .desktop. Do not kill a running UI.
    AUTOSTART.unlink()
    atomic_write(LAUNCHER,original,record.get('launcher_mode',0o700))
    RUNTIME_SCRIPT.unlink()
    MANIFEST.unlink()
    (STATE / 'launcher.backup').unlink()
    print('Inicialização tardia removida e lançador anterior restaurado.')
    print('Serviço systemd continua desabilitado por segurança; núcleo/áudio preservados.')
    print('Registro e backup permanecem em: '+str(STATE))
    return 0


def status():
    print('Autostart pós-login:', 'instalado' if AUTOSTART.is_file() else 'não instalado')
    print('Serviço de usuário habilitado:', unit_state() or '(indeterminado)')
    print('Serviço em execução:', systemd('is-active','bam-mixer-v0938.service').stdout.strip())
    print('Outras unidades BAM habilitadas:', ', '.join(systemd_other_enabled()) or 'nenhuma')
    print('Pool PipeWire não foi modificado por este instalador.')
    return 0


def main():
    ap=argparse.ArgumentParser(description='BAM v0.9.38.9: login GNOME + 10 s')
    mx=ap.add_mutually_exclusive_group(required=True)
    for flag in ('check','apply','status','restore'):
        mx.add_argument('--'+flag,action='store_true')
    args=ap.parse_args()
    try:
        if args.check:
            print('Pré-checagem OK. Serviço habilitado anteriormente:',check());return 0
        if args.apply:return apply()
        if args.status:return status()
        return restore()
    except (OSError,RuntimeError,ValueError,KeyError,subprocess.TimeoutExpired) as e:
        print('BAM: instalação recusada:',e,file=sys.stderr)
        return 2

if __name__ == '__main__':
    sys.exit(main())
