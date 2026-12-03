"""PipeWire monitor-source discovery helpers for the current BAM mixer.

Read-only: no legacy daemon or command-line backend dependencies.
"""
import subprocess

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


