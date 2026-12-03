#!/usr/bin/env python3
"""Read-only check of the BAM Stream Master Pulse/PipeWire capture source.

Does not create modules, move streams, set volumes, or change OBS configuration.
"""
import json
import subprocess
import sys

SINK = 'bam_stream_master_v1'
SOURCE = SINK + '.monitor'

def read_list(kind):
    try:
        out=subprocess.run(['pactl','-f','json','list',kind],check=True,
                           capture_output=True,text=True,errors='replace',timeout=6)
        data=json.loads(out.stdout)
    except (OSError,ValueError,subprocess.TimeoutExpired,subprocess.CalledProcessError) as exc:
        raise RuntimeError('Consulta PipeWire falhou ('+kind+'): '+str(exc)) from exc
    if not isinstance(data,list):raise RuntimeError('Formato inesperado: '+kind)
    return [r for r in data if isinstance(r,dict)]

def check(sinks,sources,inputs,outputs):
    sink=next((x for x in sinks if x.get('name')==SINK),None)
    if not sink:
        return {'sink':False,'source':False,'bridge_count':0,'consumer_count':0,'consumers':[]}
    src=next((x for x in sources if x.get('name')==SOURCE),None)
    idx=sink.get('index')
    source_ok=(src is not None and
               str(src.get('monitor_of_sink')) in (str(idx),SINK,'4294967295','-1','None') and
               src.get('monitor_of_sink_name') in (None,SINK))
    bridge_count=sum(x.get('sink')==idx and x.get('owner_module') is not None for x in inputs)
    source_index=src.get('index') if src else None
    consumers=[]
    for x in outputs:
        if source_index is not None and x.get('source')==source_index:
            prop=x.get('properties') or {}
            consumers.append(str(prop.get('application.name') or prop.get('application.process.binary') or 'Cliente Pulse'))
    return {'sink':True,'source':source_ok,'bridge_count':bridge_count,
            'consumer_count':len(consumers),'consumers':consumers}

def main():
    try:
        result=check(read_list('sinks'),read_list('sources'),
                     read_list('sink-inputs'),read_list('source-outputs'))
    except RuntimeError as exc:
        print('ERRO:',exc,file=sys.stderr);return 2
    print('BAM Stream para OBS — diagnóstico de leitura')
    print('Sink:', SINK, '[OK]' if result['sink'] else '[AUSENTE]')
    print('Fonte OBS:',SOURCE,'[OK]' if result['source'] else '[NÃO CONFIRMADA]')
    print('Pontes com áudio encaminhado ao Stream:',result['bridge_count'])
    print('Clientes Pulse visíveis capturando a fonte:',result['consumer_count'])
    for item in result['consumers']:print('  -',item)
    print('Observação: a falta de um cliente Pulse não prova que OBS não esteja capturando via outra API.')
    print('Nenhum volume, módulo ou configuração foi modificado.')
    return 0 if result['sink'] and result['source'] else 1

if __name__=='__main__':sys.exit(main())
