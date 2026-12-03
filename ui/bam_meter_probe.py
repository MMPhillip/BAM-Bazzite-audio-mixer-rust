#!/usr/bin/env python3
"""Read-only peak probe for BAM Rust/PipeWire-Pulse.

Uses only `bamctl * status`, `pactl ... list`, and passive monitor-source
recording via `parec`/`pacat`. Audio is NEVER written to disk and no audio
graph objects, routes, gains, settings, or services are changed.
"""
from __future__ import annotations

import argparse
from array import array
import json
import math
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import time

RATE = 48000
PCM_FORMAT = 's16le'
ALLOWED_DURATION = (2, 25)


class ProbeError(Exception):
    pass


def run_readonly(args, timeout=6):
    try:
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProbeError(f'Nao foi possivel executar {args[0]}: {exc}') from exc
    stdout = p.stdout.decode('utf-8', errors='replace').strip()
    if p.returncode:
        stderr = p.stderr.decode('utf-8', errors='replace').strip()
        raise ProbeError(f'{" ".join(args)}: {stderr or stdout}')
    return stdout


def parse_field(text, field):
    found = re.search(r'(?:^|\s)' + re.escape(field) + r'=([^\s]+)', text)
    if not found:
        raise ProbeError(f'Campo {field} ausente na resposta BAM: {text[:170]}')
    return found.group(1)


def bam_sinks(bamctl):
    dual = run_readonly([str(bamctl), 'dual', 'status'])
    if not dual.startswith('OK dual '):
        raise ProbeError('O Dual Mix nao esta disponivel.')
    monitor_virtual = parse_field(dual, 'monitor_name')
    stream = parse_field(dual, 'stream_name')
    physical_status = run_readonly([str(bamctl), 'monitor', 'status'])
    if not physical_status.startswith('OK monitor '):
        raise ProbeError('BAM Monitor nao esta conectado a saida fisica.')
    physical = parse_field(physical_status, 'sink_name')
    if len({monitor_virtual, stream, physical}) != 3:
        raise ProbeError('Saidas do BAM nao sao distintas.')
    return {'monitor': physical, 'stream': stream}


def sources_for_outputs(names, sinks, sources):
    """Locate actual Pulse monitor sources without assuming numeric IDs.

    PipeWire-Pulse/PulseAudio variants may report monitor_of_sink as an
    integer sink index, a sink name, or omit it while exposing
    monitor_of_sink_name / sink.monitor_source. An exact .monitor source-name
    match is also valid and avoids confusing an input with a monitor.
    """
    sinks_by_name = {}
    for sink in sinks:
        if not isinstance(sink, dict) or not isinstance(sink.get('name'), str):
            continue
        sinks_by_name[sink['name']] = sink
    sources_by_name = {src['name']: src for src in sources
                       if isinstance(src, dict) and isinstance(src.get('name'), str)}
    sources_by_index = {str(src['index']): src for src in sources
                        if isinstance(src, dict) and 'index' in src and
                        isinstance(src.get('name'), str)}

    def belongs_to_sink(source, sink_name, sink_id):
        # Metadata contradicting our candidate's sink is unsafe to ignore.
        by_name = source.get('monitor_of_sink_name')
        if isinstance(by_name, str) and by_name and by_name != sink_name:
            return False
        parent = source.get('monitor_of_sink')
        if parent is not None and str(parent) not in (sink_id, sink_name):
            # Unset/invalid sentinel is only acceptable for an explicitly
            # named monitor (.monitor) or the sink's monitor_source field.
            if str(parent) not in ('4294967295', '-1', ''):
                return False
        return True

    found = {}
    for bus, sink_name in names.items():
        sink = sinks_by_name.get(sink_name)
        if sink is None:
            raise ProbeError(f'Saida {bus} desapareceu: {sink_name}')
        sink_id = str(sink.get('index', ''))
        candidates = []
        # Most authoritative: sink directly names its monitor source.
        explicit = sink.get('monitor_source')
        if explicit is not None:
            candidate = sources_by_name.get(str(explicit)) or sources_by_index.get(str(explicit))
            if candidate:
                candidates.append(candidate)
        # Pulse may give source->sink by index or by name.
        for src in sources_by_name.values():
            if src.get('monitor_of_sink_name') == sink_name or str(src.get('monitor_of_sink')) in (sink_id, sink_name):
                candidates.append(src)
        # Exact conventional monitor source, present on PipeWire-Pulse.
        conventional = sources_by_name.get(sink_name + '.monitor')
        if conventional:
            candidates.append(conventional)
        selected = next((c['name'] for c in candidates
                         if belongs_to_sink(c, sink_name, sink_id)), None)
        if not selected:
            samples = ', '.join(n for n in sources_by_name if n.endswith('.monitor'))
            raise ProbeError(f'Fonte monitor ausente para {bus}: {sink_name}; '
                             f'fontes monitor encontradas: {samples or "nenhuma"}')
        found[bus] = selected
    if len(set(found.values())) != len(found):
        raise ProbeError('Monitor e Stream apontam para a mesma fonte; abortando.')
    return found


def identify_sources(bamctl):
    names = bam_sinks(bamctl)
    sinks = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sinks']))
    sources = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sources']))
    if not isinstance(sinks, list) or not isinstance(sources, list):
        raise ProbeError('Resposta inesperada do pactl.')
    found = sources_for_outputs(names, sinks, sources)
    return names, found


def pcm_peak_s16le(payload):
    """Compute the largest absolute sample in a signed little-endian PCM block."""
    if len(payload) % 2:
        payload = payload[:-1]
    if not payload:
        return 0.0
    samples = array('h')
    samples.frombytes(payload)
    if sys.byteorder != 'little':
        samples.byteswap()
    return min(1.0, max(abs(i) for i in samples) / 32768)


def dbfs(peak):
    if peak <= 0:
        return '-inf'
    return f'{max(-90., 20 * math.log10(min(1., peak))):.1f}'


def recorder_command(binary, source):
    if Path(binary).name not in ('parec', 'pacat'):
        raise ProbeError('Gravador invalido.')
    if not source or len(source) > 256 or '\0' in source:
        raise ProbeError('Nome de fonte invalido.')
    return [binary, '--record', '--raw', f'--device={source}',
            f'--format={PCM_FORMAT}', f'--rate={RATE}', '--channels=2']


def capture(sources, seconds, interval, recorder, output=print):
    """Capture PCM only in RAM; use select so silent sources cannot block."""
    procs = {}
    by_fd = {}
    pending = {}
    peaks = {'monitor': 0.0, 'stream': 0.0}
    had_signal = {'monitor': False, 'stream': False}
    try:
        for bus, src in sources.items():
            proc = subprocess.Popen(recorder_command(recorder, src),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, bufsize=0)
            procs[bus] = proc
            fd = proc.stdout.fileno()
            os.set_blocking(fd, False)
            by_fd[fd] = bus
            pending[bus] = b''
        start = time.monotonic()
        last = start
        while time.monotonic() - start < seconds:
            now = time.monotonic()
            timeout = max(0, min(.20, interval - (now - last), seconds - (now - start)))
            ready, _, _ = select.select(list(by_fd), [], [], timeout) if by_fd else ([], [], [])
            for fd in ready:
                bus = by_fd[fd]
                data = os.read(fd, 16384)
                if not data:
                    del by_fd[fd]
                    continue
                data = pending[bus] + data
                complete = len(data) & ~1
                pending[bus] = data[complete:]
                peak = pcm_peak_s16le(data[:complete])
                peaks[bus] = max(peaks[bus], peak)
                if peak:
                    had_signal[bus] = True
            now = time.monotonic()
            if now - last >= interval:
                output(f'[{now - start:4.1f}s] MONITOR {dbfs(peaks["monitor"]):>6} dBFS   '
                       f'STREAM {dbfs(peaks["stream"]):>6} dBFS')
                peaks = {'monitor': 0.0, 'stream': 0.0}
                last = now
            if not by_fd:
                raise ProbeError('Os dois gravadores encerraram inesperadamente.')
        output('Sinal detectado: ' + ', '.join(f'{b}={"sim" if had_signal[b] else "nao"}'
                                              for b in ('monitor', 'stream')))
    finally:
        for p in procs.values():
            if p.poll() is None:
                p.terminate()
            try:
                p.wait(timeout=1)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=1)
            if p.stdout:
                p.stdout.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description='BAM: medir picos de Monitor e Stream (somente leitura).')
    parser.add_argument('--bamctl', default=str(Path.home() / 'Documentos/Projetos de programação/BAM-rust/bam-rust-alpha-native-linux-x86_64/bamctl'))
    parser.add_argument('--check', action='store_true', help='Identifica fontes sem iniciar capturas.')
    parser.add_argument('--seconds', type=int, default=8)
    parser.add_argument('--interval', type=float, default=.5)
    args = parser.parse_args(argv)
    if not ALLOWED_DURATION[0] <= args.seconds <= ALLOWED_DURATION[1]:
        parser.error('A duracao deve estar entre 2 e 25 segundos.')
    if not .2 <= args.interval <= 2:
        parser.error('Intervalo deve ser entre .2 e 2 segundos.')
    try:
        names, sources = identify_sources(Path(args.bamctl))
        print('Dispositivos verificados (somente leitura):')
        for bus in ('monitor', 'stream'):
            print(f'  {bus.upper()}: {names[bus]}')
            print(f'    fonte: {sources[bus]}')
        if args.check:
            print('OK: duas fontes encontradas. Nenhum gravador foi iniciado.')
            return 0
        recorder = shutil.which('parec') or shutil.which('pacat')
        if not recorder:
            raise ProbeError('Nem parec nem pacat estao instalados. Nao altere o sistema por enquanto.')
        print(f'Capturando picos por {args.seconds}s, somente em memoria. Inicie áudio em qualquer aplicativo:')
        capture(sources, args.seconds, args.interval, recorder)
    except (ProbeError, OSError, ValueError, json.JSONDecodeError) as exc:
        print('ERRO (nenhum dispositivo ou configuracao alterados):', exc, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
