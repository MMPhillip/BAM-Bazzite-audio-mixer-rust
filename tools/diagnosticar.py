#!/usr/bin/env python3
"""BAM v0.9.38 read-only system status."""
import sys, subprocess, json, os
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'backend'))
import core

def call(*args):
    r=subprocess.run(args,capture_output=True,text=True,errors='replace',timeout=5)
    return r.stdout.strip() if r.returncode==0 else '(indisponível) '+r.stderr.strip()[:100]
print('BAM v0.9.38 — diagnóstico somente leitura')
print('Controlador:',call('systemctl','--user','is-active','bam-mixer-v0938.service'))
print('Autostart:',call('systemctl','--user','is-enabled','bam-mixer-v0938.service'))
print('Dispositivo padrão:',call('pactl','get-default-sink'))
raw=call('pactl','list','short','sinks')
found={ln.split()[1] for ln in raw.splitlines() if len(ln.split())>1}
for n in core.POOL.values():print(n,'OK' if n in found else 'AUSENTE')
for n in core.BUSES:print(n,'PRESENTE' if n in found else 'não criado')
print('Serviços BAM antigos ativos:',', '.join(core.inactive_legacy()) or 'nenhum')
print('Consumo real:')
print(call('free','-h'))
print('Não modifica serviços, módulos, volumes nem rotas.')
