#!/usr/bin/env python3
"""Inspecionar e selecionar a saída Monitor do BAM sem hardware codificado.

O modo --status/--list é SOMENTE LEITURA. --auto e --set mudam
APENAS as pontes Monitor através da API local do BAM (nunca o default do GNOME).
"""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

RUNTIME = Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}') / 'bam-mixer-v0938' / 'control.sock'


def sinks():
    try:
        p = subprocess.run(['pactl','-f','json','list','sinks'],capture_output=True,text=True,timeout=6,check=True)
        arr = json.loads(p.stdout)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired,ValueError) as exc:
        raise RuntimeError('Não foi possível listar as saídas do PipeWire: '+str(exc)) from exc
    out=[]
    for item in arr:
        if not isinstance(item,dict) or not isinstance(item.get('name'),str):continue
        name=item['name']
        if name.startswith(('bam_','bam-')):continue
        props=item.get('properties') or {}
        if not isinstance(props,dict):props={}
        desc=props.get('device.description') or props.get('node.description') or item.get('description') or name
        out.append({'name':name,'description':str(desc),'index':item.get('index'),'mute':item.get('mute')})
    return out


def api(op, **args):
    request={'op':op,**args}
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(str(RUNTIME))
            s.sendall((json.dumps(request,ensure_ascii=False)+'\n').encode())
            data=bytearray()
            while b'\n' not in data and len(data)<32768:
                packet=s.recv(4096)
                if not packet:break
                data.extend(packet)
        result=json.loads(data.split(b'\n',1)[0])
    except (OSError,ValueError,IndexError) as exc:
        raise RuntimeError('API BAM indisponível. Consulte: journalctl --user -u bam-mixer-v0938.service -n 50 --no-pager -l | '+str(exc)) from exc
    if not isinstance(result,dict) or not result.get('ok'):
        raise RuntimeError('API recusou: '+str(result.get('error') if isinstance(result,dict) else result))
    return result.get('data') or {}


def main():
    p=argparse.ArgumentParser(description='BAM: seleção física Monitor via PipeWire, sem IDs fixos')
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--list',action='store_true',help='Saídas disponíveis, sem alterações')
    group.add_argument('--status',action='store_true',help='Saídas e destino do BAM, sem alterações')
    group.add_argument('--auto',action='store_true',help='Monitor acompanha saída padrão atual do GNOME')
    group.add_argument('--set',metavar='SINK',help='Selecionar a saída indicada pela lista')
    a=p.parse_args()
    try:
        outputs=sinks()
        if a.list or a.status:
            print('SAÍDAS DISPONÍVEIS (ao vivo):')
            for x in outputs: print(' ',x['description'],'|',x['name'],'| índice:',x['index'])
            if a.status:
                info=api('master_status')
                print('MONITOR BAM:', info.get('name') or '(nenhuma saída ativa)')
                print('MODO:',info.get('mode'),'| Pronto:',info.get('ready'))
                print('PREFERÊNCIA:', info.get('preferred_name') or 'Automático / não definida')
                print('ALTERNATIVA TEMPORÁRIA:',info.get('fallback_active'))
                if not info.get('ready'):
                    print('ATENÇÃO: BAM não tem um destino Monitor validado. Selecione --auto ou --set.')
            return 0
        target='auto' if a.auto else a.set
        if target != 'auto' and target not in {o['name'] for o in outputs}:
            raise RuntimeError('Saída não existe. Use --list e copie o identificador completo.')
        data=api('monitor_output',name=target)
        print('MONITOR BAM atualizado:', data.get('name'), '| modo:',data.get('mode'))
        print('O dispositivo padrão do GNOME não foi alterado.')
        return 0
    except (RuntimeError,TypeError,KeyError) as exc:
        print('BAM:',exc,file=sys.stderr)
        return 2
if __name__=='__main__':sys.exit(main())
