#!/usr/bin/env python3
"""One-shot local service; no self-restart and no periodically rebuilding modules.

One UNIX control socket and one pactl-subscribe event listener. 9 fixed
sinks are normally supplied by PipeWire, with recovery of missing endpoints.
"""
import json, os, re, signal, socket, socketserver, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from core import Controller, AudioError, STATE, VERSION, POOL

controller=Controller()
closing=threading.Event()

class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(6)
        try:
            raw=self.rfile.readline(16385)
            if len(raw)>16384 or not raw.endswith(b'\n'):
                raise ValueError('Requisição grande/incompleta')
            req=json.loads(raw)
            if not isinstance(req,dict) or not isinstance(req.get('op'),str):
                raise ValueError('Requisição inválida')
            allowed={'ping':{'op'},'performance':{'op'},'status':{'op'},'discover':{'op'},'master_status':{'op'},
             'master_volume':{'op','bus','volume'},'monitor_output':{'op','name'},
             'configure':{'op','app','name','monitor_volume','stream_volume','stream_enabled','enabled'},
             'set_channel_output':{'op','app','sink_name'},
             'assign_app':{'op','app','member'},'unassign_app':{'op','app','member'},
             'group_join':{'op','app','member'},'group_leave':{'op','app','member','confirm'},
             'plugins_status':{'op'},'plugins_folder':{'op','folder'},
             'plugins_add':{'op','channel','plugin_id'},
             'plugins_remove':{'op','channel','position'},
             'plugins_bypass':{'op','channel','position'},
             'plugins_save_preset':{'op','channel','name'},
             'plugins_load_preset':{'op','channel','name'},
             'create_output':{'op','name'},'add':{'op','app','name'},
             'remove':{'op','app','confirm'},'reassign':{'op','app','new_app','confirm'}}
            if req['op'] not in allowed or set(req)-allowed[req['op']]:
                raise ValueError('Operação ou parâmetros desconhecidos')
            data=controller.dispatch(req)
            response={'ok':True,'data':data}
        except (ValueError,RuntimeError,TypeError,KeyError,IndexError, OSError) as e:
            response={'ok':False,'error':str(e)[:500]}
        self.wfile.write((json.dumps(response,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8'))

class Server(socketserver.ThreadingMixIn,socketserver.UnixStreamServer):
    daemon_threads=True
    block_on_close=False
    request_queue_size=16
    allow_reuse_address=False

def watch_audio():
    """No continual scan: one event wakes a debounced reconciliation."""
    while not closing.is_set():
        try:
            proc=subprocess.Popen(['pactl','subscribe'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                  text=True,bufsize=1,env={**os.environ,'LC_ALL':'C'})
        except OSError as e:
            print('Assinatura PipeWire não disponível:',e,flush=True)
            closing.wait(2)
            continue
        try:
            controller.route_wake.set()
            for line in proc.stdout:
                if closing.is_set():break
                if 'sink-input' in line and any(token in line for token in ('new','change','remove')):
                    # A fader change emits a Pulse 'change' event too. Don't
                    # re-scan the graph for each drag step on OUR bridge input.
                    match=re.search(r'#(\d+)',line)
                    if ('change' in line and match and
                            controller.own_bridge_input(int(match.group(1)))):
                        continue
                    controller.route_wake.set()
                elif (' on sink #' in line or ' on server ' in line):
                    # Device hotplug, profile switch, or new system default.
                    controller.route_wake.set()
        finally:
            proc.terminate()
            try:proc.wait(timeout=2)
            except subprocess.TimeoutExpired:proc.kill()
        if not closing.is_set():
            print('BAM: reconectando eventos do PipeWire.',flush=True)
            closing.wait(2)

def reconcile():
    """Respond to events immediately; recover lost cold-login events.

    After a reboot the output or app may appear before pactl subscribe
    attaches. During the first 90 s, retry reconciliation every 2 s.
    Afterwards, no periodic device scan remains.
    """
    cold_login_deadline = time.monotonic() + 90.0
    next_cold_login_probe = time.monotonic()
    while not closing.is_set():
        controller.wake_pending_routes()
        woke = controller.route_wake.wait(timeout=0.5)
        if closing.is_set():
            break
        now = time.monotonic()
        cold_login_probe = (not woke and now < cold_login_deadline
                            and now >= next_cold_login_probe)
        if woke or cold_login_probe:
            if woke:
                controller.route_wake.clear()
                time.sleep(.15)
            if now < cold_login_deadline:
                next_cold_login_probe = time.monotonic() + 2.0
            try:
                controller.refresh_monitor_target()
                # This recreates bridge pairs for streams already in bam_*.
                controller.route_apps()
            except (AudioError,ValueError,OSError) as e:
                print('Roteamento/dispositivo de evento indisponível:',str(e)[:160],flush=True)
        else:
            try:
                controller.reap_idle_bridges()
            except (AudioError,ValueError,OSError) as e:
                print('Ponte ociosa não removida:',str(e)[:160],flush=True)

def main():
    if os.geteuid()==0:
        raise SystemExit('BAM não deve ser iniciado por root')
    path=STATE/'control.sock'
    if STATE.is_symlink():raise SystemExit('Diretório runtime é symlink')
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    os.chmod(STATE,0o700)
    if path.exists():
        if path.is_symlink():raise SystemExit('Socket é symlink')
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as probe:
                probe.settimeout(.3);probe.connect(str(path))
                raise SystemExit('Outra API BAM v0.9.38 já está ativa')
        except (ConnectionRefusedError,FileNotFoundError):
            path.unlink()
    try:controller.start()
    except (AudioError,ValueError,OSError,KeyError) as e:
        print('BAM v0.9.38 não iniciado:',e,flush=True)
        return 2
    srv=Server(str(path),Handler)
    os.chmod(path,0o600)
    def stop(*_):
        closing.set()
        threading.Thread(target=srv.shutdown,daemon=True).start()
    signal.signal(signal.SIGINT,stop)
    signal.signal(signal.SIGTERM,stop)
    threading.Thread(target=watch_audio,daemon=True,name='bam-events').start()
    threading.Thread(target=reconcile,daemon=True,name='bam-router').start()
    print(f'BAM v{VERSION} ready. {len(POOL)} PipeWire fixed sinks; no legacy services.',flush=True)
    try:srv.serve_forever(poll_interval=.3)
    finally:
        closing.set();srv.server_close();controller.shutdown()
        if path.exists() and not path.is_symlink():path.unlink()
    return 0

if __name__=='__main__':sys.exit(main())
