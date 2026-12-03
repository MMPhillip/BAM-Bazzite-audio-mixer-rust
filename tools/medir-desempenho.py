#!/usr/bin/env python3
"""BAM 0.9.38: read-only interval CPU + native mixer module counts.

No audio routing changes, no service restart, no special privileges.
"""
import argparse
import json
import os
import socket
import subprocess
import time
from pathlib import Path

INTERESTING={'gnome-shell','pipewire','pipewire-pulse','wireplumber','parec','pacat',
             'zen','ferdium','firefox-bin','python3'}

def sample():
    result={}
    for item in Path('/proc').iterdir():
        if not item.name.isdigit():continue
        try:
            raw=(item/'stat').read_text(encoding='utf-8')
            head,tail=raw.rsplit(') ',1)
            fields=tail.split()
            ticks=int(fields[11])+int(fields[12])
            name=head.split('(',1)[1]
            pid=int(item.name)
            cmd=(item/'cmdline').read_bytes().replace(b'\0',b' ').decode('utf-8','replace')[:260]
            result[pid]=(ticks,name,cmd)
        except (OSError,ValueError,IndexError):
            continue
    return result

def perf_socket():
    runtime=Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')
    sock=runtime/'bam-mixer-v0938/control.sock'
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
            s.settimeout(2)
            s.connect(str(sock));s.sendall(b'{"op":"performance"}\n')
            raw=s.recv(8192)
            reply=json.loads(raw.split(b'\n')[0])
            if reply.get('ok'):return reply.get('data')
    except (OSError,ValueError,TypeError):pass
    return None

def main():
    parser=argparse.ArgumentParser(description='Coleta de CPU leve, somente leitura')
    parser.add_argument('--seconds',type=float,default=4)
    args=parser.parse_args()
    if not 1 <= args.seconds <=10:parser.error('--seconds exige um número entre 1 e 10')
    print('=== BAM 0.9.38 / MEDIÇÃO SOMENTE LEITURA ===')
    metrics=perf_socket()
    if metrics is None:print('API v0.9.38: não está respondendo')
    else:
        print('Módulos registrados pelo controlador:',metrics['owned_modules'])
        print('Pontes individuais Monitor/Stream:',metrics['active_channel_bridges'])
        print('Canais com fluxos:',', '.join(metrics['active_slots']) or 'nenhum')
        print('Pontes aguardando descarte:',', '.join(metrics['idle_pending']) or 'nenhuma')
    before=sample();start=time.monotonic();time.sleep(args.seconds)
    elapsed=time.monotonic()-start;after=sample();clk=os.sysconf('SC_CLK_TCK')
    rows=[]
    for pid,(ticks,name,cmd) in after.items():
        if pid not in before or before[pid][1]!=name:continue
        desc=cmd.lower()
        if name not in INTERESTING and 'bam-mixer-v0938/' not in desc and 'bam_ui.py' not in desc:continue
        cpu=100.0*(ticks-before[pid][0])/clk/elapsed
        if cpu >= 0.1:
            label='BAM controller' if '/bam-mixer-v0938/backend/server.py' in desc else (
                'BAM UI' if '/bam-mixer-v0938/ui/bam_ui.py' in desc else name)
            rows.append((cpu,pid,label))
    print(f'CPU medida por {elapsed:.2f} segundos; 100% = um núcleo de CPU:')
    for cpu,pid,name in sorted(rows,reverse=True)[:20]:
        print(f'  {cpu:6.1f}%  PID={pid:<7} {name}')
    print('Sem mudanças de serviços, módulos, dispositivos, aplicativos ou volumes.')

if __name__=='__main__':main()
