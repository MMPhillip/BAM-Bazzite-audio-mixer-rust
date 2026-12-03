"""Event-driven discovery hints for the existing BAM app picker.

No process scans, subprocess polling, PipeWire writes or timer-based app queries.
GNOME/systemd app scopes signal UnitNew/UnitRemoved, while pipewire-pulse
announces new/removed playback streams. These events
schedule ONE UI-thread app catalog refresh, coalesced by the GTK caller.

An app that is started outside GNOME systemd and has no Pulse client might
not emit either signal; the existing manual refresh remains available.
"""
import os
import re
import shutil
import subprocess
import threading

# Never watch *client* events: BAM's own read-only pactl discovery calls
# create short-lived clients, which would recursively trigger discovery.
_AUDIO_EVENT = re.compile(r"^Event '?(new|remove)'? on sink-input #\d+\s*$", re.I)
_APP_UNIT = re.compile(r'^(?:app-|app\\x2d).+\.scope$', re.I)


def is_audio_application_event(line):
    """Only playback stream creation/destruction, never client/change noise."""
    return bool(isinstance(line, str) and _AUDIO_EVENT.fullmatch(line.strip()))


def is_gui_app_unit(unit):
    """GNOME application/transient scopes, not unrelated system units."""
    return isinstance(unit, str) and bool(_APP_UNIT.fullmatch(unit))


class AppEventWatcher:
    """Only watches life-cycle events WHILE selector is open."""
    def __init__(self, on_change, glib, gio, connection=None, which=shutil.which):
        self.on_change = on_change
        self.glib = glib
        self.gio = gio
        self.stop_event = threading.Event()
        self.connection = connection
        self.subscriptions = []
        self.process = None
        self.process_lock = threading.Lock()
        self.thread = None
        self.which = which

    def _deliver(self):
        if not self.stop_event.is_set():
            self.on_change()
        return False

    def _notify(self):
        if not self.stop_event.is_set():
            self.glib.idle_add(self._deliver)

    def _unit_event(self, _conn, _sender, _path, _interface, _signal, parameters):
        if self.stop_event.is_set():
            return
        try:
            unit = parameters.unpack()[0]
        except (IndexError, AttributeError, TypeError, ValueError):
            return
        if is_gui_app_unit(unit):
            self._notify()

    def start(self):
        if self.connection is not None:
            for event in ('UnitNew','UnitRemoved'):
                try:
                    token = self.connection.signal_subscribe(
                        'org.freedesktop.systemd1',
                        'org.freedesktop.systemd1.Manager',
                        event, '/org/freedesktop/systemd1', None,
                        self.gio.DBusSignalFlags.NONE, self._unit_event)
                    self.subscriptions.append(token)
                except Exception:
                    # This session may have no user-systemd app scopes.
                    pass
        if self.which('pactl'):
            self.thread = threading.Thread(target=self._read_pulse,
                name='bam-app-events', daemon=True)
            self.thread.start()

    def _read_pulse(self):
        # A persistent, read-only event subscription. Localize only this
        # subprocess to C so pactl's event lines match the exact parser on
        # pt_BR.UTF-8 GNOME systems too. No audio/process discovery polling.
        while not self.stop_event.is_set():
            proc = None
            try:
                proc = subprocess.Popen(['pactl', 'subscribe'],
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        stdin=subprocess.DEVNULL, text=True, bufsize=1,
                        env={**os.environ, 'LC_ALL': 'C'})
                with self.process_lock:
                    self.process = proc
                    if self.stop_event.is_set():
                        proc.terminate()
                for line in proc.stdout:
                    if self.stop_event.is_set():
                        break
                    if is_audio_application_event(line):
                        self._notify()
            except (OSError, ValueError):
                pass
            finally:
                with self.process_lock:
                    self.process = None
                if proc is not None:
                    try:
                        if proc.poll() is None:
                            proc.terminate()
                        proc.wait(timeout=1.0)  # Background thread, never GTK.
                    except (OSError, subprocess.TimeoutExpired):
                        try:
                            proc.kill()
                            proc.wait(timeout=1.0)
                        except (OSError, subprocess.TimeoutExpired):
                            pass
                    if proc.stdout:
                        proc.stdout.close()
            # On a PipeWire-Pulse restart, retry only the subscription.
            # Never re-scan the running application list on a timer.
            self.stop_event.wait(1.5)

    def close(self):
        self.stop_event.set()
        if self.connection is not None:
            for token in self.subscriptions:
                try:
                    self.connection.signal_unsubscribe(token)
                except (AttributeError,TypeError,ValueError):
                    pass
        self.subscriptions.clear()
        with self.process_lock:
            proc=self.process
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.terminate()
            except OSError:
                pass
        # Do not join the reader on the GTK thread. It is a daemon, and the
        # pipe/process are closed as the termination arrives.
