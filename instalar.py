"""Instalador por usuário para o BAM Mixer."""
import argparse
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
DATA = HOME/'.local/share'
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME') or HOME/'.config')
STATE = Path(os.environ.get('XDG_STATE_HOME') or HOME/'.local/state')/'bam-installer'
APP = DATA/'bam-mixer-v0938'
ID = 'io.github.bam.AudioMixer.v0938'
SERVICE = 'bam-mixer-v0938.service'
UNIT = CONFIG/'systemd/user'/SERVICE
DESKTOP = DATA/'applications'/(ID+'.desktop')
ICON = DATA/'icons/hicolor/512x512/apps'/(ID+'.png')
LAUNCH = HOME/'.local/bin/bam-mixer'
VERSION = '0.9.39'
SOCK = Path(os.environ.get('XDG_RUNTIME_DIR') or '/run/user/'+str(os.getuid()))/'bam-mixer-v0938/control.sock'
SINKS = {'bam_'+slot for slot in ('browser','music','game','system','aux_1','aux_2','aux_3','aux_4','chat','stream_master_v1')}
UNIT_TEXT = """[Unit]
Description=BAM Mixer — controlador de áudio
After=pipewire-pulse.service wireplumber.service
Wants=pipewire-pulse.service wireplumber.service
StartLimitIntervalSec=90
StartLimitBurst=4

[Service]
Type=simple
ExecStart=/usr/bin/python3 -B "%h/.local/share/bam-mixer-v0938/backend/server.py"
Restart=on-failure
RestartSec=4
TimeoutStopSec=30

[Install]
WantedBy=default.target
"""
SCRIPT = """#!/usr/bin/env bash
set -eu
systemctl --user start bam-mixer-v0938.service
exec /usr/bin/python3 -B "$HOME/.local/share/bam-mixer-v0938/ui/bam_ui.py" "$@"
"""
def desktop_text():
    path=str(LAUNCH).replace('%','%%')
    for char in ('\\','"','$','`'):
        path=path.replace(char,'\\'+char)
    return f"""[Desktop Entry]
Type=Application
Name=BAM Mixer
Comment=Misturador de áudio para monitor e transmissão
Exec="{path}"
Icon={ID}
Terminal=false
Categories=AudioVideo;Audio;Mixer;
Keywords=BAM;PipeWire;Volume;Monitor;Stream;
StartupWMClass={ID}
StartupNotify=true
"""

def ctl(*args,check=True):
    return subprocess.run(['systemctl','--user',*args],check=check,capture_output=True,text=True,timeout=45)

def exists(path):
    return path.exists() or path.is_symlink()

def verify():
    expected={'VERSION.txt','bam.png'}
    expected.update(str(p.relative_to(ROOT)) for folder in ('backend','ui')
                    for p in (ROOT/folder).glob('*.py'))
    for line in (ROOT/'SHA256SUMS').read_text().splitlines():
        digest,name=line.split('  ',1)
        if name not in expected:
            raise RuntimeError('Arquivo inesperado ou repetido no manifesto: '+name)
        expected.remove(name)
        path=ROOT/name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise RuntimeError('Arquivo alterado: '+name)
    if expected:
        raise RuntimeError('Arquivos fora do manifesto: '+', '.join(sorted(expected)))
    for path in [*ROOT.glob('backend/*.py'), *ROOT.glob('ui/*.py')]:
        compile(path.read_bytes(),str(path),'exec')
    if (ROOT/'VERSION.txt').read_text().strip()!=VERSION:
        raise RuntimeError('Versão do pacote inválida.')

def preflight():
    verify()
    if not os.getuid():
        raise RuntimeError('Use seu usuário normal, sem sudo.')
    for binary in ('pactl','systemctl'):
        if not shutil.which(binary):
            raise RuntimeError('Comando ausente: '+binary)
    if not (shutil.which('parec') or shutil.which('pacat')):
        raise RuntimeError('Instale parec ou pacat para os medidores.')
    import gi
    gi.require_version('Gtk','4.0')
    gi.require_version('Gdk','4.0')
    from gi.repository import Gtk, Gdk, Gio
    import cairo
    sys.path.insert(0,str(ROOT/'ui'))
    import visual, bam_ui
    if not Gdk.Display.get_default():
        raise RuntimeError('Execute dentro da sessão gráfica do GNOME.')
    provider=Gtk.CssProvider()
    errors=[]
    def parse_error(_,section,error):
        if 'warning' not in str(error.domain).lower():
            errors.append(str(error))
    provider.connect('parsing-error',parse_error)
    for name in visual.THEMES:
        data=visual.normalize(dict(selected=name,colors={'demo':'#FF6600'}))
        provider.load_from_data(visual.stylesheet(data).encode())
    if errors:
        raise RuntimeError('Estilo GTK incompatível: '+errors[0])
    Gtk.ColorButton.new_with_rgba(Gdk.RGBA())
    visual.index_apps(Gio.AppInfo.get_all())
    bam_ui.start_gui(validate_only=True)
    subprocess.run(['pactl','info'],check=True,timeout=6,stdout=subprocess.DEVNULL)
    if APP.is_symlink() or (APP.exists() and not (APP/'backend/core.py').is_file()):
        raise RuntimeError('Diretório de destino desconhecido: '+str(APP))
    if APP.exists() and (APP/'VERSION').read_text().strip() not in ('0.9.38.25','0.9.38.26','0.9.38.27','0.9.38.28','0.9.38.29','0.9.38.30','0.9.38.31',VERSION):
        raise RuntimeError('A migração foi preparada para as versões 0.9.38.25 a 0.9.38.31.')
    if exists(LAUNCH) and 'bam' not in LAUNCH.read_text(errors='replace').lower():
        raise RuntimeError('Comando de outro aplicativo em '+str(LAUNCH))
    if APP in ROOT.parents or APP==ROOT:
        raise RuntimeError('Extraia o pacote em Downloads antes de instalar.')
    for proc in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            if proc.stat().st_uid==os.getuid() and any(arg.rsplit(b'/',1)[-1]==b'bam_ui.py' for arg in proc.read_bytes().split(b'\0')):
                raise RuntimeError('Feche a janela do BAM antes da instalação.')
        except OSError:
            pass

def old_files():
    # Only exact legacy BAM shortcuts and previous incremental backup folders.
    for path in (DATA/'applications').glob('*.desktop'):
        if path==DESKTOP or path.is_symlink() or not path.is_file():
            continue
        text=path.read_text(errors='replace')
        if any(line.startswith('Exec=') and ('bam-mixer-v0938/' in line or
               '/.local/bin/bam-mixer' in line) for line in text.splitlines()) and 'BAM' in text.upper():
            yield path
    for path in DATA.glob('bam-v0938-backup-*'):
        if path.is_dir() and not path.is_symlink() and (path/'backend/core.py').is_file() and (path/'VERSION').is_file():
            yield path

def healthy():
    deadline=time.monotonic()+30
    msg='Aguardando serviço'
    while time.monotonic()<deadline:
        try:
            with socket.socket(socket.AF_UNIX) as conn:
                conn.settimeout(3)
                conn.connect(str(SOCK))
                conn.sendall(b'{"op":"ping"}\n')
                reply=json.loads(conn.makefile('rb').readline())
            if reply.get('data',{}).get('version')!=VERSION:
                raise ValueError('API com versão divergente')
            sinks=json.loads(subprocess.check_output(['pactl','-f','json','list','sinks'],timeout=4))
            missing=SINKS-{row['name'] for row in sinks}
            if missing:
                raise ValueError('Ausentes: '+str(sorted(missing)))
            ctl('is-active','--quiet',SERVICE)
            return
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            msg=str(exc)
            time.sleep(.4)
    raise RuntimeError(msg)

def move(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.move(str(src),str(dst))

def restore(folder,meta):
    ctl('stop',SERVICE,check=False)
    ctl('disable',SERVICE,check=False)
    for entry in reversed(meta['files']):
        dst=Path(entry['path'])
        saved=folder/'previous'/entry['key']
        if entry['old'] and not exists(saved):
            continue
        if exists(dst):
            move(dst,folder/'replaced'/str(uuid.uuid4()))
        if entry['old']:
            move(saved,dst)
    ctl('daemon-reload')
    if meta['enabled']:
        ctl('enable',SERVICE)
    if meta['active']:
        ctl('start',SERVICE)
    (folder/'restored').touch()

def vlc_entries():
    modes=[]
    if shutil.which('vlc'):
        modes.append('native')
    if shutil.which('flatpak'):
        try:
            if subprocess.run(['flatpak','info','org.videolan.VLC'],capture_output=True,timeout=5).returncode==0:
                modes.append('flatpak')
        except (OSError,subprocess.TimeoutExpired):
            print('Não foi possível verificar o VLC Flatpak.')
    for mode in modes:
        label='VLC via BAM'
        if len(modes)>1:
            label+=' (Flatpak)' if mode=='flatpak' else ' (nativo)'
        icon='org.videolan.VLC' if mode=='flatpak' else 'vlc'
        path=str(APP/'backend/vlc_direct.py').replace('%','%%')
        for char in (chr(92),'"','$',chr(96)):
            path=path.replace(char,chr(92)+char)
        yield mode,f"""[Desktop Entry]
Type=Application
Name={label}
Exec=/usr/bin/python3 -B "{path}" {mode}
Icon={icon}
Terminal=false
Categories=AudioVideo;Player;
"""

def install():
    preflight()
    DATA.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-'),dir=STATE))
    meta={'files':[],'enabled':ctl('is-enabled',SERVICE,check=False).returncode==0,
          'active':ctl('is-active',SERVICE,check=False).returncode==0}
    def write_meta():
        (folder/'restore.json').write_text(json.dumps(meta,indent=2))
    with tempfile.TemporaryDirectory(dir=DATA,prefix='.bam-stage-') as tmp:
        stage=Path(tmp)
        for row in (ROOT/'SHA256SUMS').read_text().splitlines():
            _,relative=row.split('  ',1)
            output=stage/'app'/('VERSION' if relative=='VERSION.txt' else relative)
            output.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(ROOT/relative,output)
        for name in ('plugins','presets'):
            source=APP/name
            if source.is_dir() and not source.is_symlink():
                shutil.copytree(source,stage/'app'/name,symlinks=True,
                                ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        (stage/'unit').write_text(UNIT_TEXT)
        (stage/'desktop').write_text(desktop_text())
        (stage/'launch').write_text(SCRIPT)
        (stage/'launch').chmod(0o755)
        shutil.copyfile(ROOT/'bam.png',stage/'icon')
        changes=[(APP,'app'),(UNIT,'unit'),(LAUNCH,'launch'),(ICON,'icon'),(DESKTOP,'desktop')]
        for mode,entry in vlc_entries():
            key='vlc-'+mode
            dest=DATA/'applications'/(ID+'.'+key+'.desktop')
            if exists(dest) and (dest.is_symlink() or 'vlc_direct.py' not in dest.read_text(errors='replace')):
                raise RuntimeError('Atalho desconhecido: '+str(dest))
            (stage/key).write_text(entry)
            changes.append((dest,key))
        destinations={dst for dst,_ in changes}
        changes.extend((path,'legacy-'+str(i)) for i,path in enumerate(old_files()) if path not in destinations)
        for dst,key in changes:
            print('Atualizar' if (stage/key).exists() else 'Arquivar',dst,flush=True)
        print('Recuperação:',folder,flush=True)
        write_meta()
        try:
            if meta['active']:
                ctl('stop',SERVICE)
            for dst,key in changes:
                old=exists(dst)
                meta['files'].append(dict(path=str(dst),key=key,old=old))
                write_meta()
                if old:
                    move(dst,folder/'previous'/key)
                if (stage/key).exists():
                    move(stage/key,dst)
            ctl('daemon-reload')
            ctl('enable','--now',SERVICE)
            healthy()
        except BaseException:
            print('Falha na instalação. Restaurando a versão anterior.',flush=True)
            restore(folder,meta)
            raise
    (STATE/'latest').write_text(folder.name)
    print('BAM '+VERSION+' instalado. API ativa, nove canais e Stream Master presentes.')

def main():
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--verificar',action='store_true')
    mode.add_argument('--restaurar',action='store_true')
    args=parser.parse_args()
    if os.getuid()==0:
        raise RuntimeError('Execute sem sudo.')
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (STATE/'lock').open('w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.verificar:
            preflight()
            print('Pré-requisitos atendidos. Itens antigos para arquivar:',*old_files(),sep='\n')
        elif args.restaurar:
            folder=STATE/(STATE/'latest').read_text().strip()
            if folder.resolve().parent!=STATE.resolve() or (folder/'restored').exists():
                raise RuntimeError('Backup indisponível ou já restaurado.')
            restore(folder,json.loads((folder/'restore.json').read_text()))
            print('Instalação anterior restaurada.')
        else:
            install()
    for cmd,folder in [('update-desktop-database',DATA/'applications'),('gtk-update-icon-cache',DATA/'icons/hicolor')]:
        if not args.verificar and shutil.which(cmd) and folder.is_dir():
            subprocess.run([cmd,*(['-f','-t'] if cmd.startswith('gtk') else []),str(folder)],check=False)

if __name__=='__main__':
    try:
        main()
    except Exception as exc:
        print('BAM:',exc,getattr(exc,'stderr','') or '',file=sys.stderr)
        sys.exit(1)
