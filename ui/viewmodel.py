"""Pure presentation helpers for BAM Mixer; safe to test without GTK/PipeWire."""
from collections.abc import Mapping

STATUS = {
    'healthy': ('EM EXECUÇÃO', 'good'),
    'idle': ('SEM ÁUDIO', 'neutral'),
    'staged': ('NÃO ATIVADO', 'warning'),
    'pending': ('AGUARDANDO', 'warning'),
    'routing': ('CONECTANDO', 'warning'),
    'recovering': ('RECUPERAÇÃO', 'warning'),
    'reconciling': ('SINCRONIZANDO', 'warning'),
    'service_inactive': ('SERVIÇO PARADO', 'danger'),
}


def status_badge(channel):
    if not isinstance(channel, Mapping):
        return ('INDISPONÍVEL', 'danger')
    return STATUS.get(channel.get('status'), ('INDISPONÍVEL', 'danger'))


def ordered_channels(channels):
    """Stable, visible-first channel ordering; no changes to underlying preferences."""
    return sorted(channels, key=lambda c: (
        not bool(c.get('enabled', True)),
        c.get('status') != 'healthy',
        str(c.get('name') or c.get('app') or '').casefold(),
        str(c.get('app') or ''),
    ))


def new_applications(discovered, channels):
    known = {app for c in channels for app in (c.get('apps') or [c.get('app')])}
    return sorted(((k, str((v or {}).get('label') or k))
                   for k, v in discovered.items()
                   if isinstance(k, str) and k not in known),
                  key=lambda pair: pair[1].casefold())


def volume_text(value):
    if isinstance(value, bool):
        return '—'
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return '—'
    if not 0 <= number <= 100:
        return '—'
    return f'{number}%'


def summary(channels):
    active = sum(1 for ch in channels if ch.get('status') == 'healthy')
    staged = sum(1 for ch in channels if not ch.get('enabled', True))
    streaming = sum(1 for ch in channels if ch.get('enabled', True) and ch.get('stream_enabled', False))
    return active, streaming, staged


def proportional_link(old_primary, old_secondary, new_primary):
    """Keep the secondary fader proportional without exceeding the API's 0..100 range."""
    a = max(0, min(100, int(old_primary)))
    b = max(0, min(100, int(old_secondary)))
    c = max(0, min(100, int(new_primary)))
    if not a:
        return b
    return max(0, min(100, round(b * c / a)))


def link_anchor(monitor, stream, last_monitor=100, last_stream=100, previous=None):
    """Persist a positive Monitor:Stream ratio, unaffected by zero crossing.

    If linking is enabled with a zero side, use the last known positive
    values (or a previous saved ratio) rather than latching that side at zero.
    """
    def positive(n):
        return type(n) is int and 1 <= n <= 100
    if positive(monitor) and positive(stream):
        return (monitor, stream)
    if isinstance(previous, (tuple, list)) and len(previous) == 2 and all(positive(n) for n in previous):
        return (previous[0], previous[1])
    a = monitor if positive(monitor) else last_monitor if positive(last_monitor) else 100
    b = stream if positive(stream) else last_stream if positive(last_stream) else 100
    return (a, b)


def linked_value(anchor, moved_field, moved_value):
    """Secondary gain from fixed positive ratio, including 0 -> positive.

    Both reach zero together; nonzero drag revives both. Rounding must never
    spuriously mute the secondary side when its ratio is positive.
    """
    if not (isinstance(anchor, (tuple,list)) and len(anchor)==2
            and all(type(x) is int and 1 <= x <= 100 for x in anchor)):
        raise ValueError('invalid linked fader ratio')
    if moved_field not in ('monitor_volume','stream_volume'):
        raise ValueError('invalid fader')
    if type(moved_value) is not int or not 0 <= moved_value <= 100:
        raise ValueError('invalid volume')
    if moved_value == 0:
        return 0
    numerator, denominator = ((anchor[1],anchor[0]) if moved_field=='monitor_volume'
                              else (anchor[0],anchor[1]))
    return min(100, max(1, round(moved_value * numerator / denominator)))
