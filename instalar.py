#!/usr/bin/env python3
"""BAM v0.9.38.10 consolidated installer. No sudo, no legacy service changes.

--apply installs a single opt-in service and starts it ONCE, never enables
it at login automatically. --enable-login can be used after local validation.
--rollback stops only this service and removes only its installed files.
"""
from __future__ import annotations
import argparse, json, os, shutil, subprocess, sys, tempfile, socket, time
from pathlib import Path
BASE=Path(__file__).resolve().parent
HOME=Path.home()
APP=HOME/'.local/share/bam-mixer-v0938'
BIN=HOME/'.local/bin/bam-mixer-v0938'
UNIT=HOME/'.config/systemd/user/bam-mixer-v0938.service'
DESKTOP=HOME/'.local/share/applications/io.github.bam.AudioMixer.v0938.desktop'
STATE=HOME/'.local/state/bam-mixer-v0938-installer'
MARKER=STATE/'manifest.json'
LEGACY=['bam-mixer-v0937.service','bam-audio.service','bam-rust-bridge-keeper.service','bam-rust-channel-manager.service',
 'bam-rust-control-api.service','bam-rust-default-audio.service','bam-rust-native-daemon.service',
 'bam-rust-native-restore.service','bam-rust-stream-master-restore.service',
 'bam-rust-vlc-router.service','bam-mixer-boot-recovery.service',
 'bam-rust-native-restore-retry.timer','bam-rust-stream-master-restore.timer']
POOL=['bam_browser','bam_music','bam_system','bam_game','bam_aux_1','bam_aux_2','bam_aux_3','bam_aux_4','bam_chat']

def command(*args,allow_fail=False):
    proc=subprocess.run(args,capture_output=True,text=True,errors='replace',timeout=10)
    if proc.returncode and not allow_fail:raise RuntimeError((proc.stderr or proc.stdout).strip()[:300])
    return proc.stdout.strip()

def check():
    if os.geteuid()==0:raise RuntimeError('Não execute como root/sudo')
    states=[]
    for unit in LEGACY:
        s=command('systemctl','--user','is-active',unit,allow_fail=True)
        if s in ('active','activating','reloading'):states.append(unit)
    if states:raise RuntimeError('Serviços antigos ainda ativos: '+', '.join(states))
    sinks={line.split()[1] for line in command('pactl','list','short','sinks').splitlines() if len(line.split())>=2}
    if set(POOL)-sinks:raise RuntimeError('Instale primeiro o pool de nove canais; faltam: '+', '.join(sorted(set(POOL)-sinks)))
    for x in ('backend/core.py','backend/server.py','backend/manager.py','ui/bam_ui.py','ui/bam_transport.py'):
        if not (BASE/x).is_file():raise RuntimeError('Arquivo ausente: '+x)
    # Monitor is selected dynamically by backend/core.py. Do not block installation
    # when a previously saved device changed profile/name or is not yet connected.
    physical=command('pactl','get-default-sink',allow_fail=True)
    if not physical or physical.startswith(('bam_','bam-')) or physical not in sinks:
        print('AVISO: sem saída física padrão disponível agora; o Monitor aguardará uma saída.')
    if not shutil.which('parec') and not shutil.which('pacat'):
        print('AVISO: faltam parec/pacat; os medidores não terão amostragem')
    print('Pré-checagem APROVADA: pool 9/9; BAM antigo inativo; saída física padrão: '+
          physical)
    return True

def service_text():
    py='/usr/bin/python3'
    return ("[Unit]\nDescription=BAM Mixer v0.9.38 independent pool controller\n"
            "After=pipewire-pulse.service wireplumber.service\n"
            "Wants=pipewire-pulse.service wireplumber.service\n"
            "StartLimitIntervalSec=120\nStartLimitBurst=1\n\n"
            "[Service]\nType=simple\n"
            f'ExecStart={py} "{APP}/backend/server.py"\n'
            "Restart=no\nTimeoutStopSec=20s\nUMask=0077\n"
            "NoNewPrivileges=true\n\n[Install]\nWantedBy=default.target\n")

def desktop_text():
    return ("[Desktop Entry]\nType=Application\nName=BAM Mixer 0.9.38\n"
            "Comment=Mixer de áudio PipeWire (pool independente)\n"
            f'Exec={BIN}\nTerminal=false\nCategories=AudioVideo;Audio;\n'
            'StartupNotify=true\n')

def shell_text():
    return ("#!/bin/sh\n"
            f'exec /usr/bin/python3 "{APP}/ui/bam_ui.py" "$@"\n')

def atomic_text(path,content,mode=0o600):
    path.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
    tmp=path.with_name('.'+path.name+'.bam-temp')
    if tmp.exists():raise RuntimeError('Arquivo temporário já existe: '+str(tmp))
    try:
        with tmp.open('x',encoding='utf-8') as f:
            os.fchmod(f.fileno(),mode);f.write(content);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)

def wait_service_ready(timeout=6.0):
    """Confirm that the new API socket actually answers; starting systemd is not enough."""
    runtime=Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')
    target=runtime/'bam-mixer-v0938/control.sock'
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
                conn.settimeout(.25)
                conn.connect(str(target))
                conn.sendall(b'{"op":"ping"}\n')
                raw=conn.recv(4096)
                obj=json.loads(raw.split(b'\n',1)[0])
                return bool(obj.get('ok') and str(obj.get('data',{}).get('version','')).startswith('0.9.38') and obj.get('data',{}).get('ready',True))
        except (OSError,ValueError,TypeError,AttributeError):
            time.sleep(.20)
    return False

def apply():
    check()
    if MARKER.exists() or APP.exists() or any(x.exists() for x in (BIN,UNIT,DESKTOP)):
        raise RuntimeError('Instalação v0.9.38 já encontrada; recusei sobrescrever arquivos existentes')
    APP.parent.mkdir(parents=True,exist_ok=True)
    STAGE=Path(tempfile.mkdtemp(prefix='.bam-v0938-stage-',dir=APP.parent))
    try:
        shutil.copytree(BASE/'backend',STAGE/'backend')
        shutil.copytree(BASE/'ui',STAGE/'ui')
        (STAGE/'VERSION').write_text('0.9.38\n',encoding='utf-8')
        APP.parent.mkdir(parents=True,exist_ok=True)
        os.rename(STAGE,APP)
    finally:
        if STAGE.exists():shutil.rmtree(STAGE)
    atomic_text(BIN,shell_text(),0o700)
    atomic_text(UNIT,service_text())
    atomic_text(DESKTOP,desktop_text(),0o644)
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    atomic_text(MARKER,json.dumps({'version':'0.9.38','app':str(APP),'bin':str(BIN),
                                   'unit':str(UNIT),'desktop':str(DESKTOP)})+'\n')
    command('systemctl','--user','daemon-reload')
    print('Arquivos instalados. Iniciando serviço UMA VEZ; sem autostart e sem reinício automático.')
    run=subprocess.run(['systemctl','--user','start','bam-mixer-v0938.service'],text=True,capture_output=True,timeout=25)
    if run.returncode:
        print('Serviço não iniciou:',(run.stderr or run.stdout)[:600])
        print('Diagnóstico: journalctl --user -u bam-mixer-v0938.service -n 80 --no-pager')
        print('Reversão: python3 instalar.py --rollback')
        return 2
    if not wait_service_ready():
        print('BAM: serviço iniciou mas API não respondeu; mantendo autostart desativado.')
        print('Diagnóstico: journalctl --user -u bam-mixer-v0938.service -n 80 --no-pager')
        print('Reversão: python3 instalar.py --rollback')
        return 2
    print('BAM v0.9.38 iniciado; API respondeu. Interface: bam-mixer-v0938')
    return 0

def rollback():
    if not MARKER.exists():raise RuntimeError('Nenhum manifesto de instalação v0.9.38')
    saved=json.loads(MARKER.read_text(encoding='utf-8'))
    if saved.get('version')!='0.9.38' or saved.get('app')!=str(APP):
        raise RuntimeError('Manifesto não reconhecido')
    command('systemctl','--user','disable','--now','bam-mixer-v0938.service',allow_fail=True)
    if command('systemctl','--user','is-active','bam-mixer-v0938.service',allow_fail=True) in ('active','activating','deactivating'):
        raise RuntimeError('O controlador ainda está ativo; não apagarei arquivos em uso. Verifique journalctl ou reinicie a sessão.')
    if (APP/'VERSION').read_text(encoding='utf-8').strip()!='0.9.38':
        raise RuntimeError('Pasta de instalação alterada; não apagar')
    for dest,text in [(BIN,shell_text()),(UNIT,service_text()),(DESKTOP,desktop_text())]:
        if dest.is_symlink() or not dest.is_file() or dest.read_text(encoding='utf-8')!=text:
            raise RuntimeError('Arquivo alterado, não apagar: '+str(dest))
    shutil.rmtree(APP)
    for dest in (BIN,UNIT,DESKTOP):dest.unlink()
    MARKER.unlink()
    command('systemctl','--user','daemon-reload')
    print('Aplicativo e serviço v0.9.38 removidos; pool 8/8 e perfis mantidos.')
    return 0

def main():
    p=argparse.ArgumentParser()
    g=p.add_mutually_exclusive_group(required=True)
    for action in ('check','apply','rollback','enable-login','disable-login'):
        g.add_argument('--'+action,action='store_true')
    x=p.parse_args()
    try:
        if x.check:return 0 if check() else 2
        if x.apply:return apply()
        if x.rollback:return rollback()
        if not MARKER.exists():raise RuntimeError('Instale antes de mudar autostart')
        unit='bam-mixer-v0938.service'
        if x.enable_login:
            raise RuntimeError('Autostart systemd descontinuado. Use: python3 startup/instalar.py --apply (GNOME pós-login +10s)')
        else:
            command('systemctl','--user','disable',unit)
            print('Autostart desabilitado sem interromper o serviço atual')
        return 0
    except (RuntimeError,OSError,ValueError,subprocess.TimeoutExpired) as e:
        print('BAM instalador:',e,file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
