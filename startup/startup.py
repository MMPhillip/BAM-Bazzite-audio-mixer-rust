#!/usr/bin/env python3
"""BAM 0.9.38.9: start only in a logged-in graphical session.

Never runs at boot: installed XDG autostart invokes --after-login.  This file
and the launcher have no dependency on an application, device or virtual sink.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

SERVICE = 'bam-mixer-v0938.service'
APP = Path.home() / '.local/share/bam-mixer-v0938'
VERSION_PATTERN = re.compile(r'0\.9\.(?:38(?:\.\d+)?|39)\Z')


def runtime_dir():
    return Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')


def graphical_session(env=None):
    env = os.environ if env is None else env
    if env.get('XDG_SESSION_CLASS', 'user') not in ('user', ''):
        return False
    return bool(env.get('WAYLAND_DISPLAY') or env.get('DISPLAY')) and bool(
        env.get('XDG_RUNTIME_DIR'))


def api_ready(socket_path=None):
    path = socket_path or Path(os.environ.get('BAM_CONTROL_SOCKET') or str(runtime_dir() / 'bam-mixer-v0938/control.sock'))
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(0.35)
            connection.connect(str(path))
            connection.sendall(b'{"op":"ping"}\n')
            buf = bytearray()
            while b'\n' not in buf and len(buf) < 16384:
                data = connection.recv(4096)
                if not data:
                    break
                buf.extend(data)
        response = json.loads(bytes(buf).split(b'\n', 1)[0])
        data = response.get('data') if isinstance(response, dict) else None
        return bool(isinstance(data, dict) and response.get('ok') is True
                    and data.get('ready') is True and
                    isinstance(data.get('version'), str) and
                    VERSION_PATTERN.fullmatch(data['version']))
    except (OSError, ValueError, TypeError, UnicodeError, IndexError):
        return False


def run_command(*cmd, timeout=12):
    return subprocess.run(cmd, capture_output=True, text=True, errors='replace', timeout=timeout)


def ensure_api():
    if api_ready():
        return True, 'API já disponível'
    active = run_command('systemctl', '--user', 'is-active', '--quiet', SERVICE, timeout=4)
    if active.returncode:
        # At most ONE start request. Never reset-failed and never use Restart=always.
        result = run_command('systemctl', '--user', 'start', SERVICE)
        if result.returncode:
            return False, 'Falha ao iniciar o serviço uma vez: ' + (result.stderr or result.stdout).strip()[:500]
    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline:
        if api_ready():
            return True, 'API pronta'
        time.sleep(0.25)
    return False, 'Serviço iniciado, mas a API não confirmou prontidão (verifique journalctl)'


def log(message):
    state = Path.home() / '.local/state/bam-startup-v09389'
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = state / 'startup.log'
    try:
        if path.exists() and path.stat().st_size > 100_000:
            path.replace(state / 'startup.log.previous')
        fd = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as dest:
            dest.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' ' + message.replace('\n', ' ')[:900] + '\n')
    except OSError:
        pass


def report_error(message):
    log('ERRO: ' + message)
    print('BAM:', message, file=sys.stderr)
    print('Diagnóstico: journalctl --user -u bam-mixer-v0938.service -n 60 --no-pager -l', file=sys.stderr)
    try:
        if subprocess.run(['which','notify-send'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          timeout=2).returncode == 0:
            subprocess.Popen(['notify-send', 'BAM: inicialização interrompida', message[:200]],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass


def take_ui_lock():
    folder = runtime_dir() / 'bam-startup-v09389'
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink():
        raise OSError('Diretório de bloqueio não pode ser link simbólico')
    fd = os.open(folder / 'ui.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    # Keep the lock through exec() and for the lifetime of the GTK process.
    os.set_inheritable(fd, True)
    return fd


def main(argv=None):
    parser = argparse.ArgumentParser(description='BAM: startup after graphical login')
    parser.add_argument('--after-login', action='store_true',
                        help='Autostart: wait ten seconds after GNOME session startup')
    options, gui_args = parser.parse_known_args(argv)
    if os.geteuid() == 0:
        report_error('Nunca execute BAM com sudo/root')
        return 2
    # Do not launch a user service from GDM/console sessions or an early user manager.
    if not graphical_session():
        report_error('Sessão gráfica de usuário não disponível; BAM não iniciado')
        return 2
    if options.after_login:
        log('GNOME autostart recebido: aguardando 10 segundos após entrada na sessão')
        time.sleep(10)
        if not graphical_session():
            log('Sessão gráfica ausente após o atraso; operação cancelada')
            return 0
    try:
        lockfd = take_ui_lock()
        if lockfd is None:
            log('Janela BAM já em execução; segundo lançamento ignorado')
            return 0
        if not (APP / 'ui/bam_ui.py').is_file():
            report_error('Interface não instalada: ' + str(APP / 'ui/bam_ui.py'))
            return 2
        ok, reason = ensure_api()
        if not ok:
            report_error(reason)
            return 3
        log('API confirmada; abrindo interface GTK')
        os.execv('/usr/bin/python3', ['/usr/bin/python3', str(APP / 'ui/bam_ui.py'), *gui_args])
    except (OSError, subprocess.TimeoutExpired) as e:
        report_error('Falha ao abrir o BAM: ' + str(e))
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())
