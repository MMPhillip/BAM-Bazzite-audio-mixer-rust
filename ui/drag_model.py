"""Pure DnD payload and output ordering rules; no audio-server writes."""
from ui_preferences import VALID_KEY

APP_PREFIX = 'bam-app:'
CHANNEL_PREFIX = 'bam-output:'


def drag_payload(kind, identifier):
    """Never transport shell commands or file paths in GTK drag messages."""
    if not isinstance(identifier, str) or not VALID_KEY.fullmatch(identifier):
        raise ValueError('invalid BAM identifier')
    if kind == 'app':
        return APP_PREFIX + identifier
    if kind == 'channel':
        return CHANNEL_PREFIX + identifier
    raise ValueError('unknown drag type')


def parse_payload(text):
    if not isinstance(text, str) or len(text) > 120:
        return None
    for prefix, kind in ((APP_PREFIX, 'app'), (CHANNEL_PREFIX, 'channel')):
        if text.startswith(prefix):
            key = text[len(prefix):]
            return (kind, key) if VALID_KEY.fullmatch(key) else None
    return None


def reorder(order, source, target, before=True):
    """Move exactly one existing channel relative to another; keep identities.

    Invalid/obsolete payloads are ignored. No API call or audio movement.
    """
    keys = list(dict.fromkeys(order))
    if source not in keys or target not in keys or source == target:
        return keys
    keys.remove(source)
    index = keys.index(target) + (not bool(before))
    keys.insert(index, source)
    return keys


def reconcile_order(saved, available):
    """Restore user arrangement, append new outputs once, remove deleted keys."""
    available = list(dict.fromkeys(available))
    current = set(available)
    old = [k for k in (saved if isinstance(saved, list) else ())
           if k in current]
    return list(dict.fromkeys(old + available))


class LiveCardDrag:
    """UI-only order preview; no audio/IPC/disk operations until commit.

    GTK retains original output identifiers; user preferences persist only
    after a successful drop. A rejected/cancelled drag restores the initial
    visual order without changing channel assignments.
    """
    def __init__(self):
        self.source = None
        self.original = []
        self.preview = []
        self.committed = False

    def begin(self, order, source):
        if self.source is not None or source not in order:
            return False
        self.source = source
        self.original = list(order)
        self.preview = list(order)
        self.committed = False
        return True

    def hover(self, target, before=True):
        if self.source is None or target not in self.preview or target == self.source:
            return None
        next_order = reorder(self.preview, self.source, target, before)
        if next_order == self.preview:
            return None
        self.preview = next_order
        return list(self.preview)

    def commit(self):
        if self.source is None:
            return None
        self.committed = True
        return list(self.preview)

    def end(self):
        if self.source is None:
            return None
        result = list(self.preview if self.committed else self.original)
        self.source = None
        self.original = []
        self.preview = []
        self.committed = False
        return result
