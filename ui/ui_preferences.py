"""Small UI-only preferences; does not alter BAM audio configuration."""
import json
import os
from pathlib import Path
import re
import tempfile

SCHEMA = 1
VALID_KEY = re.compile(r'^[a-z0-9][a-z0-9._-]{0,100}$')


def settings_path():
    # The opt-in preview uses its own preferences, but remains connected to
    # the real BAM backend for responsive fader and meter testing.
    if os.environ.get('BAM_UI_PREVIEW') == '1':
        state = os.environ.get('XDG_STATE_HOME')
        folder = Path(state).expanduser() if state else Path.home() / '.local/state'
        return folder / 'bam-ui-v0.9.11-preview' / 'ui-settings.json'
    base = os.environ.get('XDG_CONFIG_HOME')
    root = Path(base).expanduser() if base else Path.home() / '.config'
    return root / 'bam-rust' / 'ui-settings.json'


def normalize(data):
    if not isinstance(data, dict) or data.get('schema') != SCHEMA:
        return {'schema': SCHEMA, 'only_active': False, 'linked': {}, 'link_ratios': {}, 'channel_order': []}
    linked = data.get('linked')
    linked = linked if isinstance(linked, dict) else {}
    ratios = data.get('link_ratios')
    ratios = ratios if isinstance(ratios, dict) else {}
    raw_order = data.get('channel_order', [])
    if not isinstance(raw_order, list):
        raw_order = []
    channel_order = []
    for value in raw_order[:64]:
        if isinstance(value, str) and VALID_KEY.fullmatch(value) and value not in channel_order:
            channel_order.append(value)
    cleaned = {key: True for key, value in linked.items()
               if isinstance(key, str) and VALID_KEY.fullmatch(key) and value is True}
    clean_ratios = {key: value for key, value in ratios.items()
                    if key in cleaned and isinstance(value, list) and len(value) == 2
                    and all(type(v) is int and 1 <= v <= 100 for v in value)}
    return {
        'schema': SCHEMA,
        'view': 'table' if data.get('view')=='table' else 'cards',
        'only_active': data.get('only_active') is True,
        'linked': cleaned,
        'link_ratios': clean_ratios,
        'channel_order': channel_order,
    }


def load_preferences(path=None):
    target = Path(path) if path is not None else settings_path()
    try:
        if target.stat().st_size > 32_768:
            return normalize(None)
        return normalize(json.loads(target.read_text(encoding='utf-8')))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return normalize(None)


def save_preferences(data, path=None):
    target = Path(path) if path is not None else settings_path()
    payload = (json.dumps(normalize(data), ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode('utf-8')
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=target.parent, delete=False) as f:
            temporary = Path(f.name)
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
