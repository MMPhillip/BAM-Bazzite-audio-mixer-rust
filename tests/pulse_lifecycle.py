#!/usr/bin/env python3
"""Headless verification of native libpulse control via a private pipewire-pulse.
This never connects to the host's real audio server or physical devices.
"""
import os
import json
import math
import struct
import wave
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
        client.settimeout(12)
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

            # Regression: old Python BAM / abandoned legacy modules may already
            # reserve the old fixed sink names. Never hijack or unload them.
            for legacy in ("bam_monitor","bam_stream"):
                created=command(["pactl","load-module","module-null-sink",
                                 f"sink_name={legacy}"],env)
                if created.returncode!=0:
                    raise AssertionError(f"cannot provision legacy sink {legacy}: {created.stderr}")
            print("PASS: legacy bam_monitor and bam_stream coexist before Rust Dual startup")

            # BAM creates private per-session null sinks and a one-way bridge.
            if ipc(daemon_socket,"pulse dual status")!="ERR pulse-18":
                raise AssertionError("Dual topology should be inactive initially")
            started=ipc(daemon_socket,"pulse dual start")
            if not started.startswith("OK dual monitor=") or " bridge=" not in started:
                raise AssertionError(f"cannot create Dual topology: {started}")
            labels=dict(part.split("=",1) for part in started.split()[2:])
            monitor_name=labels.get("monitor_name","")
            stream_name=labels.get("stream_name","")
            if not monitor_name.startswith("bam_rust_") or not stream_name.startswith("bam_rust_"):
                raise AssertionError(f"unique names missing from status: {started}")
            if monitor_name==stream_name or monitor_name in ("bam_monitor","bam_stream") or stream_name in ("bam_monitor","bam_stream"):
                raise AssertionError("Rust dual endpoints collided with legacy sinks")
            print(f"PASS: BAM session-specific names {monitor_name} and {stream_name}")
            if ipc(daemon_socket,"pulse dual start")!="ERR pulse-17":
                raise AssertionError("starting Dual twice should be rejected")
            if ipc(daemon_socket,"pulse dual status")!=started:
                raise AssertionError("Dual status must match actual created endpoints")
            print(f"PASS: BAM owns both virtual sinks and Monitor-to-Stream bridge ({started})")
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
                    diagnostic=command(["pactl","move-sink-input",str(index),
                                        monitor_name if bus=="monitor" else stream_name],env)
                    raise AssertionError(
                        f"native routing not confirmed: {result}; "
                        f"pactl diagnostic rc={diagnostic.returncode}; "
                        f"stderr={diagnostic.stderr.strip()}")
                if independent_sink(index)!=sink:
                    raise AssertionError(f"independent readback failed for {bus}")
                print(f"PASS: application stream routed to virtual {bus} sink {sink}")

            # Synthetic hardware sink: no host audio devices are exposed to CI.
            # Test explicit attachment and reject feedback to BAM virtual outputs.
            headset_name="alsa_output.bam_ci_headphones"
            fake=command(["pactl","load-module","module-null-sink",
                          f"sink_name={headset_name}"],env)
            if fake.returncode:
                raise AssertionError(f"cannot make fake headphones: {fake.stderr}")
            if ipc(daemon_socket,f"pulse monitor attach {stream_name}")!="ERR pulse-command":
                raise AssertionError("virtual sink must not be accepted as physical headset")
            attached=ipc(daemon_socket,f"pulse monitor attach {headset_name}")
            if not attached.startswith("OK monitor sink=") or f"sink_name={headset_name}" not in attached:
                raise AssertionError(f"headphone attach not verified: {attached}")
            if ipc(daemon_socket,"pulse monitor status")!=attached:
                raise AssertionError("headphone output status changed unexpectedly")
            if ipc(daemon_socket,f"pulse monitor attach {headset_name}")!="ERR pulse-17":
                raise AssertionError("double headset attach must be rejected")
            print("PASS: opt-in headset monitor attached without touching default routing")

            # Check actual nonzero audio crosses Monitor -> both Stream and headset.
            # A synthesized original 440 Hz tone is played only to Monitor.
            tonefile=pathlib.Path(root)/"bam-original-tone.wav"
            with wave.open(str(tonefile),"wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(48000)
                audio.writeframes(b"".join(
                    struct.pack("<h",int(12000*math.sin(2*math.pi*440*n/48000)))
                    for n in range(96000)))
            rawfile=pathlib.Path(root)/"stream-capture.raw"
            headsetfile=pathlib.Path(root)/"headset-capture.raw"
            with rawfile.open("wb") as capture_file, headsetfile.open("wb") as headset_output:
                capture=subprocess.Popen(
                    ["parec",f"--device={stream_name}.monitor","--raw",
                     "--format=s16le","--rate=48000","--channels=1"],
                    env=env,stdout=capture_file,stderr=streamlog)
                headset_capture=subprocess.Popen(
                    ["parec",f"--device={headset_name}.monitor","--raw",
                     "--format=s16le","--rate=48000","--channels=1"],
                    env=env,stdout=headset_output,stderr=streamlog)
                try:
                    time.sleep(0.8)
                    played=subprocess.run(
                        ["paplay",f"--device={monitor_name}",str(tonefile)],env=env,
                        stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                        text=True,timeout=12)
                    if played.returncode:
                        raise AssertionError(f"monitor playback failed: {played.stderr}")
                    time.sleep(0.5)
                finally:
                    stop(capture)
                    stop(headset_capture)
            def measured_peak(path):
                pcm=path.read_bytes()
                return len(pcm)//2,max(
                    (abs(v[0]) for v in struct.iter_unpack("<h",pcm[:len(pcm)//2*2])),
                    default=0)
            samples,peak=measured_peak(rawfile)
            hsamples,hpeak=measured_peak(headsetfile)
            if samples<1000 or peak<900:
                raise AssertionError(
                    f"no Stream signal (samples={samples}, peak={peak})")
            if hsamples<1000 or hpeak<900:
                raise AssertionError(
                    f"no headset signal (samples={hsamples}, peak={hpeak})")
            print(f"PASS: real nonzero audio simultaneous to Stream (peak={peak}) and headphones (peak={hpeak})")

            # A detached output does not remove hardware, or disrupt the Stream.
            if ipc(daemon_socket,"pulse monitor detach")!="OK monitor-detached":
                raise AssertionError("headphone bridge detach failed")
            if ipc(daemon_socket,"pulse monitor status")!="ERR pulse-18":
                raise AssertionError("detached headphone status incorrectly active")
            reattached=ipc(daemon_socket,f"pulse monitor attach {headset_name}")
            if not reattached.startswith("OK monitor sink="):
                raise AssertionError(f"cannot reattach headphone sink: {reattached}")
            print("PASS: explicit headphone detach and reattach")
            cli=pathlib.Path(daemon_binary).with_name("bamctl")
            source=command([str(cli),"obs-source"],env)
            if source.returncode or source.stdout.strip()!=f"{stream_name}.monitor":
                raise AssertionError(f"OBS source discovery invalid: {source.stdout} {source.stderr}")
            print("PASS: bamctl obs-source returns exact capture device")

            stopped=ipc(daemon_socket,"pulse dual stop")
            if stopped!="OK dual-stopped":
                raise AssertionError(f"Dual cleanup not confirmed: {stopped}")
            if ipc(daemon_socket,"pulse dual stop")!="ERR pulse-18":
                raise AssertionError("Dual cleanup should be idempotently rejected")
            def virtual_sinks_gone():
                sinks=command(["pactl","--format=json","list","sinks"],env)
                if sinks.returncode!=0:return None
                names={str(sink.get("name","")) for sink in json.loads(sinks.stdout)}
                if "bam_monitor" not in names or "bam_stream" not in names or headset_name not in names:
                    raise AssertionError("BAM removed legacy or physical-test sink")
                return True if monitor_name not in names and stream_name not in names else None
            until(virtual_sinks_gone,timeout=12)
            print("PASS: dual stop unloads only BAM-owned virtual devices, preserving legacy sinks")

            # Graceful daemon termination also cleans up modules it created.
            again=ipc(daemon_socket,"pulse dual start")
            if not again.startswith("OK dual monitor="):
                raise AssertionError(f"Dual restart failed: {again}")
            stop(daemon)
            daemon=None
            until(virtual_sinks_gone,timeout=12)
            print("PASS: graceful daemon shutdown removes its own virtual modules")
            daemon=subprocess.Popen([daemon_binary,"--pulse"],env=env,
                                    stdout=daemonlog,stderr=subprocess.STDOUT)
            until(daemon_connected,timeout=20)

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
