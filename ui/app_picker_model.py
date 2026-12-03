"""Deterministic searchable BAM app catalog for the original GTK picker.

Read-only: never changes app ownership, channel routes or audio volumes.
"""
from collections.abc import Mapping


def normalized_query(text):
    if not isinstance(text, str):
        return ''
    return ' '.join(text.casefold().strip().split())[:120]


def candidate_rows(discovered, channels, destination, query=''):
    """Return display-ready (app, label, activity, former_channel) entries.

    New running apps and previously known closed apps use one selector, with
    stable ownership so user-defined channel names remain independent of apps.
    A member already assigned to the destination is not a transfer candidate.
    """
    if not isinstance(discovered, Mapping) or not isinstance(channels, Mapping):
        return ()
    owned={}
    for channel_id, entry in channels.items():
        if not isinstance(entry, Mapping):
            continue
        apps=entry.get('apps')
        if not isinstance(apps, (list,tuple)):
            apps=[entry.get('app')]
        for app in apps:
            if isinstance(app,str):
                owned[app]=channel_id
    query=normalized_query(query)
    rows=[]
    for app, data in discovered.items():
        if not isinstance(app,str) or not isinstance(data,Mapping):
            continue
        if owned.get(app)==destination:
            continue
        name=str(data.get('label') or app)[:100]
        if query and query not in normalized_query(app+' '+name):
            continue
        state=('Reproduzindo áudio' if data.get('active_audio') is True
               else 'Aberto' if data.get('running') is True else 'Salvo (fechado)')
        origin=owned.get(app)
        origin_name=''
        if origin in channels:
            origin_name=str(channels[origin].get('name') or origin)[:100]
        rows.append((app,name,state,origin_name))
    rows.sort(key=lambda row:(0 if row[2]=='Reproduzindo áudio' else
                              1 if row[2]=='Aberto' else 2,
                              row[1].casefold(),row[0]))
    return tuple(rows[:128])
