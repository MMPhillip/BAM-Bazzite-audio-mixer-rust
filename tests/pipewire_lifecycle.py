#!/usr/bin/env python3
"""Exercises a real, isolated PipeWire daemon and BAM native reconnect path.

Read-only: no sound devices, application streams, or host audio are modified.
The test runs entirely in private XDG_RUNTIME_DIR/PIPEWIRE_RUNTIME_DIR.
"""
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time


def stop(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def ask(socket_path, cmd="nodes"):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(2)
        client.connect(str(socket_path))
        client.sendall((cmd + "\n").encode("ascii"))
        answer = bytearray()
        while not answer.endswith(b"\n"):
            chunk = client.recv(1024)
            if not chunk:
                break
            answer.extend(chunk)
        return answer.decode("ascii", errors="replace").strip()


def expect(socket_path, expected_prefix, daemon, server, timeout=35):
    deadline = time.monotonic() + timeout
    last = "no response"
    while time.monotonic() < deadline:
        if daemon.poll() is not None:
            raise AssertionError(f"BAM daemon exited unexpectedly: {daemon.returncode}")
        if server is not None and server.poll() is not None:
            raise AssertionError(f"PipeWire exited unexpectedly: {server.returncode}")
        try:
            last = ask(socket_path)
            if last.startswith(expected_prefix):
                return last
        except (OSError, TimeoutError) as exc:
            last = str(exc)
        time.sleep(0.25)
    raise AssertionError(
        f"Expected {expected_prefix!r} after {timeout}s; final reply: {last!r}"
    )


def main(binary):
    with tempfile.TemporaryDirectory(prefix="bam-pw-lifecycle-") as root:
        runtime = pathlib.Path(root) / "runtime"
        runtime.mkdir(mode=0o700)
        env = os.environ.copy()
        env.update({
            "XDG_RUNTIME_DIR": str(runtime),
            "PIPEWIRE_RUNTIME_DIR": str(runtime),
            "PIPEWIRE_REMOTE": "pipewire-0",
            "DISABLE_RTKIT": "1",
        })
        socket_path = runtime / "bam-rust-native-alpha" / "control.sock"
        log_path = pathlib.Path(root) / "pipewire.log"
        daemon_log = pathlib.Path(root) / "bam.log"
        pw_log = open(log_path, "ab", buffering=0)
        bam_log = open(daemon_log, "ab", buffering=0)
        pipewire = None
        daemon = None
        try:
            pipewire = subprocess.Popen(
                ["pipewire"], env=env, stdout=pw_log, stderr=subprocess.STDOUT
            )
            daemon = subprocess.Popen(
                [binary, "--native"], env=env,
                stdout=bam_log, stderr=subprocess.STDOUT
            )
            first = expect(socket_path, "OK streams", daemon, pipewire)
            print("PASS: BAM establishes a connection to an isolated PipeWire server")
            stop(pipewire)
            pipewire = None
            second = expect(socket_path, "ERR native-", daemon, None, timeout=20)
            print(f"PASS: disconnect produces an explicit error ({second})")
            pipewire = subprocess.Popen(
                ["pipewire"], env=env, stdout=pw_log, stderr=subprocess.STDOUT
            )
            third = expect(socket_path, "OK streams", daemon, pipewire, timeout=35)
            print("PASS: BAM reconnects automatically after PipeWire restart")
            for _ in range(30):
                assert ask(socket_path).startswith("OK streams"), "stream listing lost"
            print("PASS: 30 consecutive IPC requests use the recovered session")
            print(f"Observed responses: {first!r}, {third!r}")
        except Exception:
            pw_log.flush()
            bam_log.flush()
            print("=== isolated pipewire.log ===", file=sys.stderr)
            print(log_path.read_text(errors="replace")[-8000:], file=sys.stderr)
            print("=== isolated bam.log ===", file=sys.stderr)
            print(daemon_log.read_text(errors="replace")[-8000:], file=sys.stderr)
            raise
        finally:
            stop(daemon)
            stop(pipewire)
            pw_log.close()
            bam_log.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: pipewire_lifecycle.py /path/to/bam-daemon")
    main(str(pathlib.Path(sys.argv[1]).resolve()))
