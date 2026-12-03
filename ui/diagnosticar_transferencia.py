#!/usr/bin/env python3
"""Read-only BAM transfer check: config, Pulse stream identities & actual sinks."""
import json
import subprocess
import sys
from pathlib import Path

# Both modules are used read-only. No command can move audio or change gain.
import bam_transport as transport


def pulse_list(what):
    p = subprocess.run(['pactl', '-f', 'json', 'list', what],
                       capture_output=True,text=True,timeout=7,check=True)
    result = json.loads(p.stdout)
    if not isinstance(result,list):
        raise ValueError('Resposta inesperada do pactl')
    return result


def audit(member):
    if not member:
        raise ValueError('Informe o identificador do aplicativo a auditar')
    status=transport.snapshot()
    discovery=transport.discover()
    sinks=pulse_list('sinks')
    inputs=pulse_list('sink-inputs')
    by_index={int(s['index']):str(s.get('name')) for s in sinks
              if isinstance(s,dict) and type(s.get('index')) is int}
    outputs=status.get('channels',[])
    print('BAM: diagnóstico somente de leitura\n')
    print('Serviço:',status.get('service'),'| Perfil:',member)
    expected=None
    for ch in outputs:
        apps=ch.get('apps') or []
        if member in apps:
            expected=ch
            break
    if not expected:
        print('O aplicativo não está associado a nenhum canal nessa configuração.')
    else:
        print('Canal configurado:',expected.get('name'),'(',expected.get('app'),')')
        print('Roteamento habilitado:', bool(expected.get('enabled', True)))
        if not expected.get('enabled', True):
            print('AÇÃO: Este canal está DESATIVADO; ative-o antes de esperar áudio.')
        print('Saída esperada:',expected.get('sink_name'))
        print('Fluxos roteados nesse canal:',expected.get('routed_streams'), '/', expected.get('observed_streams'))
    candidates=[]
    for stream in inputs:
        if not isinstance(stream,dict) or stream.get('owner_module') is not None:
            continue
        props=stream.get('properties') or {}
        hints=[str(props.get(field) or '').lower() for field in (
            'application.id','application.process.binary','application.name')]
        if member in ' '.join(hints) or any(member in hint for hint in hints):
            candidates.append(stream)
    if not candidates:
        print('Nenhum fluxo ativo correspondente ao aplicativo. Inicie áudio e execute novamente.')
    for src in candidates:
        props=src.get('properties') or {}
        dest=by_index.get(src.get('sink'),'desconhecida')
        print('\nFluxo:',src.get('index'))
        for key in ('application.id','application.process.binary','application.name'):
            print(' ',key,':',props.get(key,'(vazio)'))
        print('  Saída REAL:',dest)
        print('  Confere com novo canal:', bool(expected and dest == expected.get('sink_name')))
    if member in discovery:
        print('\nDescoberta BAM:', {k:discovery[member].get(k)
                                   for k in ('active_audio','streams','destinations')})
    return 0


if __name__=='__main__':
    try:
        raise SystemExit(audit(sys.argv[1] if len(sys.argv)>1 else None))
    except (OSError,subprocess.TimeoutExpired,subprocess.CalledProcessError,
            ValueError,KeyError,transport.BAMError) as error:
        print('Não foi possível auditar a rota:',error,file=sys.stderr)
        raise SystemExit(1)
