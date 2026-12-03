"""Dedicated microphone input meter — passive PCM, separate from BAM buses.

Records only the chosen physical PipeWire source into an in-memory peak reader;
no audio is saved to disk, sent to Stream, routed to headphones or modified.
On device switch, a background worker stops the old recorder and starts the
new one. The GTK frame clock only calls snapshot().
"""
import re
import shutil
import threading
import time

from bam_meters import _Capture, RETRY_SECONDS

SOURCE_NAME = re.compile(r'^(?:alsa_input|bluez_input)\.[A-Za-z0-9_.:-]{3,240}$')


class MicrophoneMeter:
    def __init__(self, which=shutil.which, factory=_Capture):
        self.binary = which('parec') or which('pacat')
        self.factory = factory
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.changed = threading.Event()
        self.requested = None
        self.current = None
        self.capture = None
        self.thread = threading.Thread(target=self._loop, name='bam-microphone-meter', daemon=True)

    def start(self):
        self.thread.start()

    def select(self, source):
        if source is not None and (not isinstance(source, str) or not SOURCE_NAME.fullmatch(source)):
            source = None
        with self.lock:
            if self.requested == source:
                return
            self.requested = source
        self.changed.set()

    def snapshot(self):
        with self.lock:
            capture = self.capture if self.current == self.requested else None
        return capture.snapshot() if capture is not None else None

    def _loop(self):
        retry_after = 0.0
        while not self.stop_event.is_set():
            with self.lock:
                target, old, current = self.requested, self.capture, self.current
            now = time.monotonic()
            if target != current or (old and old.failed and now >= retry_after):
                with self.lock:
                    self.capture = None
                    self.current = target
                if old:
                    old.stop()
                if self.stop_event.is_set():
                    break
                if target and self.binary:
                    replacement = self.factory(target, self.binary)
                    replacement.on_failure = self.changed.set
                    with self.lock:
                        if self.requested == target and not self.stop_event.is_set():
                            self.capture = replacement
                        else:
                            replacement = None
                    if replacement:
                        replacement.start()
                        retry_after = now + RETRY_SECONDS
            self.changed.wait(.4)
            self.changed.clear()
        with self.lock:
            old = self.capture
            self.capture = None
            self.current = None
        if old:
            old.stop()

    def close(self):
        self.stop_event.set()
        self.changed.set()
        # Stop process in worker, not on the GTK drawing path.
