#!/usr/bin/env python3
"""BAM diagnostics for verified real PCM sources, strictly read-only.

Only status/pactl listing and passive parec/pacat monitor capture. Never
writes audio devices, files, profiles or routing; no service restarts.
"""
import argparse
import sys
import time

import bam_meters
import bam_transport


def scan(samples=40, interval=.15, out=print):
    try:
        status = bam_transport.snapshot()
    except bam_transport.BAMError as exc:
        out('API indisponível: ' + str(exc))
        return 2
    mapping = {}
    out('BAM — diagnóstico de medidores (somente leitura)')
    for channel in status.get('channels', []):
        key = channel.get('app')
        sink = channel.get('sink_name')
        if channel.get('enabled', True) and bam_meters.channel_sink_name(key, sink):
            mapping[key] = sink
            out('Canal %s: saída validada %s' % (key, sink))
        else:
            out('Canal %s: saída persistente indisponível ou desativada' % key)
    sources = bam_meters.discover_persistent_channel_sources(mapping)
    for key, sink in mapping.items():
        source = sources.get('app:' + key)
        out('  %s: %s' % (key, source or 'fonte .monitor não encontrada'))
    master = bam_meters.discover_sources()
    out('MASTER: ' + (str(master) if master else 'fontes não identificadas'))
    meter = bam_meters.MeterService()
    if not meter.binary:
        out('ERRO: parec/pacat indisponível. Nenhuma alteração foi feita.')
        return 1
    meter.set_channel_sinks(mapping)
    found = {bus: 0.0 for bus in ('monitor', 'stream', *mapping)}
    seen = {bus: 0 for bus in found}
    available = {bus: False for bus in found}
    diagnostic = {}
    try:
        meter.start()
        out('Leitura em tempo real por %.1f s. Reproduza áudio em qualquer aplicativo.' % (samples * interval))
        for _ in range(samples):
            time.sleep(interval)
            live = meter.snapshot()
            live.update(meter.channel_snapshot())
            for bus in found:
                level = live.get(bus)
                if level is not None:
                    available[bus] = True
                    if level > 0:
                        seen[bus] += 1
                        found[bus] = max(found[bus], level)
        # Grab fresh timing counters *before* stopping recorder processes.
        diagnostic = meter.capture_diagnostics()
    finally:
        meter.close()
    for bus in found:
        value = found[bus]
        peak = bam_meters.dbfs(value)
        if not available[bus]:
            note = 'sem amostras recentes'
        elif not seen[bus]:
            note = 'amostras recebidas, sem sinal audível detectado'
        else:
            note = 'pico %.1f dBFS; %s leituras com áudio' % (peak, seen[bus])
        out('%s: %s' % (bus, note))
    out('Recepção PCM (latência solicitada: %d ms; período: %d ms):' %
        (bam_meters.RECORD_LATENCY_MS, bam_meters.RECORD_PROCESS_MS))
    for bus, metrics in sorted(diagnostic.items()):
        out('  %s: %d leituras, %d KiB, maior intervalo %d ms, última leitura há %s ms%s' %
            (bus, metrics['reads'], metrics['bytes'] // 1024,
             metrics['max_gap_ms'],
             metrics['age_ms'] if metrics['age_ms'] is not None else 'nenhuma',
             ' (captura interrompida)' if metrics['failed'] else ''))
    if not diagnostic:
        out('  Nenhuma captura iniciada. Confira fontes .monitor e disponibilidade do parec.')
    out('Nenhum volume, rota ou serviço foi modificado.')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--segundos', type=int, default=6, choices=range(2, 16),
                        metavar='2..15', help='Janela de leitura em segundos (padrão: 6)')
    args = parser.parse_args()
    return scan(samples=args.segundos * 10, interval=.1)


if __name__ == '__main__':
    sys.exit(main())
