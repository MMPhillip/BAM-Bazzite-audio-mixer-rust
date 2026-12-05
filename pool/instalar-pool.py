#!/usr/bin/env python3
"""BAM Stage 1: install only declarative, idle Pulse-compatible null sinks.

No restarts, module loading, PipeWire API mutation, systemd mutations, or sudo.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

VERSION = 'BAM PipeWire Pool — fase 1 (0.9.33 experimental)'
NAMES = (
    'bam_browser', 'bam_music', 'bam_system', 'bam_game',
    'bam_aux_1', 'bam_aux_2', 'bam_aux_3', 'bam_aux_4', 'bam_chat',
)
FILENAME = '96-bam-fixed-sinks.conf'


def config_dir() -> Path:
    root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return root / 'pipewire' / 'pipewire-pulse.conf.d'


def generated_config() -> str:
    lines = [
        '# BAM fixed virtual sinks — declarative pool, stage 1',
        '# Managed by instalar-pool.py. Do not edit while this installer owns the file.',
        '# Only nine module-null-sink outputs; no loopback, routing, fader or services.',
        'pulse.cmd = [',
    ]
    for name in NAMES:
        lines.append(
            '    { cmd = "load-module" args = "module-null-sink '
            f'sink_name={name} sink_properties=device.description=BAM_{name[4:].upper()}" '
            'flags = [ ] }'
        )
    lines += [']', '']
    return '\n'.join(lines)


def run(*cmd: str, timeout: int = 6) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(cmd, 126, '', str(exc))


def sinks() -> tuple[set[str] | None, str]:
    r = run('pactl', 'list', 'short', 'sinks')
    if r.returncode:
        return None, (r.stderr or 'pactl list short sinks falhou').strip()
    output = set()
    for line in r.stdout.splitlines():
        cols = line.split()
        if len(cols) >= 2:
            output.add(cols[1])
    return output, ''


def active_bam_units() -> tuple[list[str] | None, str]:
    r = run('systemctl', '--user', 'list-units', '--all', '--plain', '--full', '--no-legend', '--type=service')
    if r.returncode:
        return None, (r.stderr or 'systemctl --user indisponível').strip()
    names = set(re.findall(r'(?<![\w.-])(bam[\w-]*\.service)\b', r.stdout, re.I))
    names |= {
        'bam-rust-channel-manager.service', 'bam-rust-control-api.service',
        'bam-rust-native-daemon.service', 'bam-audio.service',
        'bam-rust-bridge-keeper.service', 'bam-mixer-boot-recovery.service',
        'bam-rust-native-restore.service', 'bam-rust-default-audio.service',
        'bam-rust-vlc-router.service', 'bam-rust-stream-master-restore.service',
    }
    active = []
    for name in sorted(names):
        state = run('systemctl', '--user', 'is-active', name, timeout=3)
        if state.stdout.strip() in ('active', 'activating', 'reloading'):
            active.append(name)
    timers = run('systemctl', '--user', 'list-timers', '--all', '--no-legend', '--plain')
    if timers.returncode:
        return None, 'Não foi possível verificar temporizadores BAM.'
    for line in timers.stdout.splitlines():
        for name in re.findall(r'\bbam[\w.-]*\.timer\b', line, re.I):
            state = run('systemctl', '--user', 'is-active', name, timeout=3)
            if state.stdout.strip() in ('active', 'activating', 'reloading'):
                active.append(name)
    enabled = run('systemctl', '--user', 'list-unit-files', '--no-legend', '--plain', '--full', 'bam*.service', 'bam*.timer')
    if enabled.returncode:
        return None, 'Não foi possível verificar quais unidades BAM iniciam no login.'
    for line in enabled.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0].startswith('bam') and fields[1] in (
            'enabled', 'enabled-runtime', 'linked', 'linked-runtime'
        ):
            active.append(fields[0] + ' (habilitado no login)')
    return sorted(set(active)), ''


def conflicting_configs(target: Path) -> list[str]:
    home_cfg = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'pipewire'
    cfg_roots = [home_cfg, Path('/etc/pipewire'), Path('/usr/share/pipewire')]
    conflicts = []
    for root in cfg_roots:
        paths = [root / 'pipewire-pulse.conf']
        dropins = root / 'pipewire-pulse.conf.d'
        if dropins.exists():
            paths += sorted(dropins.glob('*.conf'))
        for path in paths:
            if path == target or not path.is_file():
                continue
            try:
                if path.stat().st_size > 1024 * 1024:
                    continue
                txt = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            if re.search(r'\bsink_name\s*=\s*["\']?bam_[A-Za-z0-9_]+\b', txt):
                conflicts.append(str(path))
    return conflicts


def check(target: Path) -> tuple[bool, bool]:
    print(VERSION)
    print('Modo somente leitura. Não modifica PipeWire, systemd ou arquivos.')
    if os.geteuid() == 0:
        print('BLOQUEADO: execute como usuário normal, sem sudo.')
        return False, False
    if target.is_symlink():
        print('BLOQUEADO: arquivo de destino é link simbólico; não será seguido.')
        return False, False
    expected = generated_config()
    already = False
    if target.exists():
        if not target.is_file():
            print('BLOQUEADO: o destino não é um arquivo regular.')
            return False, False
        try:
            already = target.read_text(encoding='utf-8') == expected
        except (OSError, UnicodeError):
            already = False
        if not already:
            print('BLOQUEADO: arquivo de destino existe e não coincide com esta versão.')
            print('Nenhum arquivo do usuário será sobrescrito.')
            return False, False
    configured = conflicting_configs(target)
    devices, sink_err = sinks()
    if devices is None:
        print(f'BLOQUEADO: PipeWire/Pulse inacessível: {sink_err}')
        return False, already
    units, unit_err = active_bam_units()
    if units is None:
        print(f'BLOQUEADO: {unit_err}')
        return False, already
    found = sorted(devices & set(NAMES))
    if configured:
        print('BLOQUEADO: outra configuração já declara saídas bam_*:')
        for x in configured:
            print('  ' + x)
    if units:
        print('BLOQUEADO: serviços/timers BAM ativos ou habilitados no login:')
        for x in units:
            print('  ' + x)
    if found:
        print('AVISO: saídas fixas já presentes na sessão:', ', '.join(found))
    default = run('pactl', 'get-default-sink')
    if default.returncode == 0:
        print('Saída padrão atual:', default.stdout.strip())
    print('Arquivo declarativo:', target)
    print('Saídas previstas:', ', '.join(NAMES))
    print('Ação: somente nove sinks; zero pontes; zero serviços BAM reativados.')
    if already:
        print('Configuração já instalada e idêntica; não será sobrescrita.')
    elif found:
        print('BLOQUEADO: já existem saídas bam_*; risco de duplicação.')
    elif not configured and not units:
        print('Pré-checagem APROVADA. --apply cria apenas o arquivo; não reinicia áudio.')
    return not configured and not units and (already or not found), already


def apply(target: Path) -> int:
    ok, already = check(target)
    if not ok:
        return 2
    if already:
        print('Nada a fazer: arquivo já existe com conteúdo correto.')
        return 0
    if target.parent.is_symlink():
        print('BLOQUEADO: diretório de configuração é link simbólico.')
        return 2
    target.parent.mkdir(parents=True, exist_ok=True)
    data = generated_config().encode('utf-8')
    # Stage in the same filesystem and link atomically. No incomplete config on reboot.
    staged = None
    try:
        with tempfile.NamedTemporaryFile(prefix='.bam-pool-staging-',
                                         dir=target.parent, delete=False) as f:
            staged = Path(f.name)
            os.fchmod(f.fileno(), 0o644)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(staged, target)  # Raises FileExistsError; never overwrites.
    except FileExistsError:
        print('BLOQUEADO: destino apareceu durante instalação. Não sobrescrevendo.')
        return 2
    except OSError as exc:
        print('Falha ao gravar configuração:', exc)
        return 1
    finally:
        if staged is not None:
            try:
                staged.unlink(missing_ok=True)
            except OSError:
                pass
    print('INSTALADO:', target)
    print('NENHUM serviço reiniciado; configuração entra em vigor no próximo login/reboot do PipeWire.')
    print('Não reative os serviços BAM antigos. Consulte LEIA-ME.md antes de reiniciar.')
    return 0


def rollback(target: Path) -> int:
    if os.geteuid() == 0:
        print('BLOQUEADO: execute sem sudo.')
        return 2
    if target.is_symlink():
        print('BLOQUEADO: destino é link simbólico.')
        return 2
    if not target.exists():
        print('Nada a reverter: configuração não encontrada.')
        return 0
    try:
        if not target.is_file() or target.read_text(encoding='utf-8') != generated_config():
            print('BLOQUEADO: conteúdo modificado; não vou remover arquivo desconhecido.')
            return 2
        target.unlink()
    except OSError as exc:
        print('Falha ao remover arquivo:', exc)
        return 1
    print('REVERTIDO: removida somente nossa configuração. Reinicie a sessão de áudio')
    print('ou o computador, quando conveniente, para os nove sinks desaparecerem.')
    return 0


def verify(target: Path) -> int:
    print(VERSION, '— diagnóstico somente leitura')
    print('Configuração instalada:', target.is_file() and not target.is_symlink() and target.read_text(encoding='utf-8', errors='replace') == generated_config())
    actual, err = sinks()
    if actual is None:
        print('Pactl indisponível:', err)
        return 2
    present = [name for name in NAMES if name in actual]
    print(f'Saídas virtuais presentes: {len(present)}/{len(NAMES)}')
    for name in NAMES:
        print(' ', name, 'OK' if name in actual else 'AUSENTE')
    r = run('pactl', 'get-default-sink')
    if r.returncode == 0:
        default = r.stdout.strip()
        print('Saída padrão:', default)
        if default in NAMES:
            print('ATENÇÃO: uma saída virtual tornou-se padrão do sistema.')
            print('Selecione a saída física desejada nas configurações de som do GNOME.')
    units, err = active_bam_units()
    print('Serviços/timers BAM ativos:', ', '.join(units or []) if units is not None else 'desconhecido: ' + err)
    print('Importante: neste estágio as saídas não têm pontes para Monitor/Stream;')
    print('enviar áudio a elas pode resultar em silêncio até a integração futura.')
    return 0 if len(present) == len(NAMES) and not units else 1


def main() -> int:
    p = argparse.ArgumentParser(description=VERSION)
    action = p.add_mutually_exclusive_group(required=True)
    for s in ('check', 'apply', 'rollback', 'verify'):
        action.add_argument('--' + s, action='store_true')
    args = p.parse_args()
    dest = config_dir() / FILENAME
    if args.check:
        return 0 if check(dest)[0] else 2
    if args.apply:
        return apply(dest)
    if args.rollback:
        return rollback(dest)
    return verify(dest)


if __name__ == '__main__':
    sys.exit(main())
