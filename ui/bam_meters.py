"""BAM read-only output peak meters (PulseAudio compatibility on PipeWire).

No module creation, sink moves, configuration writes or volume changes.
Discover monitor sources through live read-only PipeWire queries
and capture PCM passively in RAM. If unavailable, show no level.
"""
from array import array
from collections import deque
import json
import hashlib
import re
import math
import os
import select
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

RATE = 48000
CHUNK_BYTES = 3840  # 20 ms, stereo s16le at 48 kHz; responsive real PCM
# Explicitly request small recording buffers. Without these flags Pulse/
# PipeWire-Pulse can choose a large energy-saving latency (seconds). The
# recorder only READS a verified .monitor source: it does not alter playback.
RECORD_LATENCY_MS = 30
RECORD_PROCESS_MS = 10
MAX_STATE_BYTES = 128 * 1024
PEAK_WINDOW_SECONDS = 0.075  # keep true PCM transients visible across GTK frames
CAPTURE_STALE_SECONDS = 0.70
RETRY_SECONDS = 0.85
# BAM v0.9.29 fixed pool names. These are not card labels.
POOL_SINKS = frozenset(('bam_browser','bam_music','bam_system','bam_game',
                        'bam_aux_1','bam_aux_2','bam_aux_3','bam_aux_4','bam_chat'))


def recorder_command(binary, source):
    """Fixed argv, never shell; the source name is a single argument."""
    if not isinstance(source, str) or not source or len(source) > 256 or '\x00' in source:
        raise ValueError('Invalid monitor source name')
    if Path(binary).name not in ('parec', 'pacat'):
        raise ValueError('Unsupported recording backend')
    return [binary, '--record', '--raw', '--device=' + source,
            '--format=s16le', '--rate=' + str(RATE), '--channels=2',
            '--latency-msec=' + str(RECORD_LATENCY_MS),
            '--process-time-msec=' + str(RECORD_PROCESS_MS)]


def peak_s16le(buffer):
    """Linear peak of signed little-endian 16-bit PCM, normalized 0..1."""
    if len(buffer) % 2:
        buffer = buffer[:-1]
    if not buffer:
        return 0.0
    values = array('h')
    values.frombytes(buffer)
    if sys.byteorder != 'little':
        values.byteswap()
    return min(1.0, max(abs(s) for s in values) / 32768.0)


def dbfs(peak):
    """Numerical peak in dBFS; None for silence or no current signal."""
    if peak is None or peak <= 0:
        return None
    return max(-90.0, min(0.0, 20 * math.log10(min(1.0, peak))))


def meter_fraction(peak):
    """Visual 60 dB range, NOT a linear percent volume control."""
    level = dbfs(peak)
    return 0.0 if level is None else max(0.0, min(1.0, (level + 60.0) / 60.0))


from bam_source_discovery import sources_for_outputs, run_readonly, ProbeError


# The direct-bridge BAM engine exposes exactly this one mixed Stream source.
# No legacy bus (bam_stream_mix_v0938) exists after v0.9.38.4.
OBS_STREAM_SINK = 'bam_stream_master_v1'
OBS_STREAM_SOURCE = OBS_STREAM_SINK + '.monitor'


def discover_sources():
    """Read-only discovery of the actual OBS Stream monitor.

    Demand the *exact* persistent master sink and its corresponding source,
    rather than accepting another source with a similar name. The Monitor
    mix goes directly to the chosen physical device and intentionally does
    not have a separate Monitor-bus meter in this architecture.
    """
    try:
        sinks = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sinks']))
        sources = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sources']))
        if not isinstance(sinks, list) or not isinstance(sources, list):
            return {}
        # Never infer source availability from engine status alone: the master
        # source must truly exist in PipeWire, and belong to the right sink.
        candidates = [s for s in sources if isinstance(s, dict)
                      and s.get('name') == OBS_STREAM_SOURCE]
        found = sources_for_outputs({'stream': OBS_STREAM_SINK}, sinks, candidates)
        return {'stream': OBS_STREAM_SOURCE} if found.get('stream') == OBS_STREAM_SOURCE else {}
    except (OSError, ValueError, UnicodeError, ProbeError, TypeError, KeyError):
        return {}



def discover_monitor_source(sink_name):
    """Read the selected physical Monitor output, never the system default.

    The GUI obtains this sink name from the authenticated BAM master_status
    response. No volume, default-sink or PipeWire graph operation is performed.
    """
    if (not isinstance(sink_name, str) or not sink_name
            or len(sink_name) > 256 or sink_name.startswith(('bam_', 'bam-'))):
        return {}
    expected = sink_name + '.monitor'
    try:
        sinks = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sinks']))
        sources = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sources']))
        if not isinstance(sinks, list) or not isinstance(sources, list):
            return {}
        candidates = [source for source in sources if isinstance(source, dict)
                      and source.get('name') == expected]
        found = sources_for_outputs({'monitor': sink_name}, sinks, candidates)
        return {'monitor': expected} if found.get('monitor') == expected else {}
    except (OSError, ValueError, UnicodeError, ProbeError, TypeError, KeyError):
        return {}


def channel_sink_name(app, sink_name):
    """Validate a fixed BAM pool sink exposed in the API snapshot.

    Reject unrelated and retired per-application virtual sinks.
    """
    if not isinstance(app, str) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,100}', app):
        return False
    if not isinstance(sink_name, str):
        return False
    if sink_name in POOL_SINKS:
        return True  # from authenticated BAM Control API snapshot
    return False  # No legacy per-application sinks: the current pool is fixed.



def discover_channel_sources(targets):
    """Resolve verified live per-app input sources from the Control API's
    *observed sink destinations*, not from guessed names or routing writes.

    targets: app key -> tuple of numeric sink destination IDs reported by the
    Control API discovery for that app. Invalid, ambiguous or stale routes are
    simply unavailable; all commands here are read-only pactl list calls.
    """
    if not targets:
        return {}
    try:
        sinks = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sinks']))
        sources = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sources']))
    except (OSError, ProbeError, ValueError, UnicodeError, json.JSONDecodeError):
        return {}
    if not isinstance(sinks, list) or not isinstance(sources, list):
        return {}
    by_id = {str(x['index']): x for x in sinks
             if isinstance(x, dict) and type(x.get('index')) is int and isinstance(x.get('name'), str)}
    result = {}
    used = set()
    for app, ids in targets.items():
        if not isinstance(ids, (tuple, list)) or not ids or not all(type(i) is int and i >= 0 for i in ids):
            continue
        unique = {str(i) for i in ids}
        if len(unique) != 1:
            continue
        sink = by_id.get(next(iter(unique)))
        name = sink.get('name') if sink else None
        if not channel_sink_name(app, name) or name in used:
            continue
        expected = name + '.monitor'
        # Never accept a different source just because it claims the same
        # parent sink. That could mislabel another application's audio.
        exact_sources = [src for src in sources if isinstance(src, dict)
                         and src.get('name') == expected]
        try:
            found = sources_for_outputs({'channel': name}, sinks, exact_sources)
        except (ProbeError, ValueError, KeyError, TypeError):
            continue
        if found.get('channel') == expected:
            result['app:' + app] = expected
            used.add(name)
    return result


def discover_persistent_channel_sources(sinks_by_channel):
    """Resolve the real .monitor source for each persistent BAM channel.

    Unlike a stream-destination snapshot, this works while every associated app
    is closed: the channel IS the sink and its monitor exists independently.
    Never accept a sink name that does not match the trusted channel ID.
    """
    if not isinstance(sinks_by_channel, dict) or not sinks_by_channel:
        return {}
    try:
        sinks = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sinks']))
        sources = json.loads(run_readonly(['pactl', '-f', 'json', 'list', 'sources']))
    except (OSError, ProbeError, ValueError, UnicodeError, json.JSONDecodeError):
        return {}
    if not isinstance(sinks, list) or not isinstance(sources, list):
        return {}
    present = {s.get('name') for s in sinks if isinstance(s, dict)
               and isinstance(s.get('name'), str)}
    result = {}
    used = set()
    for key, sink_name in sinks_by_channel.items():
        if (not channel_sink_name(key, sink_name) or sink_name not in present
                or sink_name in used):
            continue
        expected = sink_name + '.monitor'
        exact_sources = [source for source in sources if isinstance(source, dict)
                         and source.get('name') == expected]
        try:
            observed = sources_for_outputs({'channel': sink_name}, sinks, exact_sources)
        except (ProbeError, ValueError, KeyError, TypeError):
            continue
        if observed.get('channel') == expected:
            result['app:' + key] = expected
            used.add(sink_name)
    return result


class _Capture:
    """Passive, packet-size independent PCM capture for one verified monitor.

    Pulse/PipeWire is free to send data in chunks smaller than 20 ms. Reading a
    fixed-size buffer with BufferedReader.read(n) could wait for another packet
    and make a live meter freeze even while samples have already arrived. Read
    the non-blocking pipe directly and retain just the last 75 ms of *measured*
    peaks. The UI remains free to draw at the GTK frame rate.
    """
    def __init__(self, source, binary):
        self.source = source
        self.binary = binary
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.peak = None
        self.recent = deque(maxlen=32)
        self.updated = 0.0
        self.reads = 0
        self.bytes_received = 0
        self.max_read_gap = 0.0
        self.last_read_at = 0.0
        self.started_at = 0.0
        self.proc = None
        self.failed = False
        self.on_failure = None
        self.thread = threading.Thread(target=self.run, name='bam-meter-' + source[-20:], daemon=True)

    def start(self):
        self.thread.start()

    def publish(self, data, at=None):
        """Publish a *real* PCM peak; never invent a level from routing/status."""
        if not data:
            return
        value = peak_s16le(data)
        now = time.monotonic() if at is None else at
        with self.lock:
            self.peak = value
            self.updated = now
            self.reads += 1
            self.bytes_received += len(data)
            if self.last_read_at:
                self.max_read_gap = max(self.max_read_gap, now - self.last_read_at)
            self.last_read_at = now
            self.recent.append((now, value))

    def run(self):
        proc = None
        failed = False
        try:
            proc = subprocess.Popen(recorder_command(self.binary, self.source),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, bufsize=0)
            with self.lock:
                self.proc = proc
                self.started_at = time.monotonic()
            fd = proc.stdout.fileno()
            os.set_blocking(fd, False)
            carry = b''
            while not self.stop_event.is_set():
                ready, _, _ = select.select([fd], [], [], 0.15)
                if not ready:
                    if proc.poll() is not None:
                        failed = True
                        break
                    continue
                chunk = os.read(fd, CHUNK_BYTES)
                if not chunk:
                    failed = True
                    break
                data = carry + chunk
                complete = len(data) & ~1  # preserve split 16-bit samples
                carry = data[complete:]
                if complete:
                    self.publish(data[:complete])
        except (OSError, ValueError, select.error):
            failed = True
        finally:
            should_notify = failed and not self.stop_event.is_set()
            with self.lock:
                self.failed = should_notify
                self.peak = None
                self.recent.clear()
                self.proc = None
            if proc is not None:
                self._stop_process(proc)
            # Signal only the owning discovery worker; never do pactl/GTK from
            # the capture thread and never hold the snapshot lock for callbacks.
            if should_notify and callable(self.on_failure):
                self.on_failure()

    def diagnostics(self):
        """Atomic timing/counter snapshot, no audio samples leave this reader."""
        now = time.monotonic()
        with self.lock:
            return {
                'source': self.source,
                'failed': self.failed,
                'reads': self.reads,
                'bytes': self.bytes_received,
                'first_read': self.last_read_at > 0,
                'age_ms': round((now - self.last_read_at) * 1000) if self.last_read_at else None,
                'max_gap_ms': round(self.max_read_gap * 1000),
                'alive_ms': round((now - self.started_at) * 1000) if self.started_at else 0,
            }

    @staticmethod
    def _stop_process(proc):
        try:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=.5)
        except (OSError, subprocess.TimeoutExpired):
            try:
                proc.kill()
            except OSError:
                pass
        if proc.stdout:
            try:
                proc.stdout.close()
            except OSError:
                pass

    def stop(self):
        self.stop_event.set()
        with self.lock:
            proc = self.proc
        if proc is not None:
            self._stop_process(proc)

    def snapshot(self):
        now = time.monotonic()
        with self.lock:
            if self.failed or self.updated <= 0 or now - self.updated > CAPTURE_STALE_SECONDS:
                return None
            # A 75 ms window prevents a 60 Hz paint from missing brief peaks.
            # The value is exclusively measured PCM, not an animated estimate.
            while self.recent and now - self.recent[0][0] > PEAK_WINDOW_SECONDS:
                self.recent.popleft()
            # Never hold the last nonzero bar for up to CAPTURE_STALE_SECONDS
            # after PCM stops arriving: that looked like a frozen meter.
            # A missing current sample is unknown, not a measured peak.
            return max((p for _, p in self.recent), default=None)


class MeterService:
    """Background source discovery and audio sampling, no GTK dependencies."""
    def __init__(self, discover=discover_sources, which=shutil.which,
                 channel_discover=discover_channel_sources,
                 persistent_discover=discover_persistent_channel_sources):
        self.discover = discover
        self.channel_discover = channel_discover
        self.persistent_discover = persistent_discover
        self.binary = which('parec') or which('pacat')
        self.stop_event = threading.Event()
        self.rescan_event = threading.Event()  # channel-only wakeup (public compatibility)
        self.master_rescan_event = threading.Event()
        self.lock = threading.Lock()
        self.captures = {}
        self.channel_targets = {}
        self.resolved_targets = {}
        self.channel_sinks = {}
        self.monitor_sink = None  # active BAM-selected physical output; never inferred
        self.resolved_sinks = {}
        self.failed_sources = {}  # source -> next allowed retry time
        self.status = 'procurando fontes' if self.binary else 'parec/pacat indisponível'
        self.thread = threading.Thread(target=self._loop, name='bam-master-meter-discovery', daemon=True)
        self.channel_thread = threading.Thread(target=self._persistent_channel_loop,
            name='bam-channel-meter-discovery', daemon=True)

    def start(self):
        if self.binary:
            self.thread.start()
            self.channel_thread.start()

    def set_monitor_sink(self, sink_name):
        """Update the Monitor meter target after BAM confirms the physical output."""
        safe = sink_name if isinstance(sink_name, str) and sink_name else None
        with self.lock:
            changed = safe != self.monitor_sink
            if changed:
                self.monitor_sink = safe
        if changed:
            self.master_rescan_event.set()

    def set_channel_targets(self, targets):
        """Update only the currently visible, healthy application channels.

        The caller supplies destination IDs already observed by BAM Control API;
        this method does not create channels or request any audio changes.
        """
        safe = {}
        if isinstance(targets, dict):
            for key, values in list(targets.items())[:8]:
                if (isinstance(key, str) and re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,100}', key)
                        and isinstance(values, (tuple, list))
                        and 0 < len(values) <= 32
                        and all(type(i) is int and i >= 0 for i in values)):
                    safe[key] = tuple(values)
        with self.lock:
            changed = safe != self.channel_targets
            if changed:
                self.channel_targets = safe
        # Source discovery is independent of the GTK frame clock; a new
        # assignment wakes it instead of waiting for the next slow sweep.
        if changed:
            self.master_rescan_event.set()
            self.rescan_event.set()  # compatibility; channel reader may need fallback

    def set_channel_sinks(self, mapping):
        """Bind meters to channels' actual persistent sink names, not app state.

        No audio operations; a change wakes only the independent channel
        discovery worker, not the master discovery or GTK drawing loop.
        """
        safe = {}
        if isinstance(mapping, dict):
            for key, sink in list(mapping.items())[:8]:
                if channel_sink_name(key, sink):
                    safe[key] = sink
        with self.lock:
            changed = safe != self.channel_sinks
            if changed:
                self.channel_sinks = safe
        if changed:
            self.rescan_event.set()
            self.master_rescan_event.set()  # fallback ownership may change

    def _persistent_channel_loop(self):
        """Channel capture starts independently of master source discovery.

        One persistent reader per channel: opening a new app doesn't need a
        new discovery or a UI status tick to show the audio immediately.
        """
        while not self.stop_event.is_set():
            with self.lock:
                sinks = dict(self.channel_sinks)
            # The master worker owns fallback app captures when there are no
            # persistent channel sinks. An empty channel scan must NOT tear
            # down those captures every 3 seconds (old UI meter regression).
            if not sinks:
                with self.lock:
                    self.resolved_sinks = {}
                self.rescan_event.wait(3.0)
                self.rescan_event.clear()
                continue
            try:
                mapping = self.persistent_discover(sinks)
                if not isinstance(mapping, dict):
                    mapping = {}
            except (OSError, ValueError, ProbeError, KeyError, TypeError):
                mapping = {}
            if self.stop_event.is_set():
                break
            delay = self._reconcile_captures(mapping, sinks, scope='channels')
            self.rescan_event.wait(delay)
            self.rescan_event.clear()

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                mapping = self.discover()
                if not isinstance(mapping, dict):
                    mapping = {}
                with self.lock:
                    selected_monitor = self.monitor_sink
                if selected_monitor:
                    mapping.update(discover_monitor_source(selected_monitor))
            except (OSError, ValueError, subprocess.SubprocessError, UnicodeError, KeyError):
                mapping = {}
            if self.stop_event.is_set():
                break
            with self.lock:
                targets = dict(self.channel_targets)
                persistent = bool(self.channel_sinks)
            # Per-channel monitors are independent of the two master sources.
            # Do not suppress an actual channel meter merely because master
            # Monitor/Stream discovery is unavailable or being restarted.
            if targets and not persistent:
                try:
                    mapping.update(self.channel_discover(targets))
                except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
                    pass
            if self.stop_event.is_set():
                break
            delay = self._reconcile_captures(mapping, targets, scope='masters' if persistent else None)
            # Master and channel notifications cannot consume each other's
            # wakeup: one new app/source is enough to schedule a fresh scan.
            self.master_rescan_event.wait(delay)
            self.master_rescan_event.clear()

    def _reconcile_captures(self, mapping, targets, scope=None):
        """Publish capture changes before process teardown; bounded retry.

        Failed recorders are removed *immediately* and retried after a short
        cooldown, rather than remaining attached to a dead source for two
        subsequent 3-second sweeps. Returns the next passive discovery delay.
        """
        stopping = []
        starting = []
        now = time.monotonic()
        retry_delay = 3.0
        with self.lock:
            if scope == 'channels':
                self.resolved_sinks = dict(targets) if mapping else {}
            else:
                self.resolved_targets = dict(targets) if mapping else {}
            active_sources = set(mapping.values()) | {cap.source for cap in self.captures.values()}
            self.failed_sources = {src: until for src, until in self.failed_sources.items()
                                   if src in active_sources}

            def managed(bus):
                if scope == 'masters':
                    return bus in ('monitor', 'stream')
                if scope == 'channels':
                    return bus.startswith('app:')
                return True

            for bus, capture in list(self.captures.items()):
                if not managed(bus):
                    continue
                if capture.failed:
                    self.failed_sources.setdefault(capture.source, now + RETRY_SECONDS)
                if mapping.get(bus) != capture.source or capture.failed:
                    stopping.append(self.captures.pop(bus))

            desired = (('monitor', 'stream') if scope == 'masters'
                       else tuple('app:' + key for key in targets) if scope == 'channels'
                       else ('monitor', 'stream', *(('app:' + key) for key in targets)))
            for bus in desired:
                source = mapping.get(bus)
                if source and bus not in self.captures:
                    until = self.failed_sources.get(source, 0)
                    if now < until:
                        retry_delay = min(retry_delay, max(0.05, until - now))
                        continue
                    cap = _Capture(source, self.binary)
                    # Backward compatible with simple test capture doubles.
                    cap.on_failure = (self.rescan_event.set if bus.startswith('app:')
                                      else self.master_rescan_event.set)
                    self.captures[bus] = cap
                    self.failed_sources.pop(source, None)
                    starting.append(cap)

            if self.captures and any(not cap.failed for cap in self.captures.values()):
                self.status = 'capturando'
            elif self.captures:
                self.status = 'captura indisponível'
            else:
                self.status = 'fontes não encontradas'
        for capture in stopping:
            capture.stop()
        if not self.stop_event.is_set():
            for capture in starting:
                capture.start()
        return retry_delay

    def snapshot(self):
        with self.lock:
            current = {bus: self.captures.get(bus) for bus in ('monitor','stream')}
        return {bus: cap.snapshot() if cap is not None else None
                for bus, cap in current.items()}

    def channel_snapshot(self):
        """Read-only peaks; GTK never waits for a capture process to stop."""
        with self.lock:
            current = {}
            for key, sink in self.channel_sinks.items():
                current[key] = (self.captures.get('app:' + key)
                                if self.resolved_sinks.get(key) == sink else None)
            for key, ids in self.channel_targets.items():
                if key not in self.channel_sinks:
                    current[key] = (self.captures.get('app:' + key)
                                    if self.resolved_targets.get(key) == ids else None)
        return {key: cap.snapshot() if cap is not None else None
                for key, cap in current.items()}

    def capture_diagnostics(self):
        """Report recorder freshness only; never include raw captured audio."""
        with self.lock:
            current = dict(self.captures)
        return {bus: cap.diagnostics() for bus, cap in current.items()
                if callable(getattr(cap, 'diagnostics', None))}

    def close(self):
        self.stop_event.set()
        self.rescan_event.set()
        self.master_rescan_event.set()
        with self.lock:
            captures = list(self.captures.values())
            self.captures.clear()
        for capture in captures:
            capture.stop()
