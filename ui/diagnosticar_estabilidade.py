#!/usr/bin/env python3
"""Non-invasive process + audio-graph snapshot for BAM v0.9.24.

No writes, signals, subscriptions, module loads/unloads, device changes, or audio
captures. /proc sampling is deliberately separate from the mixer UI/engine.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

# Exact script or binary names only. Never print arbitrary process commands.
SCRIPT_NAMES = {"bam_ui.py": "Interface GTK", "control_api.py": "API de controle",
                "engine.py": "Motor Python", "bam-daemon": "Daemon Rust"}


def identify_process(cmdline_bytes: bytes) -> str | None:
    parts = [p.decode('utf-8', 'replace') for p in cmdline_bytes.split(b'\x00') if p]
    # Ignore argv strings that aren't actual executable arguments.
    for arg in parts[:5]:
        if '=' in arg and not arg.endswith('.py'):
            continue
        label = SCRIPT_NAMES.get(Path(arg).name)
        if label:
            return label
    return None


def parse_proc_stat(line: str) -> dict:
    # The process name may contain spaces and parentheses.
    close = line.rfind(')')
    if close < 0 or '(' not in line[:close]:
        raise ValueError('Invalid /proc stat record')
    fields = line[close+1:].strip().split()  # starts at field 3
    if len(fields) < 22:
        raise ValueError('Truncated /proc stat record')
    return {'state': fields[0], 'ticks': int(fields[11]) + int(fields[12]),
            'rss_pages': int(fields[21])}


def collect_processes(proc_root: Path = Path('/proc')) -> dict[int, dict]:
    found = {}
    for path in proc_root.iterdir():
        if not path.name.isdecimal():
            continue
        try:
            label = identify_process((path / 'cmdline').read_bytes())
            if not label:
                continue
            stat = parse_proc_stat((path / 'stat').read_text())
            if stat['state'] == 'Z':
                continue
            found[int(path.name)] = {'label': label, **stat}
        except (OSError, ValueError, PermissionError):
            continue  # Racing process exit or protected process; never fail overall
    return found


def proc_deltas(previous: dict, current: dict, elapsed: float,
                ticks_per_second: int, page_size: int) -> list[dict]:
    result = []
    for pid, state in sorted(current.items()):
        before = previous.get(pid)
        # PID reused or process replaced: no meaningful CPU delta.
        cpu_pct = None
        if before and before['label'] == state['label'] and elapsed > 0:
            diff = state['ticks'] - before['ticks']
            if diff >= 0:
                cpu_pct = round(100.0 * diff / ticks_per_second / elapsed, 2)
        result.append({'pid': pid, 'component': state['label'],
                       'cpu_percent': cpu_pct,
                       'rss_mib': round(max(0, state['rss_pages']) * page_size / 1048576.0, 2)})
    return result


def pactl_count(arguments: list[str]) -> dict:
    if not shutil.which('pactl'):
        return {'available': False, 'error': 'pactl ausente'}
    try:
        r = subprocess.run(['pactl', *arguments], capture_output=True, text=True,
                           timeout=3, check=False)
        if r.returncode:
            return {'available': False, 'error': 'servidor Pulse não respondeu'}
        lines = [line for line in r.stdout.splitlines() if line.strip()]
        return {'available': True, 'count': len(lines),
                'bam_count': sum('bam' in line.lower() for line in lines)}
    except (OSError, subprocess.TimeoutExpired):
        return {'available': False, 'error': 'pactl expirou ou falhou'}


def audio_graph_snapshot() -> dict:
    return {name: pactl_count(args) for name, args in (
        ('sinks', ['list', 'short', 'sinks']),
        ('sink_inputs', ['list', 'short', 'sink-inputs']),
        ('modules', ['list', 'short', 'modules']))}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='BAM v0.9.24: diagnóstico somente leitura')
    parser.add_argument('--segundos', type=float, default=15, help='Duração: 2 a 120 segundos')
    parser.add_argument('--intervalo', type=float, default=1.0, help='Amostragem: 0,2 a 5 segundos')
    parser.add_argument('--json', action='store_true', help='Relatório JSON sem dados pessoais')
    args = parser.parse_args(argv)
    if not 2 <= args.segundos <= 120 or not 0.2 <= args.intervalo <= 5:
        parser.error('--segundos deve estar entre 2 e 120; --intervalo entre 0.2 e 5')
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        parser.error('Não executar como root')
    hz = os.sysconf('SC_CLK_TCK')
    pagesize = os.sysconf('SC_PAGE_SIZE')
    start_graph = audio_graph_snapshot()
    records: dict[tuple[int, str], dict] = {}
    previous = collect_processes()
    last = time.monotonic()
    start = last
    samples = 0
    while True:
        remain = args.segundos - (time.monotonic() - start)
        if remain <= 0:
            break
        time.sleep(min(args.intervalo, remain))
        current_time = time.monotonic()
        current = collect_processes()
        for row in proc_deltas(previous, current, current_time - last, hz, pagesize):
            key = (row['pid'], row['component'])
            rec = records.setdefault(key, {'pid': row['pid'], 'component': row['component'],
                                           'cpu_peak_percent': 0.0, 'rss_peak_mib': 0.0,
                                           'cpu_samples': 0})
            if row['cpu_percent'] is not None:
                rec['cpu_peak_percent'] = max(rec['cpu_peak_percent'], row['cpu_percent'])
                rec['cpu_samples'] += 1
            rec['rss_peak_mib'] = max(rec['rss_peak_mib'], row['rss_mib'])
        previous, last = current, current_time
        samples += 1
    end_graph = audio_graph_snapshot()
    changes = [name for name in start_graph if start_graph[name].get('available') and
               end_graph[name].get('available') and
               start_graph[name].get('count') != end_graph[name].get('count')]
    report = {'version': '0.9.24', 'mode': 'read-only', 'seconds': round(last-start, 2),
              'samples': samples, 'processes': list(records.values()),
              'graph_before': start_graph, 'graph_after': end_graph,
              'changed_graph_counts': changes,
              'notes': ['Mede uso de processos, não latência da interface ou áudio.',
                        'Mudança nas contagens do grafo não prova chiado ou falha.',
                        'Nenhum volume, rota ou serviço foi alterado.']}
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f'BAM v0.9.24 | leitura apenas | {report["seconds"]}s | {samples} amostras')
        if not report['processes']:
            print('Nenhum processo BAM identificado nesta sessão.')
        for rec in report['processes']:
            print(f'{rec["component"]} PID={rec["pid"]}: CPU pico {rec["cpu_peak_percent"]:.1f}% ' 
                  f'| RAM pico {rec["rss_peak_mib"]:.1f} MiB ' 
                  f'({rec["cpu_samples"]} amostras de CPU)')
        for key, state in end_graph.items():
            if state.get('available'):
                print(f'{key}: {state["count"]} elementos ({state["bam_count"]} associados a BAM)')
            else:
                print(f'{key}: indisponível ({state["error"]})')
        if changes:
            print('Contagens do grafo mudaram durante a coleta:', ', '.join(changes))
        print('Não houve alterações de volume, conexões ou serviços.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
