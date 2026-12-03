#!/usr/bin/env python3
"""Relatório somente leitura: onde os apps estão e para onde pontes Monitor vão."""
import json
import subprocess
import sys
import shlex

def cmd(*args):
    r=subprocess.run(['pactl',*args],capture_output=True,text=True,timeout=7,errors='replace')
    if r.returncode:raise RuntimeError((r.stderr or r.stdout)[:320])
    return r.stdout

def main():
    sinks=json.loads(cmd('-f','json','list','sinks'))
    streams=json.loads(cmd('-f','json','list','sink-inputs'))
    names={s.get('index'):s.get('name') for s in sinks}
    print('=== PADRÃO ==='); print(cmd('get-default-sink').strip())
    print('=== SAÍDAS ===')
    for s in sinks:
        print(f"  {s.get('index')} {s.get('name')} mute={s.get('mute')} state={s.get('state')}")
    print('=== FLUXOS / ROTAS ===')
    for item in streams:
        props=item.get('properties') or {}
        app=props.get('application.name') or props.get('application.process.binary') or '?'
        vols=item.get('volume') or {}
        volume=','.join(str(v.get('value_percent')) for v in vols.values() if isinstance(v,dict))
        print(f"  {item.get('index')} {app!r} -> {names.get(item.get('sink'),item.get('sink'))} module={item.get('owner_module')} mute={item.get('mute')} gain={volume}")
    print('=== PONTES BAM ===')
    for line in cmd('list','short','modules').splitlines():
        parts=line.split('\t',2)
        if len(parts)<3:continue
        mid,kind,argstr=parts
        if kind!='module-loopback' or 'bam_' not in argstr:continue
        try:props=dict(part.split('=',1) for part in shlex.split(argstr) if '=' in part)
        except ValueError:props={}
        print(f"  modulo={mid} origem={props.get('source','?')} destino={props.get('sink','?')}")
    print('=== FIM: nenhum dispositivo foi modificado ===')
    return 0
if __name__=='__main__':
    try:sys.exit(main())
    except (RuntimeError,OSError,ValueError,TypeError,KeyError) as exc:
        print('Diagnóstico não concluído:',exc,file=sys.stderr);sys.exit(2)
