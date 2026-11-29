#!/usr/bin/env python3
"""CI-only lifecycle/recovery verification for the Rust native channel session.

The test uses private PipeWire and WirePlumber sockets, never the desktop's
PipeWire, installed BAM services, headphones, microphones, or OBS instance.
Python is solely a test orchestrator; the live controller is written in Rust.
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import time

from native_sink_lifecycle import cmd, stop, until
import json


def main(service_binary,stream_binary):
    with tempfile.TemporaryDirectory(prefix="bam-native-session-") as root:
        runtime=pathlib.Path(root)/"run"
        state_dir=pathlib.Path(root)/"state"
        runtime.mkdir(mode=0o700)
        state_dir.mkdir(mode=0o700)
        # Exact persisted format used by Rust ChannelStore; app ownership is
        # independent of friendly channel names, including UTF-8 names.
        state_dir.joinpath("channels-v1.bam").write_text(
            "BAM-CHANNELS-1\t3\n"
            f"C\t1\t{'Música'.encode().hex()}\n"
            f"A\t1\t{'org.bam.Test'.encode().hex()}\n"
            f"C\t2\t{'Outra saída'.encode().hex()}\n",
            encoding="utf-8",
        )
        os.chmod(state_dir/"channels-v1.bam",0o600)
        env=os.environ.copy()
        env.update({
            "XDG_RUNTIME_DIR":str(runtime),
            "PIPEWIRE_RUNTIME_DIR":str(runtime),
            "PIPEWIRE_REMOTE":"pipewire-0",
            "DISABLE_RTKIT":"1",
            "BAM_NATIVE_STAGING_ONLY":"1",
        })
        log=open(pathlib.Path(root)/"audio.log","ab",buffering=0)
        session_log=open(pathlib.Path(root)/"native-session.log","ab",buffering=0)
        pw=wp=service=stream=None

        def output():
            session_log.flush()
            return pathlib.Path(session_log.name).read_text(errors="replace")

        def snapshot():
            if pw.poll() is not None or (wp is not None and wp.poll() is not None):
                log.flush()
                raise AssertionError("Private audio server exited: "+
                    pathlib.Path(log.name).read_text(errors="replace")[-2000:])
            result=cmd(["pw-dump"],env)
            if result.returncode:return None
            # pw-dump may emit several valid JSON snapshots while the graph
            # is changing rapidly. Decode the latest complete array, rather
            # than rejecting a second snapshot as "Extra data".
            decoder=json.JSONDecoder()
            text=result.stdout
            position=0
            latest=None
            while position<len(text):
                while position<len(text) and text[position].isspace():
                    position+=1
                if position>=len(text):break
                try:
                    parsed,end=decoder.raw_decode(text,position)
                except json.JSONDecodeError:
                    break
                if isinstance(parsed,list):latest=parsed
                position=end
            return latest

        def sink_ids():
            graph=snapshot()
            if graph is None:return {}
            return {
                (obj.get("info") or {}).get("props",{}).get("node.name"):obj.get("id")
                for obj in graph if obj.get("type")=="PipeWire:Interface:Node"
                and (obj.get("info") or {}).get("props",{}).get("media.class")=="Audio/Sink"
            }

        def play_nodes_and_links():
            graph=snapshot()
            if graph is None:return ([],[])
            nodes=[
                obj.get("id") for obj in graph
                if obj.get("type")=="PipeWire:Interface:Node"
                and (obj.get("info") or {}).get("props",{}).get("node.name")
                    == "bam-ci-secondary-stream"
            ]
            links=[]
            for obj in graph:
                if obj.get("type")!="PipeWire:Interface:Link":continue
                props=(obj.get("info") or {}).get("props") or {}
                try:
                    output_node=int(props.get("link.output.node",-1))
                    input_node=int(props.get("link.input.node",-1))
                except (ValueError,TypeError):continue
                links.append((output_node,input_node))
            return nodes,links

        def routed(stream_generation):
            if service.poll() is not None:
                raise AssertionError("Rust channel service exited: "+output()[-2500:])
            if stream.poll() is not None:
                raise AssertionError("Synthetic playback exited")
            sinks=sink_ids()
            dest=sinks.get("BAM_channel_0000000000000001")
            other=sinks.get("BAM_channel_0000000000000002")
            if dest is None or other is None:return None
            nodes,links=play_nodes_and_links()
            if len(nodes)!=1:return None
            node=nodes[0]
            confirmed=(node,dest) in links and (node,other) not in links
            ack="OK native-session-route-confirmed stream="
            if confirmed and output().count(ack)>=stream_generation:
                return node
            return None

        try:
            pw=subprocess.Popen(["pipewire"],env=env,stdout=log,stderr=subprocess.STDOUT)
            until(snapshot)
            wp=subprocess.Popen(["wireplumber"],env=env,stdout=log,stderr=subprocess.STDOUT)
            until(snapshot)

            service=subprocess.Popen(
                [service_binary,"--staging-only","--state-dir",str(state_dir)],
                env=env,stdout=session_log,stderr=subprocess.STDOUT)
            def ready():
                if service.poll() is not None:
                    raise AssertionError("Rust session failed: "+output()[-4000:])
                names=sink_ids()
                return all(name in names for name in (
                    "BAM_channel_0000000000000001",
                    "BAM_channel_0000000000000002"))
            until(ready)
            print("PASS: Rust loaded persisted names and owns both virtual sinks")

            for generation in (1,2):
                stream=subprocess.Popen([stream_binary,"2"],env=env,
                    stdout=log,stderr=subprocess.STDOUT)
                try:
                    node=until(lambda:routed(generation),seconds=25)
                except AssertionError as error:
                    raise AssertionError(f"{error}; service={output()[-3500:]}; "
                        f"graph={play_nodes_and_links()}")
                print(f"PASS: Rust session automatically routed playback generation {generation} to channel 1 (node {node})")
                stop(stream)
                stream=None
                until(lambda:not play_nodes_and_links()[0])
                print(f"PASS: old playback generation {generation} was retired")

            stop(service)
            service=None
            until(lambda:not any(name.startswith("BAM_channel_") for name in sink_ids()))
            print("PASS: native channel service shutdown removed only its virtual sinks")
        finally:
            stop(stream)
            stop(service)
            stop(wp)
            stop(pw)
            session_log.close()
            log.close()


if __name__=="__main__":
    if len(sys.argv)!=3:
        sys.exit("Usage: native_service_lifecycle.py <Rust channel service> <synthetic stream>")
    main(sys.argv[1],sys.argv[2])
