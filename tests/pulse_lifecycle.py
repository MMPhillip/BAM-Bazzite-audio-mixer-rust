#!/usr/bin/env python3
"""Headless verification of native libpulse control via a private pipewire-pulse.
This never connects to the host's real audio server or physical devices.
"""
import os
import json
import socket
import pathlib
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


def command(args, env):
    return subprocess.run(args, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, timeout=3)

def ipc(path, message):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(3)
        client.connect(str(path))
        client.sendall((message+"\n").encode("ascii"))
        data=bytearray()
        while not data.endswith(b"\n"):
            part=client.recv(1024)
            if not part:break
            data.extend(part)
        return data.decode("ascii",errors="replace").strip()


def until(action, timeout=20):
    until_time = time.monotonic()+timeout
    result = None
    while time.monotonic()<until_time:
        try:
            result=action()
            if result is not None:
                return result
        except (OSError,subprocess.TimeoutExpired):
            pass
        time.sleep(0.2)
    raise AssertionError(f"Condition not met after {timeout}s; last reply={result!r}")


def main(binary, generator, daemon_binary):
    with tempfile.TemporaryDirectory(prefix="bam-pulse-integration-") as root:
        runtime=pathlib.Path(root)/"runtime"
        runtime.mkdir(mode=0o700)
        env=os.environ.copy()
        env.update({
            "XDG_RUNTIME_DIR":str(runtime),
            "PIPEWIRE_RUNTIME_DIR":str(runtime),
            "PIPEWIRE_REMOTE":"pipewire-0",
            "PULSE_SERVER":f"unix:{runtime}/pulse/native",
            "DISABLE_RTKIT":"1",
        })
        pwlog=open(pathlib.Path(root)/"pipewire.log","ab",buffering=0)
        pulselog=open(pathlib.Path(root)/"pipewire-pulse.log","ab",buffering=0)
        streamlog=open(pathlib.Path(root)/"stream.log","ab",buffering=0)
        wplog=open(pathlib.Path(root)/"wireplumber.log","ab",buffering=0)
        daemonlog=open(pathlib.Path(root)/"daemon.log","ab",buffering=0)
        daemon_socket=runtime/"bam-rust-pulse-alpha"/"control.sock"
        pw=None
        pulse=None
        stream=None
        daemon=None
        wp=None
        try:
            pw=subprocess.Popen(["pipewire"],env=env,stdout=pwlog,stderr=subprocess.STDOUT)
            wp=subprocess.Popen(["wireplumber"],env=env,stdout=wplog,stderr=subprocess.STDOUT)
            pulse=subprocess.Popen(["pipewire-pulse"],env=env,stdout=pulselog,stderr=subprocess.STDOUT)
            def connected():
                if pw.poll() is not None or pulse.poll() is not None or wp.poll() is not None:
                    raise AssertionError("PipeWire or pipewire-pulse unexpectedly exited")
                r=command([binary,"list"],env)
                return r if r.returncode==0 and r.stdout.startswith("OK sink-inputs") else None
            until(connected)
            print("PASS: libpulse connects to isolated pipewire-pulse without a subprocess in BAM")
            daemon=subprocess.Popen([daemon_binary,"--pulse"],env=env,
                                    stdout=daemonlog,stderr=subprocess.STDOUT)
            def daemon_connected():
                if daemon.poll() is not None:
                    raise AssertionError("BAM pulse daemon exited unexpectedly")
                try:
                    reply=ipc(daemon_socket,"pulse list")
                    return reply if reply.startswith("OK sink-inputs") else None
                except (OSError,TimeoutError):
                    return None
            until(daemon_connected,timeout=20)
            print("PASS: persistent BAM pulse daemon connects over isolated IPC")

            loaded=command(["pactl","load-module","module-null-sink",
                            "sink_name=bam_ci_sink"],env)
            if loaded.returncode!=0:
                raise AssertionError(f"null-sink module failed: {loaded.stdout} {loaded.stderr}")
            stream=subprocess.Popen([generator],env=env,stdout=streamlog,stderr=subprocess.STDOUT)
            def live_input():
                if stream.poll() is not None:
                    raise AssertionError(f"synthetic Pulse playback exited: {stream.returncode}")
                r=command([binary,"list"],env)
                if r.returncode!=0:return None
                lines=r.stdout.strip().splitlines()
                if len(lines)<2:return None
                row=lines[1].split()
                return int(row[0]) if len(row)==4 else None
            index=until(live_input,timeout=20)
            print(f"PASS: native libpulse enumerates live sink-input {index}")

            first=command([binary,"read",str(index)],env)
            if first.returncode!=0 or "OK observed-pulse" not in first.stdout:
                raise AssertionError(f"initial readback failed: {first.stderr}")
            mute=command([binary,"mute",str(index),"true","--apply"],env)
            if mute.returncode!=0 or "OK observed-pulse" not in mute.stdout:
                raise AssertionError(f"native mute not confirmed: {mute.stderr}")
            read_mute=command([binary,"read",str(index)],env)
            if "mute=true" not in read_mute.stdout:
                raise AssertionError(f"mute readback incorrect: {read_mute.stdout}")
            print("PASS: native mute is confirmed by independent server readback")

            gain=command([binary,"gain",str(index),"0.4","--apply"],env)
            if gain.returncode!=0 or "OK observed-pulse" not in gain.stdout:
                raise AssertionError(f"native volume not confirmed: {gain.stderr}")
            after=command([binary,"read",str(index)],env)
            if after.returncode!=0 or "volume=" not in after.stdout:
                raise AssertionError(f"volume readback unavailable: {after.stdout} {after.stderr}")
            value=float(after.stdout.split("volume=",1)[1].split()[0])
            if abs(value-0.4)>0.015:
                raise AssertionError(f"wrong volume readback: {value}")
            print(f"PASS: native volume is confirmed by independent server readback ({value:.3f})")
            result=ipc(daemon_socket,f"pulse read {index}")
            if f"index={index}" not in result or not result.startswith("OK observed-pulse"):
                raise AssertionError(f"daemon read failed: {result}")
            result=ipc(daemon_socket,f"pulse mute {index} false")
            if result!="OK observed-pulse":
                raise AssertionError(f"daemon mute failed: {result}")
            observed=command([binary,"read",str(index)],env)
            if "mute=false" not in observed.stdout:
                raise AssertionError(f"daemon mute not reflected by server: {observed.stdout}")
            print("PASS: persistent daemon mute confirmed by independent CLI readback")
            result=ipc(daemon_socket,f"pulse gain {index} 0.65")
            if result!="OK observed-pulse":
                raise AssertionError(f"daemon volume failed: {result}")
            observed=command([binary,"read",str(index)],env)
            if observed.returncode or "volume=" not in observed.stdout:
                raise AssertionError(f"daemon volume missing in server: {observed.stdout}")
            measured=float(observed.stdout.split("volume=",1)[1].split()[0])
            if abs(measured-0.65)>0.015:
                raise AssertionError(f"daemon volume mismatch: {measured}")
            print(f"PASS: persistent daemon volume confirmed by independent CLI readback ({measured:.3f})")

            # Two isolated virtual endpoints: moving a stream is not duplication.
            for sink_name in ("bam_monitor", "bam_stream"):
                created=command(["pactl","load-module","module-null-sink",
                                 f"sink_name={sink_name}"],env)
                if created.returncode!=0:
                    raise AssertionError(f"cannot create {sink_name}: {created.stderr}")
            reply=ipc(daemon_socket,"pulse busses")
            if not reply.startswith("OK busses monitor="):
                raise AssertionError(f"cannot discover virtual busses: {reply}")
            busses=dict(part.split("=",1) for part in reply.split()[2:])
            monitor_sink=int(busses["monitor"])
            stream_sink=int(busses["stream"])
            if monitor_sink==stream_sink:
                raise AssertionError("virtual sink indices must be distinct")
            print(f"PASS: distinct virtual Monitor/Stream sinks discovered ({monitor_sink}, {stream_sink})")

            def independent_sink(stream_id):
                info=command(["pactl","--format=json","list","sink-inputs"],env)
                if info.returncode!=0:
                    raise AssertionError(f"server query failed: {info.stderr}")
                for item in json.loads(info.stdout):
                    if int(item["index"])==stream_id:
                        return int(item["sink"])
                raise AssertionError("synthetic playback stream disappeared")

            for bus,sink in (("monitor",monitor_sink),("stream",stream_sink)):
                result=ipc(daemon_socket,f"pulse route {index} {bus}")
                if result!=f"OK observed-route sink={sink}":
                    diagnostic=command(["pactl","move-sink-input",str(index),f"bam_{bus}"],env)
                    raise AssertionError(
                        f"native routing not confirmed: {result}; "
                        f"pactl diagnostic rc={diagnostic.returncode}; "
                        f"stderr={diagnostic.stderr.strip()}")
                if independent_sink(index)!=sink:
                    raise AssertionError(f"independent readback failed for {bus}")
                print(f"PASS: application stream routed to virtual {bus} sink {sink}")

            # The Pulse server is deliberately restarted while BAM stays alive.
            # The daemon must not return a stale success while the server is down.
            stop(stream)
            stream=None
            stop(pulse)
            pulse=None
            def unavailable():
                result=ipc(daemon_socket,"pulse list")
                return result if result.startswith("ERR pulse-") else None
            until(unavailable,timeout=16)
            print("PASS: persistent daemon reports pipewire-pulse outage as an error")
            pulse=subprocess.Popen(["pipewire-pulse"],env=env,
                                   stdout=pulselog,stderr=subprocess.STDOUT)
            until(connected,timeout=25)
            def recovered():
                result=ipc(daemon_socket,"pulse list")
                return result if result.startswith("OK sink-inputs") else None
            until(recovered,timeout=25)
            print("PASS: persistent daemon reconnects after pipewire-pulse restart")

            loaded=command(["pactl","load-module","module-null-sink",
                            "sink_name=bam_ci_sink"],env)
            if loaded.returncode!=0:
                raise AssertionError(f"restored null-sink module failed: {loaded.stderr}")
            stream=subprocess.Popen([generator],env=env,stdout=streamlog,
                                    stderr=subprocess.STDOUT)
            index=until(live_input,timeout=20)
            result=ipc(daemon_socket,f"pulse mute {index} true")
            if result!="OK observed-pulse":
                raise AssertionError(f"post-reconnect mute failed: {result}")
            observed=command([binary,"read",str(index)],env)
            if "mute=true" not in observed.stdout:
                raise AssertionError(f"post-reconnect mute not observed: {observed.stdout}")
            print("PASS: actual mute works after full Pulse server restart")

        except Exception:
            for name in ("pipewire.log","pipewire-pulse.log","wireplumber.log","stream.log","daemon.log"):
                logpath=pathlib.Path(root)/name
                print(f"=== {name} ===",file=sys.stderr)
                print(logpath.read_text(errors="replace")[-6000:],file=sys.stderr)
            raise
        finally:
            stop(stream)
            stop(daemon)
            stop(pulse)
            stop(wp)
            stop(pw)
            pwlog.close()
            pulselog.close()
            streamlog.close()
            wplog.close()
            daemonlog.close()


if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("usage: pulse_lifecycle.py /path/to/bam-pulse-control /path/to/bam-pulse-ci-stream /path/to/bam-daemon")
    main(str(pathlib.Path(sys.argv[1]).resolve()),str(pathlib.Path(sys.argv[2]).resolve()),
         str(pathlib.Path(sys.argv[3]).resolve()))
