#!/usr/bin/env python3
"""BAM Channel Manager 0.4.0: persistent configuration and app discovery.

These commands never modify audio directly. The independent backend/controller observes profiles and applies updates to
direct PipeWire Monitor and Stream bridges.
"""
import argparse
import fcntl
from contextlib import contextmanager
import json
import os
import re
import configparser
import functools
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

VERSION = '0.4.4'
MAX_CHANNELS = 9
# Hardware-independent, stable Pulse/PipeWire virtual playback destinations.
# These identifiers NEVER derive from a card label, app name, or process ID.
POOL_SLOTS = ('browser', 'music', 'system', 'game',
              'aux_1', 'aux_2', 'aux_3', 'aux_4', 'chat')
POOL_SINKS = {slot: 'bam_' + slot for slot in POOL_SLOTS}

def is_pool_sink(name):
    return isinstance(name, str) and name in POOL_SINKS.values()

def preferred_slot(key, profile):
    """No application/name-specific slot guessing.

    Existing explicit slots are preserved; missing slots are assigned
    in stable dictionary order by assign_pool_slots().
    """
    return None

def assign_pool_slots(channels):
    """Assign missing slots deterministically; never change a saved assignment.

    Callers pass a mutable channels copy under the existing configuration lock.
    Duplicate/invalid slots fail closed; no configuration is overwritten.
    """
    if not isinstance(channels, dict) or len(channels) > MAX_CHANNELS:
        raise ValueError('Número de cartões incompatível com o pool de nove saídas')
    used = set()
    for key, profile in channels.items():
        slot = profile.get('slot')
        if slot is not None:
            if slot not in POOL_SLOTS or slot in used:
                raise ValueError('Slot BAM inválido ou duplicado para ' + str(key))
            used.add(slot)
    # Legacy missing slots are allocated deterministically; no app-name guesses.
    for key, profile in channels.items():
        if profile.get('slot') is None:
            hint = preferred_slot(key, profile)
            if hint and hint not in used:
                profile['slot'] = hint
                used.add(hint)
    for key, profile in channels.items():
        if profile.get('slot') is None:
            slot = next((name for name in POOL_SLOTS if name not in used), None)
            if slot is None:
                raise ValueError('Não há slot livre no pool BAM')
            profile['slot'] = slot
            used.add(slot)
    return channels

def ensure_pool_slots():
    """One-time, atomic, restart-persistent migration preserving all cards/apps.

    Existing slots are never reallocated because a card is renamed. Called
    by the engine on startup, before any PipeWire modules are created.
    """
    with config_lock():
        config = load_config()
        channels = config['channels']
        before = {key: value.get('slot') for key, value in channels.items()}
        assign_pool_slots(channels)
        if before != {key: value.get('slot') for key, value in channels.items()}:
            atomic_json(CONFIG_PATH, config)
        return channels

CONFIG_DIR = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config'))) / 'bam-rust'
STATE_DIR = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state'))) / 'bam-rust-channel-manager'
CONFIG_PATH = CONFIG_DIR / 'channels.json'
PRESENCE_PATH = STATE_DIR / 'presence.json'
KNOWN_PATH = CONFIG_DIR / 'known-apps.json'
STOP = False
BLACKLIST = {'pipewire', 'pipewire-pulse', 'wireplumber',
             'pactl', 'pacat', 'parec', 'bamctl', 'bam-rust', 'bam-channel-manager',
             'gnome-shell', 'systemd', 'python3'}
# User-defined or PipeWire-declared application IDs are authoritative.
# No shipping aliases for particular browsers, players or messengers.
ALIAS = {}
PLAYBACK_ALIAS = {}


def command(*argv):
    p = subprocess.run(argv, capture_output=True, text=True, timeout=8)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout or 'Command failed').strip())
    return p.stdout


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, stage = tempfile.mkstemp(prefix='.bam-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            os.fchmod(file.fileno(), 0o600)
            json.dump(value, file, ensure_ascii=False, indent=2, sort_keys=True)
            file.write('\n')
            file.flush()
            os.fsync(file.fileno())
        os.replace(stage, path)
    finally:
        if os.path.exists(stage):
            os.unlink(stage)


@contextmanager
def config_lock():
    """Serialize CLI profile writes across processes; reads remain atomic."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    path = CONFIG_PATH.with_name(CONFIG_PATH.name + '.lock')
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def load_config():
    if not CONFIG_PATH.exists():
        return {'schema': 1, 'channels': {}}
    obj = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
    if not isinstance(obj, dict) or obj.get('schema') != 1 or not isinstance(obj.get('channels'), dict):
        raise RuntimeError('Unsupported channels.json schema; file was not modified')
    return obj



def ensure_chat_channel():
    """Append a ninth independent Chat card without changing any saved card.

    The existing eight IDs, sink mappings, gains, and application memberships
    are never renamed or repurposed. Save original bytes before first migration.
    """
    import uuid
    with config_lock():
        original = load_config()
        channels = original['channels']
        if any(isinstance(p, dict) and p.get('slot') == 'chat'
               for p in channels.values()):
            return False
        if len(channels) >= MAX_CHANNELS:
            raise ValueError('Perfil já contém nove canais sem slot Chat')
        # Validate old data first: never silently repair unrelated corruption.
        assign_pool_slots(channels)
        member_owners(original)
        key = 'ch-chat'
        while key in channels:
            key = 'ch-chat-' + uuid.uuid4().hex[:12]
        channels[key] = {'name': 'Chat', 'slot': 'chat', 'enabled': True,
                         'apps': [], 'monitor_volume': 100,
                         'stream_volume': 100, 'stream_enabled': True}
        assign_pool_slots(channels)
        member_owners(original)
        backup = CONFIG_PATH.with_name(
            'channels.before-chat-' + str(time.time_ns()) + '.json')
        if CONFIG_PATH.is_file():
            raw = CONFIG_PATH.read_bytes()
            fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as output:
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
        atomic_json(CONFIG_PATH, original)
        print('BAM: canal Chat registrado sem alterar os oito anteriores.' +
              (' Backup: ' + str(backup) if backup.is_file() else ''), flush=True)
        return True


def normalize_key(s):
    s = s.strip().lower()
    s = ALIAS.get(s, s)
    if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,100}', s):
        raise ValueError('Invalid app key; use a process binary or app ID, e.g. org.example.application')
    if s in BLACKLIST or s.startswith('bam_') or s.startswith('bam-'):
        raise ValueError('Protected/internal app: it cannot become a channel')
    return s



def remove_protected_members(config):
    """Return a sanitized copy of *only* reserved application memberships.

    Never rename channel IDs, change sinks, faders, or hide malformed profiles.
    A protected channel identity is still invalid and must be diagnosed.
    """
    import copy
    result = copy.deepcopy(config)
    removed = {}
    channels = result['channels']
    for key, profile in channels.items():
        # Reject a protected/invalid channel identifier instead of guessing a
        # replacement that could change references in the user's preferences.
        normalize_key(key)
        members = profile.get('apps')
        if members is None:
            continue
        if not isinstance(members, list) or len(members) > MAX_APPS_PER_CHANNEL:
            raise ValueError('Invalid application list in channel ' + key)
        kept = []
        for app in members:
            if not isinstance(app, str):
                raise ValueError('Invalid application in channel ' + key)
            if app in BLACKLIST or app.startswith(('bam_', 'bam-')):
                removed.setdefault(key, []).append(app)
            else:
                kept.append(app)
        if len(kept) != len(members):
            profile['apps'] = kept
    # Validate the entire proposed configuration BEFORE writing anything.
    assign_pool_slots(result['channels'])
    member_owners(result)
    return result, removed


def repair_protected_members():
    """Safely repair old profiles whose reserved app memberships block boot.

    Preserve an immutable backup of the exact original bytes, then atomically
    replace channels.json under the normal inter-process lock. If creating the
    backup fails, no profile is changed. Valid profiles are never rewritten.
    """
    with config_lock():
        original = load_config()
        cleaned, removed = remove_protected_members(original)
        if not removed:
            return {}
        raw = CONFIG_PATH.read_bytes()
        backup = CONFIG_PATH.with_name(
            CONFIG_PATH.stem + '.before-protected-fix-' + str(time.time_ns()) + '.json')
        # The config directory is user-owned and the backup must never
        # accidentally overwrite an earlier recovery file.
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, 'wb') as output:
                output.write(raw)
                output.flush()
                os.fsync(output.fileno())
        except Exception:
            backup.unlink(missing_ok=True)
            raise
        atomic_json(CONFIG_PATH, cleaned)
        print('BAM: associações internas inválidas removidas do perfil: ' +
              repr(removed) + '. Backup: ' + str(backup), flush=True)
        return removed


def get_app_key(stream):
    props = stream.get('properties') or {}
    if stream.get('owner_module') not in (None, -1, 4294967295, '4294967295', '-1', 'n/a', ''):
        # Loopbacks and module-owned streams are never app candidates.
        return None
    names = [props.get('application.id'), props.get('application.process.binary'),
             props.get('application.name')]
    # A protected app stays protected even if an alternate ID looks harmless.
    for raw in names:
        if not isinstance(raw, str):
            continue
        value = raw.strip().lower().rsplit('/', 1)[-1]
        if (value in BLACKLIST or value.startswith('bam_') or value.startswith('bam-')
                ):
            return None
    for raw in names:
        if not isinstance(raw, str) or not raw.strip():
            continue
        candidate = raw.strip()
        if '/' in candidate:
            candidate = candidate.rsplit('/', 1)[-1]
        candidate = PLAYBACK_ALIAS.get(candidate.lower(), candidate.lower())
        candidate = ALIAS.get(candidate, candidate)
        if candidate in {'flatpak', 'bwrap', 'bash', 'sh', 'python', 'python3'}:
            continue
        try:
            return normalize_key(candidate)
        except ValueError:
            continue
    return None


def observe(streams):
    apps = {}
    for stream in streams:
        key = get_app_key(stream)
        if not key:
            continue
        props = stream.get('properties') or {}
        info = apps.setdefault(key, {'label': str(props.get('application.name') or key),
                                     'streams': [], 'destinations': []})
        info['streams'].append(int(stream['index']))
        info['destinations'].append(stream.get('sink'))
    for info in apps.values():
        info['streams'].sort()
    return dict(sorted(apps.items()))


def scan():
    return observe(json.loads(command('pactl', '-f', 'json', 'list', 'sink-inputs')))


MAX_APPS_PER_CHANNEL = 8


def channel_apps(primary, profile):
    """Resolved real applications sharing ONE existing channel/transport.

    Legacy configs without `apps` use the previous anchor key only for migration.
    Explicit `apps=[]` is a perfectly valid, independent empty output channel.
    """
    primary = normalize_key(primary)
    members = profile.get('apps', [primary])
    if (not isinstance(members, list) or not 0 <= len(members) <= MAX_APPS_PER_CHANNEL):
        raise ValueError('Invalid application list in channel ' + primary)
    if any(type(app) is not str or normalize_key(app) != app for app in members):
        raise ValueError('Invalid application in channel ' + primary)
    if len(members) != len(set(members)):
        raise ValueError('Duplicated member in channel ' + primary)
    return tuple(members)


def member_owners(config):
    """Exact one-to-one app ownership; fail closed on overlapping channels."""
    channels = config['channels']
    result = {}
    for primary, profile in channels.items():
        for app in channel_apps(primary, profile):
            if app in result:
                raise ValueError(f'{app} already belongs to channel {result[app]}')
            result[app] = primary
    return result


def create_output(name):
    """Independent virtual output. Identity does NOT come from an app."""
    import uuid
    if (not isinstance(name, str) or not name.strip() or len(name.strip()) > 64
            or any(ord(char) < 32 or ord(char) == 127 for char in name)):
        raise ValueError('Nome do canal deve conter 1 a 64 caracteres sem caracteres de controle')
    with config_lock():
        config = load_config()
        if len(config['channels']) >= MAX_CHANNELS:
            raise ValueError('Limite de 9 saídas atingido')
        key = 'ch-' + uuid.uuid4().hex[:20]
        while key in config['channels']:
            key = 'ch-' + uuid.uuid4().hex[:20]
        # Stage empty outputs without touching the live PipeWire graph.
        # The user enables routing explicitly from the channel menu.
        config['channels'][key] = {'name': name.strip(), 'enabled': False,
            'apps': [], 'monitor_volume': 100, 'stream_volume': 100,
            'stream_enabled': True}
        assign_pool_slots(config['channels'])
        atomic_json(CONFIG_PATH, config)
    return {'app': key, 'channel_id': key, 'profile': config['channels'][key], 'applied': False}


def assign_app(channel, application):
    """Atomically move any application between independent outputs.

    Existing channel names, endpoints and faders never change. The audio
    engine performs the actual safe live graph transition on the next cycle.
    """
    channel, application = normalize_key(channel), normalize_key(application)
    with config_lock():
        config = load_config()
        if channel not in config['channels']:
            raise ValueError('Saída não encontrada: ' + channel)
        owners = member_owners(config)
        old = owners.get(application)
        if old == channel:
            return {'app': channel, 'member': application, 'previous_channel': old,
                    'apps': list(channel_apps(channel,config['channels'][channel])), 'applied': False}
        current = list(channel_apps(channel, config['channels'][channel]))
        if len(current) >= MAX_APPS_PER_CHANNEL:
            raise ValueError('Limite de 8 aplicativos nesta saída')
        if old:
            previous = list(channel_apps(old, config['channels'][old]))
            previous.remove(application)
            config['channels'][old]['apps'] = previous
        current.append(application)
        config['channels'][channel]['apps'] = current
        member_owners(config)  # validate transaction before atomic write
        atomic_json(CONFIG_PATH, config)
    try:
        remember_apps({application: application})
    except (OSError,ValueError,RuntimeError,json.JSONDecodeError) as exc:
        print('WARNING: app history unavailable: ' + str(exc), file=sys.stderr,flush=True)
    return {'app': channel, 'member': application, 'previous_channel': old,
            'apps': current, 'applied': False}


def unassign_app(channel, application):
    """Detach any member, even an original legacy anchor and even if active.

    Engine restores its route to a physical output when the owner disappears;
    it does not tear down the channel or unlink other members.
    """
    channel, application = normalize_key(channel), normalize_key(application)
    with config_lock():
        config = load_config()
        if channel not in config['channels']:
            raise ValueError('Saída não encontrada: ' + channel)
        members = list(channel_apps(channel, config['channels'][channel]))
        if application not in members:
            raise ValueError('Aplicativo não encontrado nesta saída: ' + application)
        members.remove(application)
        config['channels'][channel]['apps'] = members
        atomic_json(CONFIG_PATH, config)
    try:
        remember_apps({application: application})
    except (OSError,ValueError,RuntimeError,json.JSONDecodeError) as exc:
        print('WARNING: app history unavailable: ' + str(exc), file=sys.stderr,flush=True)
    return {'app': channel, 'member': application, 'apps': members, 'applied': False}


def group_join(primary, application):
    """Backward-compatible API alias; new UI uses assign_app."""
    return assign_app(primary, application)


def group_leave(primary, application, seen=None):
    """Backward-compatible API alias; no privileged first application."""
    return unassign_app(primary, application)


def load_known():
    if KNOWN_PATH.is_symlink():
        raise RuntimeError('Histórico de aplicativos inseguro (symlink)')
    if not KNOWN_PATH.exists():
        return {}
    if not KNOWN_PATH.is_file() or KNOWN_PATH.stat().st_size > 65536:
        raise RuntimeError('Histórico de aplicativos inválido ou muito grande')
    data = json.loads(KNOWN_PATH.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or data.get('schema') != 1 or not isinstance(data.get('apps'), dict):
        raise RuntimeError('Versão de histórico desconhecida')
    result = {}
    for key, display in data['apps'].items():
        if isinstance(key, str) and isinstance(display, str) and len(display) <= 128:
            try:
                if normalize_key(key) == key:
                    result[key] = display
            except ValueError:
                pass
    return result


def remember_apps(items):
    """Persistent app choices survive closing all their streams and processes."""
    if not items:
        return
    with config_lock():
        current = load_known()
        updated = dict(current)
        for key, display in items.items():
            try:
                k = normalize_key(key)
            except (ValueError, AttributeError):
                continue
            if k not in updated and len(updated) >= 256:
                continue
            if k not in updated or updated[k] == k:
                updated[k] = str(display)[:128]
        if updated != current:
            atomic_json(KNOWN_PATH, {'schema': 1, 'apps': updated})


@functools.lru_cache(maxsize=1)
def desktop_commands():
    """Desktop-entry executable identities for open-app discovery on GNOME.

    Reads installed .desktop metadata; doesn't launch, monitor or inspect the
    content of users' apps. Cache avoids reparsing on every status refresh.
    """
    home = Path.home()
    locations = [home/'.local/share/applications',
                 home/'.local/share/flatpak/exports/share/applications',
                 Path('/var/lib/flatpak/exports/share/applications'),
                 Path('/usr/local/share/applications'),
                 Path('/usr/share/applications')]
    mapping = {}
    for folder in locations:
        try:
            files = list(folder.glob('*.desktop'))[:2000]
        except OSError:
            continue
        for file in files:
            try:
                if file.is_symlink() or file.stat().st_size > 65536:
                    continue
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                parser.read(file,encoding='utf-8')
                if not parser.has_section('Desktop Entry'):
                    continue
                section=parser['Desktop Entry']
                if section.get('Type') != 'Application' or section.get('NoDisplay','').lower() == 'true':
                    continue
                executable=section.get('Exec','').strip()
                args=shlex.split(executable)
                if not args:
                    continue
                # 'env VAR=... command' and 'flatpak run app.id' are typical.
                while args and args[0] in ('env','/usr/bin/env'):
                    args=args[1:]
                    while args and '=' in args[0] and not args[0].startswith('/'):
                        args=args[1:]
                if not args:
                    continue
                cmd=Path(args[0]).name.lower()
                if cmd=='flatpak' and 'run' in args:
                    idx=args.index('run')
                    app_ids=[x for x in args[idx+1:] if not x.startswith('-') and '%' not in x]
                    if not app_ids:
                        continue
                    cmd=app_ids[0].split('.')[-1].lower()
                try:
                    key=normalize_key(cmd)
                except ValueError:
                    continue
                title=section.get('Name','').strip()[:100] or key
                mapping[cmd]=(key,title)
                # Many app binaries use a lowercase reverse-domain key ending.
                desktop_suffix=file.stem.split('.')[-1].lower()
                if desktop_suffix not in mapping:
                    mapping[desktop_suffix]=(key,title)
            except (OSError,ValueError,UnicodeError,configparser.Error):
                continue
    return mapping


def running_apps():
    """Best-effort current-user GUI applications (even with no audio).

    An executable is listed only if it matches a desktop-entry executable
    or a previously known BAM app; system daemons are never indiscriminately
    shown as selectable application outputs.
    """
    known = load_known()
    installed = desktop_commands()
    # Discover installed desktop entries and previously observed apps only.
    # Any app with live audio is also discovered through scan()/observe().
    names = set(known) | set(installed)
    found = {}
    try:
        entries = list(Path('/proc').iterdir())
    except OSError:
        return found
    for entry in entries:
        if not entry.name.isdecimal():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            comm = (entry/'comm').read_text(encoding='utf-8').strip().lower()
            processes = {comm}
            try:
                processes.add(Path(os.readlink(entry/'exe')).name.lower())
            except OSError:
                pass
            for raw in processes:
                if raw not in names:
                    continue
                desktop_key,desktop_label = installed.get(raw,(raw,raw))
                candidate = desktop_key
                try:
                    key=normalize_key(candidate)
                except ValueError:
                    continue
                found[key] = known.get(key,desktop_label)
        except (OSError,UnicodeError,ValueError):
            continue
    return found


def discover_catalog():
    """Actual active audio + open recognized apps + persisted offline choices."""
    active = scan()
    config = load_config()
    try:
        known = load_known()
    except (OSError,ValueError,RuntimeError,json.JSONDecodeError) as exc:
        print('WARNING: app history unavailable: ' + str(exc), file=sys.stderr,flush=True)
        known = {}
    for channel_key, profile in config['channels'].items():
        for app in channel_apps(channel_key, profile):
            known.setdefault(app, app)
    try:
        running = running_apps()
    except (OSError,ValueError,RuntimeError,json.JSONDecodeError) as exc:
        print('WARNING: process catalog unavailable: ' + str(exc),file=sys.stderr,flush=True)
        running = {}
    for key, display in running.items():
        known.setdefault(key, display)
    for key, data in active.items():
        known[key] = data['label']
    # No background tracking: persist only names that BAM has observed or used.
    try:
        remember_apps(known)
    except (OSError,ValueError,RuntimeError,json.JSONDecodeError) as exc:
        print('WARNING: app catalog not persisted: ' + str(exc),file=sys.stderr,flush=True)
    output = {}
    for key in sorted(set(known) | set(active) | set(running)):
        data = active.get(key)
        output[key] = dict(data or {'label':known.get(key,key),
                                    'streams':[], 'destinations':[]},
                           running=key in running or bool(data),
                           active_audio=bool(data), known=True)
    return output


def put_channel(key, name=None, stream_enabled=None, monitor_volume=None, stream_volume=None, enabled=None):
    key = normalize_key(key)
    # Check all changes and write once, under one inter-process write lock.
    with config_lock():
        config = load_config()
        channels = config['channels']
        if key not in channels and key in member_owners(config):
            raise ValueError('Aplicativo já pertence a outro canal')
        if key not in channels:
            if len(channels) >= MAX_CHANNELS:
                raise ValueError('Limite de 9 canais atingido')
            channels[key] = {'name': key.title(), 'stream_enabled': True,
                             'monitor_volume': 100, 'stream_volume': 100}
            assign_pool_slots(channels)
        channel = channels[key]
        if name is not None:
            if (not isinstance(name, str) or not name.strip() or len(name.strip()) > 64
                    or any(ord(char) < 32 or ord(char) == 127 for char in name)):
                raise ValueError('Channel name must contain 1–64 characters without controls')
            channel['name'] = name.strip()
        if enabled is not None:
            if type(enabled) is not bool:
                raise ValueError('enabled must be Boolean')
            channel['enabled'] = enabled
        if stream_enabled is not None:
            if not isinstance(stream_enabled, bool):
                raise ValueError('stream_enabled must be Boolean')
            channel['stream_enabled'] = stream_enabled
        for field, value in [('monitor_volume', monitor_volume), ('stream_volume', stream_volume)]:
            if value is not None:
                if type(value) is not int or not 0 <= value <= 100:
                    raise ValueError('Volume percentage must be an integer between 0 and 100')
                channel[field] = value
        atomic_json(CONFIG_PATH, config)
        return channel


def remove_channel(key):
    key = normalize_key(key)
    with config_lock():
        config = load_config()
        if key not in config['channels']:
            raise ValueError('Channel not registered: ' + key)
        del config['channels'][key]
        atomic_json(CONFIG_PATH, config)


def print_channels():
    cfg = load_config()['channels']
    try:
        seen = scan()
    except (OSError, RuntimeError, ValueError):
        seen = {}
    if not cfg:
        print('No channels registered. Run: manager.py scan; then: manager.py add <application-id>')
        return
    for key, value in sorted(cfg.items()):
        status = f"observed ({len(seen[key]['streams'])} streams)" if key in seen else 'offline'
        print(f"{key} | {value['name']} | {status} | Monitor={value['monitor_volume']}% "
              f"| Stream={'on' if value['stream_enabled'] else 'off'} "
              f"({value['stream_volume']}%)")
    print('NOTE: preferences apply live when the Channel Manager service or engine.py is running.')


def stop_handler(signum, frame):
    global STOP
    STOP = True


def watch(interval):
    signal.signal(signal.SIGINT, stop_handler)
    signal.signal(signal.SIGTERM, stop_handler)
    print('BAM Channel Manager 0.4.0: read-only audio discovery active.', flush=True)
    previous = None
    while not STOP:
        try:
            seen = scan()
            registered = load_config()['channels']
            data = {'schema': 1, 'observed': seen, 'registered': sorted(registered),
                    'audio_modified': False}
            if data != previous:
                atomic_json(PRESENCE_PATH, data)
                print(f'Observed {len(seen)} applications; registered {len(registered)} channels.', flush=True)
                previous = data
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            print('Scan temporarily unavailable:', exc, flush=True)
        deadline = time.monotonic() + max(1, interval)
        while not STOP and time.monotonic() < deadline:
            time.sleep(min(.2, max(0, deadline - time.monotonic())))


def main():
    ap = argparse.ArgumentParser(description='BAM Channel Manager 0.4.0 – profiles, safe discovery')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('scan')
    sub.add_parser('list')
    p = sub.add_parser('add'); p.add_argument('app'); p.add_argument('--name')
    p = sub.add_parser('set'); p.add_argument('app'); p.add_argument('--name')
    p.add_argument('--stream', choices=['on', 'off'])
    p.add_argument('--monitor-volume', type=int)
    p.add_argument('--stream-volume', type=int)
    p = sub.add_parser('remove'); p.add_argument('app')
    p = sub.add_parser('watch'); p.add_argument('--interval', type=float, default=3)
    args = ap.parse_args()
    if args.cmd == 'scan':
        seen = scan()
        if not seen: print('No user audio streams detected; play audio in an application and retry.')
        for key, info in seen.items():
            print(f"{key} | {info['label']} | input IDs={info['streams']}")
        print('Read-only discovery; OBS/internal streams are excluded.')
    elif args.cmd == 'list': print_channels()
    elif args.cmd == 'add':
        print('Saved:', normalize_key(args.app), put_channel(args.app, name=args.name))
        print('Saved profile; engine.py applies it when running. No direct route changes here.')
    elif args.cmd == 'set':
        key = normalize_key(args.app)
        if key not in load_config()['channels']:
            raise ValueError('Channel not registered. Use add first.')
        value = put_channel(key, name=args.name,
                            stream_enabled={'on': True, 'off': False}.get(args.stream),
                            monitor_volume=args.monitor_volume,
                            stream_volume=args.stream_volume)
        print('Saved settings for', key, ':', value)
        print('Live settings apply while the Channel Manager service or engine.py is active; otherwise saved for later.')
    elif args.cmd == 'remove':
        remove_channel(args.app); print('Removed saved profile; engine.py releases an active channel on its next cycle.')
    elif args.cmd == 'watch': watch(args.interval)


if __name__ == '__main__':
    try: main()
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        print('ERROR:', exc, file=sys.stderr)
        sys.exit(1)
