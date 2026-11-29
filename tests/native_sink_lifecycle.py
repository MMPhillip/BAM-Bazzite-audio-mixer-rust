#!/usr/bin/env python3
"""Verify Rust PipeWire sink creation and cleanup in a private session.
Does not access the desktop, any installed BAM service or physical devices.
"""
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time


def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def cmd(args, env, timeout=5):
    return subprocess.run(args, env=env, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout)


def until(action, seconds=20):
    deadline=time.monotonic()+seconds
    latest=None
    while time.monotonic()<deadline:
        latest=action()
        if latest:
            return latest
        time.sleep(0.2)
    raise AssertionError(f"timed out: {latest!r}")


def main(binary, observer_binary, stream_binary, router_binary):
    with tempfile.TemporaryDirectory(prefix="bam-native-sinks-") as root:
        runtime=pathlib.Path(root)/"run"
        runtime.mkdir(mode=0o700)
        env=os.environ.copy()
        env.update({
            "XDG_RUNTIME_DIR":str(runtime),
            "PIPEWIRE_RUNTIME_DIR":str(runtime),
            "PIPEWIRE_REMOTE":"pipewire-0",
            "DISABLE_RTKIT":"1",
        })
        log=open(pathlib.Path(root)/"servers.log","ab",buffering=0)
        observerlog=open(pathlib.Path(root)/"graph.log","ab",buffering=0)
        route_log=open(pathlib.Path(root)/"native-route.log","ab",buffering=0)
        pw=wp=producer=observer=target_stream=router=None
        def observed(text):
            observerlog.flush()
            return text in pathlib.Path(observerlog.name).read_text(errors="replace")
        sink="BAM_channel_0000000000000001"
        try:
            pw=subprocess.Popen(["pipewire"],env=env,stdout=log,stderr=subprocess.STDOUT)

            def snapshot():
                if pw.poll() is not None or (wp is not None and wp.poll() is not None):
                    log.flush()
                    details=pathlib.Path(log.name).read_text(errors="replace")[-3000:]
                    raise AssertionError("isolated PipeWire/WirePlumber stopped: " + details)
                output=cmd(["pw-dump"],env)
                if output.returncode:
                    return None
                return json.loads(output.stdout)

            # WirePlumber may exit if the isolated PipeWire daemon has not yet
            # opened its socket. Start it only after the server answers.
            until(snapshot)
            wp=subprocess.Popen(["wireplumber"],env=env,stdout=log,stderr=subprocess.STDOUT)
            until(snapshot)

            def sink_nodes():
                graph=snapshot()
                if graph is None:
                    return None
                nodes=[]
                for obj in graph:
                    info=(obj.get("info") or {})
                    props=(info.get("props") or {})
                    if props.get("node.name")==sink:
                        nodes.append((obj,props))
                return nodes

            # The real PipeWire registry observer is running before the
            # sink is created. This verifies live events, not snapshots alone.
            observer=subprocess.Popen([observer_binary],env=env,
                stdout=observerlog,stderr=subprocess.STDOUT)
            until(lambda: observed("BAM native graph observer: read-only"))
            producer=subprocess.Popen([binary,"--route-demo"],env=env,stdout=log,stderr=subprocess.STDOUT)
            def provisioned():
                if producer.poll() is not None:
                    raise AssertionError(f"native sink smoke process exited: {producer.returncode}")
                nodes=sink_nodes()
                if not nodes:
                    return None
                if len(nodes)!=1:
                    raise AssertionError(f"expected exactly one BAM sink, got {len(nodes)}")
                obj,props=nodes[0]
                if props.get("media.class")!="Audio/Sink":
                    raise AssertionError(f"BAM sink media.class incorrect: {props}")
                return props
            props=until(provisioned)
            assert "Música" in props.get("node.description",""), props
            print("PASS: Rust created a real, correctly named virtual PipeWire Audio/Sink")
            until(lambda: observed("node-observed id=") and observed("BAM_channel_0000000000000001"))
            print("PASS: Rust graph observer received BAM sink registry event")

            # Generate a new WirePlumber-managed playback stream with an
            # explicit target.object hint. Only a genuine graph Link counts as
            # a confirmed route; the metadata hint itself is not sufficient.
            target_stream=subprocess.Popen([stream_binary],env=env,
                stdout=log,stderr=subprocess.STDOUT)
            sink_id=sink_nodes()[0][0]["id"]
            def connected_to_sink():
                if target_stream.poll() is not None:
                    raise AssertionError("native target stream terminated")
                graph=snapshot()
                if graph is None:
                    return None
                stream_ids={
                    obj["id"] for obj in graph
                    if (obj.get("info") or {}).get("props",{}).get("node.name")
                        == "bam-ci-target-stream"
                }
                if not stream_ids:
                    return None
                for obj in graph:
                    if obj.get("type")!="PipeWire:Interface:Link":
                        continue
                    props=(obj.get("info") or {}).get("props") or {}
                    try:
                        output=int(props.get("link.output.node",-1))
                        destination=int(props.get("link.input.node",-1))
                    except (TypeError,ValueError):
                        continue
                    if output in stream_ids and destination==sink_id:
                        return (output,obj["id"])
                return None
            connected,link_id=until(connected_to_sink,seconds=25)
            print(f"PASS: independent PipeWire graph confirms playback node {connected} linked to BAM sink {sink_id}")
            until(lambda: observed("link-observed id=") and
                observed(f"output={connected} input={sink_id}"))
            print("PASS: Rust graph observer registered the actual playback-to-channel link")

            stop(target_stream);target_stream=None
            until(lambda: observed(f"link-removed id={link_id}"))
            print("PASS: Rust graph observer invalidates links when playback ends")

            # New stream initially plays to channel 2, with a real Link.
            # A separate Rust client must bind WirePlumber's "default"
            # metadata, request channel 1, then independently confirm a Link.
            secondary="BAM_channel_0000000000000002"
            def second_sink():
                graph=snapshot()
                if graph is None:
                    return None
                return next((obj["id"] for obj in graph
                    if (obj.get("info") or {}).get("props",{}).get("node.name")
                       == secondary),None)
            second_id=until(second_sink)
            target_stream=subprocess.Popen([stream_binary,"2"],env=env,
                stdout=log,stderr=subprocess.STDOUT)

            def stream_nodes():
                graph=snapshot()
                if graph is None:return []
                return [obj["id"] for obj in graph
                    if obj.get("type")=="PipeWire:Interface:Node"
                    and (obj.get("info") or {}).get("props",{}).get("node.name")
                       == "bam-ci-secondary-stream"]

            def link_exists(source,destination):
                graph=snapshot()
                if graph is None:return False
                for obj in graph:
                    if obj.get("type")!="PipeWire:Interface:Link":
                        continue
                    props=(obj.get("info") or {}).get("props") or {}
                    try:
                        src=int(props.get("link.output.node",-1))
                        dst=int(props.get("link.input.node",-1))
                    except (TypeError,ValueError):continue
                    if src==source and dst==destination:
                        return True
                return False

            def initial_route():
                if target_stream.poll() is not None:
                    raise AssertionError("second target stream exited")
                nodes=stream_nodes()
                if len(nodes)!=1:return None
                return nodes[0] if link_exists(nodes[0],second_id) else None
            try:
                source_id=until(initial_route,seconds=25)
            except AssertionError as error:
                graph=snapshot() or []
                nodes=[(o.get("id"),(o.get("info") or {}).get("props",{}).get("node.name"))
                    for o in graph if o.get("type")=="PipeWire:Interface:Node"]
                links=[(o.get("info") or {}).get("props",{}) for o in graph
                    if o.get("type")=="PipeWire:Interface:Link"]
                log.flush()
                excerpt=pathlib.Path(log.name).read_text(errors="replace")[-3000:]
                raise AssertionError(f"{error}; nodes={nodes}; links={links}; server={excerpt}")
            print("PASS: playback started on channel 2 before native reassignment")

            router=subprocess.Popen([router_binary],env=env,
                stdout=route_log,stderr=subprocess.STDOUT)
            def native_moved():
                if router.poll() is not None and router.returncode!=0:
                    route_log.flush()
                    raise AssertionError(pathlib.Path(route_log.name).read_text(errors="replace")[-3000:])
                return (router.poll()==0 and link_exists(source_id,sink_id)
                        and not link_exists(source_id,second_id))
            try:
                until(native_moved,seconds=25)
            except AssertionError as error:
                route_log.flush()
                details=pathlib.Path(route_log.name).read_text(errors="replace")
                graph=snapshot() or []
                links=[(o.get("info") or {}).get("props",{}) for o in graph
                    if o.get("type")=="PipeWire:Interface:Link"]
                metadata=[o.get("info",{}) for o in graph
                    if o.get("type")=="PipeWire:Interface:Metadata"]
                raise AssertionError(
                    f"{error}; source={source_id}, dst1={sink_id}, dst2={second_id}; "
                    f"router_exit={router.poll()}; router_log={details[-2500:]}; "
                    f"links={links}; metadata={metadata}")
            route_log.flush()
            details=pathlib.Path(route_log.name).read_text(errors="replace")
            if "OK native-route-confirmed" not in details:
                raise AssertionError("Rust route command did not confirm server links: "+details)
            print("PASS: Rust metadata routing moved active application from channel 2 to channel 1")
            stop(router);router=None
            stop(target_stream);target_stream=None
            stop(producer);producer=None
            until(lambda: [] if sink_nodes() else True)
            print("PASS: sink disappeared when its creating Rust client exited")
            until(lambda: observed("bam-sink-removed id="))
            print("PASS: Rust graph observer invalidated disappearing sink")
        finally:
            stop(router);stop(target_stream);stop(producer);stop(observer);stop(wp);stop(pw)
            observerlog.close()
            route_log.close()
            log.close()


if __name__=="__main__":
    if len(sys.argv)!=5:
        sys.exit("usage: native_sink_lifecycle.py <native-sink-smoke> <native-graph> <native-target-stream> <native-route-smoke>")
    main(sys.argv[1],sys.argv[2],sys.argv[3],sys.argv[4])
