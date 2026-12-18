"""Request the assigned sink before VLC creates its first playback stream."""
import os
import subprocess as sp
import sys
import core

VLC_ID='org.videolan.VLC'
def output(cfg):
    owners=core.manager.member_owners(cfg)
    candidates={owners[k] for k in ('vlc','org.videolan.vlc','vlc-bin') if k in owners}
    if len(candidates)!=1:
        return None
    profile=cfg['channels'][candidates.pop()]
    if profile.get('enabled',True):
        return core.POOL.get(profile.get('slot'))

def ready_sink():
    try:
        sink=output(core.manager.load_config())
        if not sink:
            return None
        def query(*args):
            return sp.check_output(args,text=True,timeout=2,stderr=sp.DEVNULL)
        if query('systemctl','--user','is-active','bam-mixer-v0938.service').strip()!='active':
            return None
        modules=query('pactl','list','short','modules')
        paths=[line.split() for line in modules.splitlines()
               if 'module-loopback' in line.split() and 'source='+sink+'.monitor' in line.split()]
        if any('sink='+core.MASTER_STR in p for p in paths) and any(
                any(x.startswith('sink=') and not x.startswith('sink=bam_') for x in p) for p in paths):
            return sink
    except (ValueError,KeyError,TypeError,AttributeError,OSError,sp.SubprocessError,RuntimeError) as exc:
        print('BAM: rota indisponível',exc,file=sys.stderr)
    return None

def launch_cmd(mode,sink,files):
    env=os.environ.copy()
    if mode=='flatpak':
        cmd=['flatpak','run']+(['--env=PULSE_SINK='+sink] if sink else [])+[VLC_ID]
    else:
        cmd=['vlc']
        if sink:env['PULSE_SINK']=sink
    return cmd+list(files),env

if __name__=='__main__':
    mode=sys.argv[1]
    sink=ready_sink()
    print('BAM VLC:',mode,sink or 'saída normal',flush=True)
    cmd,env=launch_cmd(mode,sink,sys.argv[2:])
    os.execvpe(cmd[0],cmd,env)
