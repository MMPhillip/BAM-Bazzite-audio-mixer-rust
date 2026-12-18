#!/usr/bin/env python3
"""BAM device discovery and explicit user-selected source/monitor controls.

Inventory uses read-only PipeWire-Pulse queries. Mutations are opt-in from the
GTK device picker, executed in worker threads and never alter system audio
output defaults, app routing, masters or microphones except when explicitly
selecting the *system default microphone*.
"""
import json
import re
import subprocess
import threading


class DeviceInventoryError(RuntimeError):
    pass


_DEVICE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:@+-]{1,240}$')
_SELECT_LOCK = threading.Lock()


def _call(argv, timeout=5, allow_failure=False):
    try:
        run = subprocess.run([str(part) for part in argv], capture_output=True,
                             text=True, errors='replace', timeout=timeout,
                             check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DeviceInventoryError('PipeWire/BAM indisponível: ' + str(exc)) from exc
    if run.returncode and not allow_failure:
        raise DeviceInventoryError((run.stderr or run.stdout or 'Comando não concluído').strip()[:190])
    return run


def _list_json(category):
    raw = _call(['pactl', '-f', 'json', 'list', category]).stdout
    try:
        values = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise DeviceInventoryError('Resposta JSON do PipeWire inválida') from exc
    if not isinstance(values, list):
        raise DeviceInventoryError('Lista de dispositivos inesperada')
    return values


def _parse_devices(raw, prefix):
    try:
        values = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError) as exc:
        raise DeviceInventoryError('Lista de dispositivos inválida') from exc
    if not isinstance(values, list):
        raise DeviceInventoryError('Lista de dispositivos inesperada')
    seen, items = set(), []
    for item in values:
        if not isinstance(item, dict):
            continue
        name = item.get('name')
        if (not isinstance(name, str) or not _DEVICE.fullmatch(name)
                or name.endswith('.monitor') or name.startswith(('bam_', 'bam-'))):
            continue
        if name in seen:
            raise DeviceInventoryError('Dispositivo duplicado: ' + name)
        seen.add(name)
        props = item.get('properties') or {}
        if not isinstance(props, dict):
            props = {}
        description = (props.get('device.description') or
                       props.get('node.description') or
                       item.get('description') or name)
        if not isinstance(description, str) or not description.strip():
            description = name
        items.append({'name': name, 'description': description.strip()[:120]})
    return sorted(items, key=lambda x: (x['description'].casefold(), x['name']))


def parse_physical_outputs(raw):
    return _parse_devices(raw, 'output')


def parse_microphones(raw):
    # Physical sources only; virtual monitor sources are deliberately excluded.
    return _parse_devices(raw, 'input')


def list_physical_outputs():
    return parse_physical_outputs(_list_json('sinks'))


def list_microphones():
    return parse_microphones(_list_json('sources'))


def default_microphone():
    result = _call(['pactl', 'get-default-source']).stdout.strip()
    if not _DEVICE.fullmatch(result) or result.startswith(('bam_', 'bam-')):
        return None
    return result


def _require_fresh_selection(name, choices):
    if not isinstance(name, str) or not _DEVICE.fullmatch(name):
        raise DeviceInventoryError('Identificador de dispositivo recusado')
    if name not in {item['name'] for item in choices}:
        raise DeviceInventoryError('Dispositivo desconectado ou perfil alterado. Abra o seletor novamente.')
    return name


def select_primary_microphone(name):
    """Explicitly change the default capture source; no app stream is moved."""
    with _SELECT_LOCK:
        _require_fresh_selection(name, list_microphones())
        previous = default_microphone()
        if previous == name:
            return name
        _call(['pactl', 'set-default-source', name])
        if default_microphone() != name:
            if previous and previous in {item['name'] for item in list_microphones()}:
                _call(['pactl', 'set-default-source', previous], allow_failure=True)
            raise DeviceInventoryError('O PipeWire não confirmou o microfone selecionado')
        return name


if __name__ == '__main__':
    try:
        print('SAÍDAS:')
        for item in list_physical_outputs():
            print('  ' + item['description'] + ' | ' + item['name'])
        print('MICROFONES:')
        for item in list_microphones():
            print('  ' + item['description'] + ' | ' + item['name'])
    except DeviceInventoryError as exc:
        raise SystemExit('ERRO: ' + str(exc))


def selected_microphone():
    name = default_microphone()
    found = next((item for item in list_microphones() if item['name'] == name), None)
    return found or {'name': name, 'description': 'Nenhum microfone físico selecionado'}


def selected_devices(kind):
    if kind == 'monitor':
        return {'items': list_physical_outputs()}
    if kind == 'microphone':
        items = list_microphones()
        selected = default_microphone()
        return {'items': items, 'selected': next((it for it in items if it['name'] == selected),
                                                 {'name': selected, 'description': 'Selecionar microfone'})}
    raise DeviceInventoryError('Tipo de dispositivo desconhecido')


_MIC_PERCENT = re.compile(r'(?<!\d)(\d{1,3})%')


def parse_microphone_volume(text):
    """Extract the first channel's observed Pulse volume (no inferred value)."""
    match = _MIC_PERCENT.search(text if isinstance(text, str) else '')
    if not match:
        raise DeviceInventoryError('O PipeWire não informou o volume do microfone')
    percent = int(match.group(1))
    if percent < 0 or percent > 150:
        raise DeviceInventoryError('Volume do microfone fora da faixa suportada')
    return min(100, percent)


def read_microphone_volume(name):
    """Read the explicitly selected physical source; no signal capture here."""
    if not isinstance(name, str) or not _DEVICE.fullmatch(name):
        raise DeviceInventoryError('Microfone inválido')
    return parse_microphone_volume(_call(['pactl', 'get-source-volume', name]).stdout)


def set_microphone_volume(name, percent):
    """Change input capture gain on the *current default microphone* only.

    This also affects apps using this source. It is NOT a monitoring mix or an
    OBS-only Stream fader. Disconnected/changed devices are rejected fail-closed.
    """
    if type(percent) is not int or not 0 <= percent <= 100:
        raise DeviceInventoryError('Volume deve estar entre 0 e 100%')
    if not isinstance(name, str) or not _DEVICE.fullmatch(name):
        raise DeviceInventoryError('Microfone inválido')
    if default_microphone() != name:
        raise DeviceInventoryError('O microfone principal mudou; atualize o seletor')
    _call(['pactl', 'set-source-volume', name, f'{percent}%'], timeout=4)
    return read_microphone_volume(name)


def capture_cards():
    """Enumerate hardware inputs using the same device names as the passive meter."""
    from bam_microphone_meter import SOURCE_NAME
    result=[]
    for item in list_microphones():
        name=item['name']
        if SOURCE_NAME.fullmatch(name) and not name.endswith('.monitor'):
            try:
                result.append((name,item['description'],read_microphone_volume(name)))
            except DeviceInventoryError:
                continue
    return result


def set_capture_gain(name,percent):
    from bam_microphone_meter import SOURCE_NAME
    if type(percent) is not int or not 0<=percent<=100:
        raise DeviceInventoryError('Volume inválido')
    if not isinstance(name,str) or not SOURCE_NAME.fullmatch(name) or name.endswith('.monitor'):
        raise DeviceInventoryError('Entrada inválida')
    _require_fresh_selection(name,list_microphones())
    _call(['pactl','set-source-volume',name,f'{percent}%'],timeout=4)
    return read_microphone_volume(name)
