"""BAM 0.9.38 — independent PipeWire pool controller.

Owns v0938 bus sinks and bridge loopbacks. Persistent pool sinks normally
come from pipewire-pulse.conf.d; recover absent endpoints only, never unload them.
No G435 hardcoding, no default-sink writes, no automatic restart loop.
"""
from __future__ import annotations
import json, os, re, shlex, subprocess, threading, tempfile, time
from pathlib import Path
import manager
import plugins
from contextlib import contextmanager

VERSION = '0.9.39'
SLOTS = manager.POOL_SLOTS
POOL = {slot:'bam_'+slot for slot in SLOTS}
MIX_MON = 'bam_monitor_mix_v0938'
MIX_STR = 'bam_stream_mix_v0938'
MASTER_STR = 'bam_stream_master_v1'
BUSES = (MASTER_STR,)  # only OBS export sink; no cascaded monitor/stream mix buses
LEGACY_BUSES = (MIX_MON, MIX_STR)
OWNER = 'bam-v0938-native-bridge-controller'
LATENCY = '40'
IDLE_BRIDGE_GRACE = 45.0  # once idle, keep bridges briefly to avoid re-creation churn
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'bam-mixer-v0938'
STATE = Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}')/'bam-mixer-v0938'
CONF = CONFIG/'audio.json'
LEGACY = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'bam-rust'/'channels.json'
PREVIOUS_CONFIG = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'bam-mixer-v0937'
APP_CONF = CONFIG/'channels.json'
OLD_SERVICES = ('bam-mixer-v0937.service','bam-audio.service','bam-rust-bridge-keeper.service','bam-rust-channel-manager.service',
                'bam-rust-control-api.service','bam-rust-default-audio.service','bam-rust-native-daemon.service',
                'bam-rust-native-restore.service','bam-rust-stream-master-restore.service',
                'bam-rust-vlc-router.service','bam-mixer-boot-recovery.service')
OLD_TIMERS = ('bam-rust-native-restore-retry.timer','bam-rust-stream-master-restore.timer')
LOCK = threading.RLock()
manager.CONFIG_DIR = CONFIG
manager.CONFIG_PATH = APP_CONF
manager.KNOWN_PATH = CONFIG/'known-apps.json'
manager.STATE_DIR = CONFIG/'state'

class AudioError(RuntimeError):pass

def pactl(*args,timeout=3):
    cmd=['pactl',*(str(x) for x in args)]
    try:
        r=subprocess.run(cmd,capture_output=True,text=True,errors='replace',timeout=timeout)
    except (OSError,subprocess.TimeoutExpired) as e:
        raise AudioError('PipeWire indisponível: '+str(e)) from e
    if r.returncode:
        raise AudioError((r.stderr or r.stdout or 'pactl falhou').strip()[:350])
    return r.stdout.strip()

def json_list(kind):
    value=json.loads(pactl('-f','json','list',kind,timeout=5))
    if not isinstance(value,list):raise AudioError('Lista PipeWire inválida: '+kind)
    return value

def sink_names():
    return {s.get('name'):s['index'] for s in json_list('sinks')
            if isinstance(s,dict) and isinstance(s.get('name'),str) and type(s.get('index')) is int}

def eligible_outputs():
    """Enumerate live PipeWire outputs; never require a device vendor or bus.

    Leave the BAM-created pool and buses out of the Monitor destination list.
    Other user-selected sinks (USB, BT, HDMI, network or virtual) are valid.
    """
    excluded = set(POOL.values()) | set(BUSES)
    return {name for name in sink_names()
            if name not in excluded and not name.startswith(('bam_', 'bam-'))}

def output_inventory():
    """Live descriptive list of selectable destinations (vendor and bus agnostic)."""
    valid = eligible_outputs()
    items = []
    for sink in json_list('sinks'):
        name = sink.get('name')
        if name not in valid:
            continue
        props = sink.get('properties') or {}
        if not isinstance(props, dict):
            props = {}
        description = (props.get('device.description') or
                       props.get('node.description') or sink.get('description') or name)
        if not isinstance(description, str) or not description.strip():
            description = name
        items.append({'name':name,'description':description.strip()[:160]})
    return sorted(items, key=lambda item: (item['description'].casefold(),item['name']))


def resolve_monitor_output(preference, available=None, system_default=None):
    """Never resolve a saved sink name unless it still exists.

    Automatic mode follows the present default; manual mode is honored while
    plugged in. If the selected device disappears, fall back temporarily without
    overwriting the user's preferred manual device.
    """
    available = eligible_outputs() if available is None else set(available)
    if system_default is None:
        try:
            system_default = pactl('get-default-sink')
        except AudioError:
            system_default = None  # a sound card may appear only after login
    if preference not in (None, 'auto') and preference in available:
        return preference
    if system_default in available:
        return system_default
    return sorted(available)[0] if available else None

# Compatibility alias for older controller call sites.
def physical():
    return eligible_outputs()

def ensure_pool(present=None):
    """Validate all nine sinks; recover only genuinely absent endpoints.

    Never unload a pool sink, never duplicate one whose module already exists.
    The permanent PipeWire configuration remains the normal boot provider.
    """
    present = sink_names() if present is None else present
    required = set(POOL.values())
    if required <= set(present):
        return present
    # Give existing cold-login modules time to publish their sink.
    time.sleep(.15)
    present = sink_names()
    for name in sorted(required - set(present)):
        declared = any(mod['name'] == 'module-null-sink' and
                       (parse_args(mod['args']) or {}).get('sink_name') == name
                       for mod in module_table().values())
        if not declared and name not in sink_names():
            pactl('load-module', 'module-null-sink', 'sink_name='+name,
                  'sink_properties=device.description='+name.upper())
            print('BAM: endpoint ausente recuperado: '+name, flush=True)
    deadline = time.monotonic()+1.0
    while True:
        present = sink_names()
        missing = required - set(present)
        if not missing:
            return present
        if time.monotonic() >= deadline:
            raise AudioError('Pool PipeWire incompleto ('+str(len(required)-len(missing))+
                             '/'+str(len(required))+'): '+', '.join(sorted(missing)))
        time.sleep(.08)

def unit_state(unit):
    p=subprocess.run(['systemctl','--user','is-active',unit],capture_output=True,text=True,timeout=3)
    return p.stdout.strip() if p.returncode==0 else 'inactive'

def inactive_legacy():
    running=[s for s in OLD_SERVICES if unit_state(s) in ('active','activating','reloading')]
    timers=[s for s in OLD_TIMERS if unit_state(s) in ('active','activating')]
    return running+timers

def module_table():
    rows={}
    for line in pactl('list','short','modules').splitlines():
        bits=line.split('\t',2)
        if len(bits)<3:bits=line.split(None,2)
        if len(bits)>=2 and bits[0].isdigit():
            rows[int(bits[0])]={'name':bits[1],'args':bits[2] if len(bits)>2 else ''}
    return rows

def parse_args(raw):
    result={}
    try:
        for entry in shlex.split(raw):
            if '=' not in entry:return None
            k,v=entry.split('=',1)
            if not k or k in result:return None
            result[k]=v
    except ValueError:return None
    return result

def expected(kind, name, sink=None):
    if kind=='null':
        return ('module-null-sink',{'sink_name':name,
              'sink_properties':'device.description='+('BAM_Stream_Master' if name==MASTER_STR else name.upper())})
    if kind=='loop':
        return ('module-loopback',{'source':name+'.monitor','sink':sink,
                'latency_msec':LATENCY,'source_dont_move':'true','sink_dont_move':'true' if sink==MASTER_STR else 'false'})
    raise ValueError('kind inválido')

def retarget(spec, destination):
    # Pulse keeps original module arguments after moving the live sink input.
    # Remember both so identity checks never accept arbitrary source/sink pairs.
    initial=spec[2] if len(spec)==3 else spec[1]
    return (spec[0],dict(spec[1],sink=destination),initial)

def matches(mod, spec):
    if mod is None:return False
    obj=parse_args(mod['args'])
    return mod['name']==spec[0] and obj is not None and all(obj.get(k)==v for k,v in spec[-1].items())

def state_path():return STATE/'owned.json'

def safe_read(path, default=None):
    if path.is_symlink():raise AudioError('Link simbólico não permitido: '+str(path))
    if not path.exists():return default
    return json.loads(path.read_text(encoding='utf-8'))

def atomic(path,data):
    if path.is_symlink():raise AudioError('Arquivo de configuração é link simbólico')
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    temp=None
    try:
        with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf-8') as handle:
            temp=Path(handle.name)
            os.fchmod(handle.fileno(),0o600)
            json.dump(data,handle,ensure_ascii=False,sort_keys=True,indent=2)
            handle.write('\n');handle.flush();os.fsync(handle.fileno())
        os.replace(temp,path)
    finally:
        if temp:temp.unlink(missing_ok=True)

def config():
    if not CONF.exists():
        previous=safe_read(PREVIOUS_CONFIG/'audio.json')
        if previous is not None:
            atomic(CONF,previous)
    obj=safe_read(CONF,default={})
    if not isinstance(obj,dict):raise AudioError('Configuração de áudio inválida')
    vol=obj.get('masters',{'monitor':100,'stream':100})
    if (not isinstance(vol,dict) or any(type(vol.get(k)) is not int or not 0<=vol[k]<=100
                                        for k in ('monitor','stream'))):raise AudioError('Masters inválidos')
    target=obj.get('monitor_output')
    # Names are session-specific PipeWire identifiers, NOT hardware identities.
    # An unplugged, renamed or profile-switched output must never prevent API startup.
    if target is not None and (not isinstance(target,str) or not target or len(target)>256):
        raise AudioError('Seleção Monitor salva inválida')
    return {'monitor_output':target,'masters':vol}

def current_config():
    if not APP_CONF.exists():
        # One-time immutable import; old settings are never overwritten.
        old=safe_read(PREVIOUS_CONFIG/'channels.json')
        if old is None:old=safe_read(LEGACY)
        if old is not None:
            if (not isinstance(old,dict) or old.get('schema')!=1 or
                not isinstance(old.get('channels'),dict)):
                raise AudioError('Perfil legado inválido; importação cancelada')
            import copy
            old=copy.deepcopy(old)
            old, removed = manager.remove_protected_members(old)
            if removed:
                print('BAM: associações internas ignoradas na importação legada: ' +
                      repr(removed), flush=True)
            atomic(APP_CONF,old)
        else:
            empty={'schema':1,'channels':{}}
            for slot in SLOTS:
                empty['channels']['ch-'+slot]={'name':slot.replace('_',' ').title(),
                    'enabled':True,'apps':[],'monitor_volume':100,
                    'stream_volume':100,'stream_enabled':True,'slot':slot}
            atomic(APP_CONF,empty)
    # Older profiles could contain GNOME/PipeWire internal clients (e.g.
    # gnome-shell). Such a membership must not take the entire API offline.
    # Migrate only forbidden members and keep a byte-exact recovery copy.
    manager.repair_protected_members()
    manager.ensure_chat_channel()
    prof=manager.load_config()
    manager.assign_pool_slots(prof['channels'])
    manager.member_owners(prof)
    return prof

def app_key(stream):
    # Generic PipeWire identifiers only; internal loopbacks are excluded.
    return manager.get_app_key(stream)

def module_specs(output):
    res={}
    # One module-null-sink exposes the Stream Mix directly to OBS.
    # Monitor connects each channel directly to the selected output.
    # No chained module-loopback stages = no second buffering boundary.
    res['null:'+MASTER_STR]=expected('null',MASTER_STR)
    for slot,name in POOL.items():
        res['mon:'+slot]=expected('loop',name,output)
        res['str:'+slot]=expected('loop',name,MASTER_STR)
    return res

def owned_modules():
    obj=safe_read(state_path())
    if obj is None:return {}
    if not isinstance(obj,dict) or obj.get('owner')!=OWNER or not isinstance(obj.get('modules'),dict):
        raise AudioError('Manifesto de propriedade inválido')
    return obj

def valid_owned_entries(owned, specs, modules):
    """Drop only a duplicated *alias* whose ID belongs to one verified bridge.

    A live module is never unloaded here. Reject ambiguous ownership or
    unrelated mismatches rather than guessing and mutating a foreign module.
    """
    if not isinstance(owned, dict):
        raise AudioError('Registro de pontes inválido')
    by_id = {}
    for key, mid in owned.items():
        if key not in specs or type(mid) is not int:
            raise AudioError('Registro de ponte desconhecido: ' + str(key))
        by_id.setdefault(mid, []).append(key)
    clean = dict(owned)
    removed = []
    for mid, labels in by_id.items():
        if len(labels) <= 1:
            continue
        valid = [label for label in labels if matches(modules.get(mid), specs[label])]
        if len(valid) != 1:
            raise AudioError('Módulo compartilhado por pontes sem dono inequívoco: ' + str(mid))
        for label in labels:
            if label != valid[0]:
                del clean[label]
                removed.append(label)
    return clean, removed


def save_alias_repair(original, updated, target):
    """Back up runtime ownership bytes before changing the ownership index."""
    path = state_path()
    if not path.is_file() or path.is_symlink():
        raise AudioError('Registro de pontes sem arquivo regular')
    raw = path.read_bytes()
    if safe_read(path) != original:
        raise AudioError('Registro de pontes mudou durante reparo')
    backup = path.with_name('owned.before-alias-repair-' + str(time.time_ns()) + '.json')
    fd = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as file:
        file.write(raw)
        file.flush()
        os.fsync(file.fileno())
    atomic(path, {'owner':OWNER,'target':target,'modules':updated})
    return backup


def module_owner_streams():
    result={}
    for item in json_list('sink-inputs'):
        module=item.get('owner_module')
        # Some pactl JSON versions represent module IDs as decimal strings.
        if isinstance(module,str) and module.isascii() and module.isdecimal():
            module=int(module)
        if type(module) is int:
            result.setdefault(module,[]).append(item)
    return result

def verified_bridge_stream(mid, spec, label, timeout=3.0):
    """Wait briefly for PipeWire to publish a *verified* loopback sink-input.

    pactl load-module returning an ID does not mean the playback stream has
    already been published. A cold boot / busy GNOME session often needs a
    little time. Never select another app's stream just to make a fader work.
    """
    if not matches(module_table().get(mid),spec):
        raise AudioError('Ponte não corresponde ao módulo registrado: '+label)
    dest=spec[1].get('sink')
    sink_idx=sink_names().get(dest)
    if type(sink_idx) is not int:
        raise AudioError('Destino da ponte indisponível: '+str(dest))
    deadline=time.monotonic()+timeout
    seen=0
    wrong_sink=None
    while True:
        # Check ownership on every attempt: never follow another module's
        # playback stream, even during a delayed WirePlumber negotiation.
        if not matches(module_table().get(mid),spec):
            raise AudioError('Ponte mudou de identidade durante validação: '+label)
        entries=module_owner_streams().get(mid,[])
        seen=len(entries)
        if seen==1:
            item=entries[0]
            if type(item.get('index')) is not int:
                raise AudioError('Fluxo da ponte sem identificador válido: '+label)
            # The bridge may initially appear on its former/default output.
            # Give the policy manager the same bounded publication window
            # already allowed for an absent stream; never accept a wrong sink.
            current_sink=item.get('sink')
            if type(current_sink) is int and current_sink==sink_idx:
                return item
            wrong_sink=current_sink
        if seen>1:
            raise AudioError('Ponte com múltiplos fluxos; operação bloqueada: '+label)
        if time.monotonic() >= deadline:
            if seen==1:
                raise AudioError(
                    'Fluxo da ponte não corresponde à saída registrada: ' +
                    label + ' (esperado=' + str(sink_idx) +
                    ', observado=' + str(wrong_sink) + ')')
            raise AudioError(f'Ponte sem fluxo após {timeout:.1f}s: {label} (módulo {mid}, destino {dest})')
        time.sleep(0.08)

class Controller:
    def __init__(self):
        self.mutex=threading.RLock()
        self.specs={}
        self.owned={}
        self.target=None
        self.route_wake=threading.Event()
        self.stop=threading.Event()
        self.failed=None
        self.idle_since={}
        self.last_active_slots=set()
        self.bridge_inputs={}  # bridge key -> current sink-input ID; skip own volume events
        self.last_known_stream_sinks={}  # index -> sink index last seen by BAM
        self.manual_stream_overrides=set()  # user/third-party controlled streams
        self.bridge_retry_after={}
        self.pending_rechecks={}
        self.ee_retried=set()  # at most one reclaim per live stream/explicit assignment

    def _save_owned(self):
        origins={k:self.specs[k][-1]['sink'] for k in self.owned if k.startswith('mon:')}
        atomic(state_path(),{'owner':OWNER,'target':self.target,'modules':self.owned,'origins':origins})

    def _refresh_sinks(self):
        ensure_pool()
        for bus in BUSES:
            if bus not in sink_names():raise AudioError('Barramento de mixagem ausente: '+bus)

    def start(self):
        if inactive_legacy():raise AudioError('Serviços BAM antigos ativos: '+', '.join(inactive_legacy()))
        ensure_pool()
        current_config()
        conf=config()
        available=eligible_outputs()
        saved=conf['monitor_output']
        chosen=resolve_monitor_output(saved, available)
        if chosen is None:
            print('BAM: saída Monitor ainda não apareceu; API ficará disponível e aguardará o PipeWire.',flush=True)
        if chosen is not None and saved not in (None,'auto',chosen):
            print('BAM: dispositivo Monitor salvo não está presente; usando alternativa disponível (sem apagar a preferência).',flush=True)
        self.target=chosen
        self.specs=module_specs(chosen)
        manifest=owned_modules()
        modules=module_table()
        if manifest:
            previous=manifest.get('modules') or {}
            for key,origin in manifest.get('origins',{}).items():
                if key in self.specs and key.startswith('mon:') and previous.get(key) in modules and isinstance(origin,str):
                    self.specs[key]=retarget(expected('loop',POOL[key[4:]],origin),chosen)
            previous_target=manifest.get('target')
            if previous_target!=chosen and any(mid in modules for mid in previous.values()):
                raise AudioError('Monitor registrado mudou com pontes ainda presentes; desligue o controlador antes de trocar')
            if previous_target == chosen:
                corrected, removed = valid_owned_entries(
                    {k: v for k, v in previous.items() if k in self.specs},
                    self.specs, modules)
                if removed:
                    backup = save_alias_repair(manifest, corrected, chosen)
                    print('BAM: referências duplicadas corrigidas: ' +
                          ', '.join(removed) + ' | backup: ' + str(backup), flush=True)
                    previous = corrected
            for key,mid in previous.items():
                if type(mid) is not int:raise AudioError('Manifesto contém IDs inválidos')
                if key not in self.specs:
                    # A stale entry from 0.9.38.3 is harmless if its module is
                    # truly absent. Never adopt or unload a still-live old bus.
                    if mid in modules:
                        raise AudioError('Ponte legada ainda ativa; desligue a API antiga: '+key)
                    continue
                if mid in modules and not matches(modules[mid],self.specs[key]):
                    raise AudioError('ID antigo foi reutilizado por outro módulo; nenhum módulo será removido: '+str(mid))
            self.owned={key:mid for key,mid in previous.items() if key in self.specs and mid in modules}
        # Refuse adoption or duplication of old BAM mix bridges.
        claimed=set(self.owned.values())
        reserved_names=set(BUSES)|set(LEGACY_BUSES)
        reserved_sources={name+'.monitor' for name in POOL.values()}|{MIX_MON+'.monitor',MIX_STR+'.monitor'}
        for mid,mod in modules.items():
            if mid in claimed:continue
            args=parse_args(mod['args']) or {}
            if ((mod['name']=='module-null-sink' and args.get('sink_name') in reserved_names) or
                (mod['name']=='module-loopback' and args.get('source') in reserved_sources)):
                raise AudioError('Conexão não registrada usa recursos BAM: módulo '+str(mid))
        new=[]
        try:
            for key,spec in self.specs.items():
                if key.startswith(('mon:','str:')):continue
                if key in self.owned:continue
                self._load_owned(key)
                new.append(key)
            self._refresh_sinks()
            self.sync_all_gains()
            if chosen is not None:
                self.route_apps()
        except Exception:
            # On initial failure, only undo modules created in this attempt.
            table=module_table()
            for key in reversed(new):
                mid=self.owned[key]
                if matches(table.get(mid),self.specs[key]):
                    try:pactl('unload-module',str(mid))
                    except AudioError:pass
            still=module_table()
            self.owned={k:v for k,v in self.owned.items() if matches(still.get(v),self.specs[k])}
            self._save_owned()
            raise

    def _load_owned(self, key):
        """Create exactly one verified, manifest-owned module; undo if verification fails."""
        spec=self.specs[key]=self.specs[key][:2]
        mid=int(pactl('load-module',spec[0],*(k+'='+v for k,v in spec[1].items())))
        try:
            if not matches(module_table().get(mid),spec):
                raise AudioError('Ponte criada não corresponde à configuração: '+key)
            self.owned[key]=mid
            self._save_owned()
            return mid
        except Exception:
            if matches(module_table().get(mid),spec):
                try:pactl('unload-module',str(mid))
                except AudioError:pass
            self.owned.pop(key,None)
            self._save_owned()
            raise

    def _unload_owned(self, key):
        mid=self.owned.get(key)
        if mid is None:return
        if not matches(module_table().get(mid),self.specs[key]):
            raise AudioError('Módulo mudou de identidade, remoção recusada: '+key)
        pactl('unload-module',str(mid))
        self.bridge_inputs.pop(key,None)
        self.owned.pop(key)
        self._save_owned()

    def _ensure_pair(self, slot, profiles):
        # Prewarm Monitor/Stream BEFORE moving an application's playback.
        # Never send a stream to a silent sink while its bridge is still loading.
        if 'mon:'+slot in self.owned and 'str:'+slot in self.owned:
            # Never mistake duplicate IDs for two independent routes.
            mon_id=self.owned['mon:'+slot]
            str_id=self.owned['str:'+slot]
            if mon_id == str_id:
                raise AudioError('Par Monitor/Stream com módulos duplicados: '+slot)
            return
        if 'mon:'+slot in self.owned or 'str:'+slot in self.owned:
            raise AudioError('Par Monitor/Stream incompleto: '+slot)
        created=[]
        try:
            for kind in ('mon','str'):
                key=kind+':'+slot
                self._load_owned(key)
                created.append(key)
            self._set_slot_gains(slot,profiles)
        except Exception:
            for key in reversed(created):
                try:self._unload_owned(key)
                except AudioError:pass
            raise

    def _restore_playback(self, slot, profiles, streams, sinks, forced=False):
        """Verify cached routes before reuse, including playback restored by WirePlumber."""
        keys = ('mon:'+slot, 'str:'+slot)
        stale = []
        for key in keys:
            mid = self.owned.get(key)
            if mid is None:
                continue
            dest = self.specs[key][1]['sink']
            entries = [row for row in streams if str(row.get('owner_module')) == str(mid)]
            if (len(entries) == 1 and dest in sinks and
                    entries[0].get('sink') == sinks[dest] and
                    entries[0].get('index') == self.bridge_inputs.get(key) and
                    key in self.bridge_inputs):
                continue
            stale.append(key)
        if not stale and all(key in self.owned for key in keys):
            self.bridge_retry_after.pop(slot, None)
            return
        if not forced and self.bridge_retry_after.get(slot, 0) > time.monotonic():
            raise AudioError('Recuperação temporariamente em espera: '+slot)
        try:
            for key in stale:
                mid = self.owned[key]
                spec = self.specs[key]
                mod = module_table().get(mid)
                if mod is not None and not matches(mod, spec):
                    raise AudioError('ID reutilizado, reparo recusado: '+key)
                if mod is not None:
                    try:
                        row = verified_bridge_stream(mid, spec, key, timeout=.16)
                    except AudioError:
                        # Recheck exact ownership at unload. Only replace this leg.
                        self._unload_owned(key)
                    else:
                        self.bridge_inputs[key] = row['index']
                else:
                    self.owned.pop(key)
                    self.bridge_inputs.pop(key, None)
                    self._save_owned()
            if not any(key in self.owned for key in keys):
                self._ensure_pair(slot, profiles)
            else:
                added = []
                try:
                    for key in keys:
                        if key not in self.owned:
                            self._load_owned(key)
                            added.append(key)
                    self._set_slot_gains(slot, profiles)
                except Exception:
                    for key in added:
                        self._unload_owned(key)
                    raise
            self.bridge_retry_after.pop(slot, None)
        except AudioError:
            # Prevent events generated by failed loads from feeding a tight loop.
            self.bridge_retry_after[slot] = time.monotonic()+2
            raise

    @staticmethod
    def _warm_slots(profiles):
        """Keep configured Monitor and Stream paths ready before first playback."""
        return {pr['slot'] for key,pr in profiles.items()
                if pr.get('enabled',True) and manager.channel_apps(key,pr)}

    def _live_slots(self, streams, sinks, profiles):
        """Any live external playback in an enabled BAM channel.

    A third-party output can publish an owner_module while still being a real
    external source; exclude only streams owned by OUR controller.
    """
        enabled={p['slot'] for p in profiles.values() if p.get('enabled',True)}
        reverse={index:slot for slot,name in POOL.items()
                 if (index:=sinks.get(name)) is not None and slot in enabled}
        return {reverse[item['sink']] for item in streams
                if item.get('sink') in reverse and type(item.get('index')) is int
                and item.get('index') not in self.bridge_inputs.values()}

    def reconcile_bridges(self, now=None, streams=None, sinks=None, blocked=()):
        """Event-driven bridge provisioning, with a small idle grace period.

        No recurring list calls when channels are idle. A failed creation is
        immediately rolled back for that channel and propagated to the caller.
        """
        with self.mutex:
            now=time.monotonic() if now is None else now
            profiles=current_config()['channels']
            if sinks is None:sinks=sink_names()
            if streams is None:streams=json_list('sink-inputs')
            live=self._live_slots(streams,sinks,profiles)
            warm=self._warm_slots(profiles)
            self.last_active_slots=live
            for slot in SLOTS:
                if slot in blocked:
                    self.idle_since.pop(slot,None)
                    continue
                present=('mon:'+slot in self.owned or 'str:'+slot in self.owned)
                if slot in live or (slot in warm and present):
                    self.idle_since.pop(slot,None)
                    if not present:
                        self._ensure_pair(slot, profiles)
                    elif ('mon:'+slot not in self.owned or 'str:'+slot not in self.owned):
                        # A partial bridge pair is unsafe: don't silently play only one mix.
                        raise AudioError('Par Monitor/Stream incompleto: '+slot)
                elif present:
                    self.idle_since.setdefault(slot,now)
                    if now-self.idle_since[slot]>=IDLE_BRIDGE_GRACE:
                        for kind in ('str','mon'):
                            if kind+':'+slot in self.owned:self._unload_owned(kind+':'+slot)
                        self.idle_since.pop(slot,None)
                else:
                    self.idle_since.pop(slot,None)
            return {'active_channels':len(live),'bridges':len(self.owned)-len(BUSES),
                    'idle_pending':len(self.idle_since)}

    def own_bridge_input(self,index):
        with self.mutex:
            return type(index) is int and index in self.bridge_inputs.values()

    def wake_pending_routes(self):
        with self.mutex:
            for slot, deadline in self.pending_rechecks.items():
                if deadline is not None and time.monotonic() >= deadline:
                    self.pending_rechecks[slot] = None
                    self.route_wake.set()

    def reap_idle_bridges(self):
        """Called by event thread only when an idle grace deadline is pending."""
        with self.mutex:
            if self.idle_since and any(time.monotonic()-ts>=IDLE_BRIDGE_GRACE
                                       for ts in self.idle_since.values()):
                self.reconcile_bridges()

    def _set_slot_gains(self,slot,profiles,masters=None):
        """Software masters apply to bridge playback, never to app input volume.

        Per-channel volumes multiply the two independent master gains; this
        lets each channel connect directly to the final output without a
        second loopback stage. Disabled cards remain silent in both mixes.
        """
        pr=next((p for p in profiles.values() if p['slot']==slot),None)
        active=bool(pr and pr.get('enabled',True))
        masters=config()['masters'] if masters is None else masters
        volume_mon=round(pr['monitor_volume']*masters['monitor']/100) if active else 0
        volume_str=round(pr['stream_volume']*masters['stream']/100) if active and pr['stream_enabled'] else 0
        if 'mon:'+slot in self.owned:self.set_gain('mon:'+slot,volume_mon)
        if 'str:'+slot in self.owned:self.set_gain('str:'+slot,volume_str)

    def active_bridge(self,key):
        mid=self.owned.get(key)
        if mid is None:raise AudioError('Ponte não registrada: '+key)
        return verified_bridge_stream(mid,self.specs[key],key)['index']

    def set_gain(self,key,value):
        if type(value) is not int or not 0<=value<=100:raise ValueError('Volume fora de 0..100')
        mid=self.owned.get(key)
        if mid is None:
            if key.startswith(('mon:','str:')):return  # value saved, applied on next audio event
            raise AudioError('Ponte ausente: '+key)
        # Async loopback publication: never assume sink-input exists immediately.
        stream=verified_bridge_stream(mid,self.specs[key],key)
        self.bridge_inputs[key]=stream['index']
        pactl('set-sink-input-volume',str(stream['index']),f'{value}%')

    def sync_all_gains(self):
        with self.mutex:
            profiles=current_config()['channels']
            for slot in SLOTS:
                if 'mon:'+slot in self.owned or 'str:'+slot in self.owned:
                    self._set_slot_gains(slot,profiles)

    def set_master(self,bus,volume):
        if bus not in ('monitor','stream'):raise ValueError('Barramento inválido')
        if type(volume) is not int or not 0<=volume<=100:raise ValueError('Volume fora de 0..100')
        with self.mutex:
            conf=config()
            old=conf['masters'].copy()
            target=old.copy();target[bus]=volume
            profiles=current_config()['channels']
            changed=[]
            try:
                for slot in SLOTS:
                    if bus[:3]+':'+slot in self.owned:
                        self._set_slot_gains(slot,profiles,masters=target)
                        changed.append(slot)
                conf['masters']=target
                atomic(CONF,conf)
            except Exception:
                for slot in changed:
                    try:self._set_slot_gains(slot,profiles,masters=old)
                    except AudioError:pass
                raise
        return {'bus':bus,'applied':True,'volume':volume}

    def repair_monitor_bridges(self):
        """Explicit, one-shot Monitor repair; never a background restart loop.

        Called when a user selects the already-active destination. Check that
        every *owned* Monitor bridge really has playback at its expected sink.
        If an owned bridge lost its stream, unload its exact verified pair and
        rebuild only that channel. Foreign modules are never touched.
        """
        with self.mutex:
            if self.target not in physical():
                raise AudioError('Sem destino Monitor disponível para reparar')
            profiles=current_config()['channels']
            for slot in SLOTS:
                key='mon:'+slot
                mid=self.owned.get(key)
                if mid is None:
                    continue
                try:
                    verified_bridge_stream(mid,self.specs[key],key,timeout=0.5)
                except AudioError:
                    if not matches(module_table().get(mid),self.specs[key]):
                        raise AudioError('Ponte alterada por outro processo; reparo automático recusado: '+key)
                    for role in ('str','mon'):
                        part=role+':'+slot
                        if part in self.owned:self._unload_owned(part)
                    self._ensure_pair(slot,profiles)
            # Also create bridges for externally routed streams already in BAM.
            return self.reconcile_bridges()

    @staticmethod
    def _fade_monitor(levels, rising):
        # Never manipulate application streams, physical master or OBS legs.
        for step in ((35,65,85,100) if rising else (85,65,35,0)):
            for idx,vol in levels.items():
                pactl('set-sink-input-volume',str(idx),str(round(vol*step/100))+'%')
            if step not in (0,100):
                time.sleep(.007)

    def _confirm_monitor(self, current, ids, proposed, name):
        # A successful move request can be followed by a policy reassignment.
        # Check all Monitor legs together, including those that arrived first.
        retried=set()
        stable=0
        for attempt in range(10):
            table=module_table()
            target=sink_names().get(name)
            if type(target) is not int:
                raise AudioError('Saída desconectada durante a troca')
            inputs=module_owner_streams()
            pending={}
            for key,mid in current.items():
                if not matches(table.get(mid),proposed[key]):
                    raise AudioError('Identidade alterada durante a troca: '+key)
                rows=inputs.get(mid,[])
                if not rows:
                    pending[key]=None
                    continue
                if len(rows)!=1 or rows[0].get('index')!=ids[key]:
                    raise AudioError('Fluxo mudou durante a troca: '+key)
                observed=rows[0].get('sink')
                if observed!=target:
                    pending[key]=observed
            stable=0 if pending else stable+1
            if stable>=2:
                return
            if attempt>=2 and attempt<8:
                for key,observed in pending.items():
                    if key in retried or type(observed) is not int:
                        continue
                    retried.add(key)
                    print('BAM Monitor: nova tentativa',key,observed,'->',target,flush=True)
                    pactl('move-sink-input',str(ids[key]),name)
            time.sleep(.035)
        raise AudioError('Saída Monitor instável: '+str(pending))

    def _transfer_monitor(self,current,name,profiles,conf):
        """Move only verified Monitor legs. Return None for hardware recovery."""
        if not current or self.target not in physical():
            return None
        table=module_table()
        sinks=sink_names()
        inputs=module_owner_streams()
        levels={}
        ids={}
        proposed={}
        for key,mid in current.items():
            spec=self.specs[key]
            if not matches(table.get(mid),spec):
                raise AudioError('Identidade da ponte alterada: '+key)
            rows=inputs.get(mid,[])
            if (len(rows)!=1 or rows[0].get('sink')!=sinks.get(self.target)
                    or type(rows[0].get('index')) is not int
                    or spec[1].get('sink_dont_move')!='false'):
                return None
            idx=rows[0]['index']
            slot=key.split(':',1)[1]
            pr=next(p for p in profiles.values() if p['slot']==slot)
            ids[key]=idx
            levels[idx]=round(pr['monitor_volume']*conf['masters']['monitor']/100) if pr.get('enabled',True) else 0
            proposed[key]=retarget(spec,name)
        if len(levels)!=len(current):
            raise AudioError('Fluxos de monitor duplicados')
        attempted=[]
        try:
            self._fade_monitor(levels,False)
            time.sleep(.012)
            for key,idx in ids.items():
                attempted.append(key)
                pactl('move-sink-input',str(idx),name)
            time.sleep(int(LATENCY)/1000+.012)
            self._confirm_monitor(current,ids,proposed,name)
            self._fade_monitor(levels,True)
        except Exception as exc:
            # Undo partial moves before trying the legacy hardware recovery.
            print('BAM Monitor: transferência recusada, recuperando:',exc,flush=True)
            for key in reversed(attempted):
                try:
                    rows=module_owner_streams().get(current[key],[])
                    if (len(rows)==1 and rows[0]['index']==ids[key]
                            and rows[0]['sink']!=sinks[self.target]
                            and matches(module_table().get(current[key]),self.specs[key])):
                        pactl('move-sink-input',str(ids[key]),self.target)
                except (AudioError,ValueError,KeyError):
                    pass
            for key,mid in current.items():
                try:
                    row=verified_bridge_stream(mid,self.specs[key],key,timeout=.12)
                    pactl('set-sink-input-volume',str(row['index']),str(levels[ids[key]])+'%')
                except (AudioError,ValueError):
                    pass
            return None
        self.bridge_inputs.update(ids)
        return proposed

    def set_monitor_output(self,name, persist=True):
        """Swap direct Monitor bridges, then commit selected output atomically.

        'auto' follows the present system default. For temporary hotplug recovery,
        persist=False avoids overwriting the user's unplugged manual preference.
        """
        if not isinstance(name,str):
            raise AudioError('Seleção de saída inválida')
        automatic = name == 'auto'
        selected = resolve_monitor_output('auto') if automatic else name
        if selected not in physical():
            raise AudioError('Saída Monitor desconectada ou inválida')
        with self.mutex:
            if self.target==selected:
                # Explicit reselection is also a repair request. A stale bridge
                # can exist even while the physical sink name has not changed.
                self.repair_monitor_bridges()
                if persist:
                    conf=config()
                    conf['monitor_output'] = 'auto' if automatic else selected
                    atomic(CONF,conf)
                return {'name':selected,'mode':'auto' if automatic else 'manual','applied':True}
            name = selected
            current={key:mid for key,mid in self.owned.items() if key.startswith('mon:')}
            loaded={}
            original={key:self.specs[key] for key in current}
            profiles=current_config()['channels']
            conf=config()
            transferred=self._transfer_monitor(current,name,profiles,conf)
            if transferred is not None:
                self.specs.update(module_specs(name))
                self.specs.update(transferred)
                self.target=name
                self._save_owned()
                if persist:
                    conf['monitor_output']='auto' if automatic else name
                    atomic(CONF,conf)
                print('BAM Monitor: transferência direta confirmada',len(current),flush=True)
                return {'name':name,'mode':'auto' if automatic else 'manual','applied':True}
            print('BAM Monitor: criação de pontes',len(current),flush=True)
            try:
                # Verify replacement connections and their gains BEFORE removing
                # old modules. Never touch the physical default device.
                for key in current:
                    slot=key.split(':',1)[1]
                    spec=expected('loop',POOL[slot],name)
                    mid=int(pactl('load-module',spec[0],*(k+'='+v for k,v in spec[1].items())))
                    loaded[key]=(mid,spec)
                    stream=verified_bridge_stream(mid,spec,key+' novo')
                    pr=next(p for p in profiles.values() if p['slot']==slot)
                    vol=round(pr['monitor_volume']*conf['masters']['monitor']/100) if pr.get('enabled',True) else 0
                    pactl('set-sink-input-volume',str(stream['index']),f'{vol}%')
                for key,mid in current.items():
                    if not matches(module_table().get(mid),original[key]):
                        raise AudioError('Ponte Monitor antiga mudou; troca de dispositivo recusada')
                # Commit new target after verifying every replacement.
                # Old loopbacks are removed only after new ones are connected.
                for key,mid in current.items():
                    pactl('unload-module',str(mid))
                for key,(mid,spec) in loaded.items():
                    self.specs[key]=spec
                    self.owned[key]=mid
                    self.bridge_inputs[key]=verified_bridge_stream(mid,spec,key)['index']
                # Update specs for inactive channels as well.
                for slot in SLOTS:
                    key='mon:'+slot
                    self.specs[key]=expected('loop',POOL[slot],name)
                self.target=name
                if persist:
                    conf['monitor_output']='auto' if automatic else name
                    atomic(CONF,conf)
                self._save_owned()
            except Exception:
                # If old bridges were already removed, retain the replacements
                # (never strand applications), recover the manifest and raise.
                table=module_table()
                old_all_present=all(matches(table.get(mid),original[key]) for key,mid in current.items())
                if old_all_present:
                    for key,(mid,spec) in loaded.items():
                        if matches(table.get(mid),spec):
                            try:pactl('unload-module',str(mid))
                            except AudioError:pass
                else:
                    for key,(mid,spec) in loaded.items():
                        if matches(table.get(mid),spec):
                            self.specs[key]=spec
                            self.owned[key]=mid
                    self.target=name
                    self._save_owned()
                raise
            return {'name':name,'mode':'auto' if automatic else 'manual','applied':True}

    def refresh_monitor_target(self):
        """Check live output/default changes only on PipeWire device events.

        Never create new virtual sinks, never change default hardware output,
        and do not erase the manual preference on temporary disconnection.
        """
        with self.mutex:
            conf=config()
            target=resolve_monitor_output(conf['monitor_output'])
            if target is None:
                return {'ready':False,'reason':'Nenhuma saída disponível'}
            if self.target != target:
                self.set_monitor_output(target,persist=False)
            return {'ready':True,'name':self.target}

    @staticmethod
    def _channel_volumes(stream):
        """Read exact PulseAudio per-channel volumes without inventing a 100% level.

        pactl -f json list sink-inputs reports volume keyed by channel position.
        A missing/unknown format falls back to a mute-protected switch.
        """
        data = stream.get('volume')
        if not isinstance(data,dict) or not data:
            return None
        values=[]
        for channel in data.values():
            if not isinstance(channel,dict):return None
            value=channel.get('value')
            if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:return None
            values.append(value)
        return tuple(values) if len(values)<=32 else None

    @staticmethod
    def _ramp_volume(idx, values, factor):
        """Scale every channel equally; keep stereo balance and exact final gain."""
        scaled=[str(round(value*factor)) for value in values]
        pactl('set-sink-input-volume',str(idx),*scaled)

    @contextmanager
    def _quiet_start(self, slot, streams, sinks):
        """Protect playback already restored to a cold bus during loopback startup."""
        if any(role+':'+slot in self.owned for role in ('mon','str')):
            yield
            return
        guarded=[]
        try:
            for row in streams:
                idx=row.get('index')
                if (type(idx) is not int or row.get('sink')!=sinks[POOL[slot]]
                        or row.get('mute') or not app_key(row)
                        or idx in self.bridge_inputs.values()):
                    continue
                values=self._channel_volumes(row)
                if values and any(values):
                    self._ramp_volume(idx,values,0)
                    guarded.append((idx,values,app_key(row)))
            yield
            if guarded:
                time.sleep(int(LATENCY)/1000+.005)
        finally:
            if guarded:
                try:
                    live={item.get('index'):item for item in json_list('sink-inputs')}
                except (AudioError, ValueError, OSError):
                    live=None
                for idx,values,key in guarded:
                    if live is not None:
                        item=live.get(idx)
                        if not item or app_key(item)!=key:
                            continue
                        current=self._channel_volumes(item)
                        if current and any(current):
                            continue
                    try:
                        try:
                            for factor in (.35,.65,.85):
                                self._ramp_volume(idx,values,factor)
                                time.sleep(.006)
                        finally:
                            self._ramp_volume(idx,values,1.0)
                    except AudioError as exc:
                        print('BAM: falha ao restaurar volume de',key,exc,flush=True)

    def _move_playback(self, stream, destination):
        """Switch at silence and restore the exact per-channel volume."""
        idx=stream['index']
        if stream.get('mute') or os.environ.get('BAM_MOVE_GUARD','1')=='0':
            pactl('move-sink-input',str(idx),destination)
            return
        original=self._channel_volumes(stream)
        if original is None:
            pactl('set-sink-input-mute',str(idx),'1')
            try:
                pactl('move-sink-input',str(idx),destination)
                time.sleep(.055)
            finally:
                pactl('set-sink-input-mute',str(idx),'0')
            return
        if not any(original):
            pactl('move-sink-input',str(idx),destination)
            return
        try:
            for factor in (.85,.65,.35,0.0):
                self._ramp_volume(idx,original,factor)
                time.sleep(.006)
            pactl('move-sink-input',str(idx),destination)
            time.sleep(int(LATENCY)/1000+.005)
            for factor in (.35,.65,.85):
                self._ramp_volume(idx,original,factor)
                time.sleep(.006)
        finally:
            self._ramp_volume(idx,original,1.0)

    def route_apps(self, force_members=()):
        """Default app routes apply to new streams, not manually moved streams.

        - Any user-set bam_* destination is authoritative per playback stream.
        - Explicit BAM DnD can move an app; external moves generally win.
        - One bounded retry for an EasyEffects takeover; never fight indefinitely.
        - Independently routed meeting/browser audio is never collapsed again.
        """
        with self.mutex:
            # Never move new streams to unmonitored BAM sinks while physical
            # outputs are still appearing after login or disconnected.
            sinks=ensure_pool()
            if self.target not in sinks or self.target.startswith(('bam_', 'bam-')):
                if force_members:
                    raise AudioError('Saída Monitor não disponível')
                return {'deferred':True,'reason':'Saída Monitor não disponível'}
            forced=set(force_members)
            config_data=current_config()
            owners=manager.member_owners(config_data)
            profiles=config_data['channels']
            pool_indices={sinks.get(name) for name in POOL.values()}
            streams=json_list('sink-inputs')
            active_ids={s.get('index') for s in streams if type(s.get('index')) is int}
            self.last_known_stream_sinks={k:v for k,v in self.last_known_stream_sinks.items() if k in active_ids}
            self.manual_stream_overrides.intersection_update(active_ids)
            self.ee_retried.intersection_update(active_ids)
            planned=[]
            for stream in streams:
                key=app_key(stream)
                idx=stream.get('index')
                if not key or type(idx) is not int:continue
                current=stream.get('sink')
                is_forced=key in forced
                previous=self.last_known_stream_sinks.get(idx)
                target_profile=profiles.get(owners.get(key))
                self.last_known_stream_sinks[idx]=current
                if is_forced:
                    self.ee_retried.discard(idx)
                    self.manual_stream_overrides.discard(idx)
                if not target_profile or not target_profile.get('enabled',True):continue
                dest=POOL[target_profile['slot']]
                if dest not in sinks:
                    raise AudioError('Saída BAM indisponível: '+dest)
                # Respect individually chosen routes, including another BAM
                # channel. The sole exception is a known EasyEffects takeover
                # immediately after our own intended destination: one retry.
                reclaimed=False
                if previous is not None and current != previous and not is_forced:
                    if (previous == sinks[dest] and
                            current == sinks.get('easyeffects_sink') and
                            'easyeffects_sink' in sinks and
                            idx not in self.ee_retried and
                            idx not in self.manual_stream_overrides):
                        self.ee_retried.add(idx)
                        reclaimed=True
                        print('BAM: EasyEffects retomou '+key+'; única tentativa de recuperação.',flush=True)
                    else:
                        self.manual_stream_overrides.add(idx)
                        if current == sinks.get('easyeffects_sink') and 'easyeffects_sink' in sinks:
                            print('BAM: rota de '+key+' controlada pelo EasyEffects; exclua o app do processamento de saída ou refaça a associação.',flush=True)
                if previous is None and key in ('vlc','org.videolan.vlc','vlc-bin'):
                    print('BAM VLC: primeira observação',idx,'saída',current,'destino',dest,sinks[dest],flush=True)
                if current==sinks[dest]:continue
                if not (is_forced or reclaimed) and (idx in self.manual_stream_overrides or current in pool_indices):
                    continue
                planned.append((stream,dest,target_profile['slot']))
            # A reopened player may already be on the correct virtual sink.
            # Validate both legs from the same snapshot before moving new audio.
            live = self._live_slots(streams, sinks, profiles)
            priority = live | {slot for _, _, slot in planned}
            needed = priority | self._warm_slots(profiles)
            requested = {profiles[owners[key]]['slot'] for key in forced if key in owners}
            for dormant in set(self.pending_rechecks) - needed:
                self.pending_rechecks.pop(dormant)
                self.bridge_retry_after.pop(dormant, None)
            blocked = set()
            for slot in sorted(needed, key=lambda name: (name not in requested, name not in priority, name)):
                try:
                    if slot not in requested and self.bridge_retry_after.get(slot,0)>time.monotonic():
                        blocked.add(slot)
                        continue
                    with self._quiet_start(slot, streams, sinks):
                        self._restore_playback(slot, profiles, streams, sinks, slot in requested)
                    self.pending_rechecks.pop(slot, None)
                except AudioError as exc:
                    self.pending_rechecks.setdefault(slot, time.monotonic()+2.2)
                    if slot in requested:
                        raise
                    blocked.add(slot)
                    print('BAM: falha ao reconectar '+slot+' — '+str(exc), flush=True)
            planned = [entry for entry in planned if entry[2] not in blocked]
            for item,dest,_ in planned:
                self._move_playback(item,dest)
                if app_key(item) in ('vlc','org.videolan.vlc','vlc-bin'):
                    print('BAM VLC: movimento efetuado',item['index'],dest,flush=True)
                self.last_known_stream_sinks[item['index']]=sinks[dest]
                self.manual_stream_overrides.discard(item['index'])
                item['sink']=sinks[dest]
            self.reconcile_bridges(streams=streams,sinks=sinks,blocked=blocked)
            return len(planned)

    def snapshot(self):
        with self.mutex:
            profiles=current_config()['channels']
            streams=json_list('sink-inputs')
            observed=manager.observe(streams)
            sinks=sink_names()
            channels=[]
            for key,pr in sorted(profiles.items()):
                members=manager.channel_apps(key,pr)
                count=sum(len(observed.get(m,{}).get('streams',[])) for m in members)
                target=POOL[pr['slot']]
                routed=sum(1 for x in streams if app_key(x) in members and x.get('sink')==sinks.get(target))
                live_streams=sum(1 for x in streams if x.get('sink')==sinks.get(target)
                                 and type(x.get('index')) is int and x.get('index') not in self.bridge_inputs.values())
                route_details={}
                for member in members:
                    destinations=observed.get(member,{}).get('destinations',[])
                    route_details[member]={'observed':len(destinations),
                        'routed':sum(target in sinks and x==sinks[target] for x in destinations),
                        'easyeffects':sum('easyeffects_sink' in sinks and
                            x==sinks['easyeffects_sink'] for x in destinations)}
                channels.append(dict(app=key,apps=list(members),name=pr['name'],
                  route_details=route_details,
                  sink_name=target,monitor_volume=pr['monitor_volume'],
                  stream_volume=pr['stream_volume'],stream_enabled=pr['stream_enabled'],
                  enabled=pr.get('enabled',True), observed_streams=count,
                  routed_streams=routed,live_streams=live_streams,status=('awaiting_sink' if target not in sinks else
                      'staged' if not pr.get('enabled',True) else
                      'healthy' if count==routed else 'routing')))
            return dict(schema=1,version=VERSION,service='active',audio_error=None,channels=channels)

    def discover(self):
        return manager.discover_catalog()

    def master_status(self):
        with self.mutex:
            conf=config()
            available=self.target in physical()
            devices=output_inventory()
            desc=next((x['description'] for x in devices if x['name']==self.target),self.target or '')
            saved=conf['monitor_output']
            return {'ready':available,'name':self.target,'description':desc,
                    'mode':'auto' if saved in (None,'auto') else 'manual',
                    'preferred_name':saved if saved not in (None,'auto') else None,
                    'fallback_active':saved not in (None,'auto',self.target),
                    'volume':conf['masters']['monitor'],
                    'stream':{'ready':self.owned.get('null:'+MASTER_STR) is not None,
                              'volume':conf['masters']['stream'],'sink_name':MASTER_STR,
                              'obs_source':MASTER_STR+'.monitor'}}

    def configure(self,req):
        with self.mutex:
            key=manager.normalize_key(req.get('app',''))
            profiles=current_config()['channels']
            if key not in profiles:raise ValueError('Canal desconhecido')
            allowed={'name','monitor_volume','stream_volume','stream_enabled','enabled'}
            patch={k:v for k,v in req.items() if k in allowed}
            if not patch:raise ValueError('Configuração vazia')
            before=profiles[key]
            after={**before,**patch}
            for field in ('monitor_volume','stream_volume'):
                if type(after.get(field)) is not int or not 0<=after[field]<=100:
                    raise ValueError('Ganho inválido')
            if (type(after.get('stream_enabled',True)) is not bool or type(after.get('enabled',True)) is not bool):
                raise ValueError('Estado inválido')
            if 'name' in patch and (not isinstance(patch['name'],str) or not patch['name'].strip() or len(patch['name'])>64):
                raise ValueError('Nome inválido')
            slot=before['slot']
            if patch.get('enabled') is False and before.get('enabled',True):
                # Before muting an inactive channel, return its live applications
                # to a working physical output. Do not strand streams in bam_*.
                physical_target=pactl('get-default-sink')
                if physical_target not in physical():
                    raise AudioError('Saída física padrão indisponível para desativar canal')
                current=sink_names()
                for entry in json_list('sink-inputs'):
                    if (app_key(entry) in manager.channel_apps(key,before) and
                            entry.get('sink')==current.get(POOL[slot])):
                        pactl('move-sink-input',str(entry['index']),physical_target)
            if {'monitor_volume','stream_volume','stream_enabled','enabled'} & set(patch):
                self._set_slot_gains(slot,{**profiles,key:after})
            profile=manager.put_channel(key,**patch)
            if 'enabled' in patch:
                self.route_apps()
            return {'app':key,'profile':profile,'applied':True}

    def assign(self,req):
        with self.mutex:
            target=manager.normalize_key(req.get('app',''))
            member=manager.normalize_key(req.get('member',''))
            profiles=current_config()['channels']
            if target not in profiles:raise ValueError('Canal inválido')
            if not profiles[target].get('enabled',True):raise ValueError('Ative o cartão de destino antes de mover')
            previous=manager.member_owners({'channels':profiles}).get(member)
            result=manager.assign_app(target,member)
            try:
                self.route_apps(force_members={member})
            except Exception as exc:
                # Avoid a visual success without physical route transfer.
                if previous and previous!=target:
                    manager.assign_app(previous,member)
                elif previous is None:
                    manager.unassign_app(target,member)
                raise AudioError('Rota não confirmada: '+str(exc)) from exc
            result['applied']=True
            return result

    def set_channel_output(self,req):
        """Bind a card to any of the nine persistent virtual sinks.

        A pool sink is a generic endpoint; it may receive arbitrary third-party
        playback. Swapping endpoints never modifies foreign stream destinations.
        """
        with self.mutex:
            card=manager.normalize_key(req.get('app',''))
            sink=req.get('sink_name')
            if sink not in POOL.values():
                raise ValueError('Saída virtual inválida')
            slot=next(slot for slot,name in POOL.items() if name==sink)
            result=manager.swap_output_slot(card,slot)
            if result['previous_slot'] == slot:
                return {**result,'sink_name':sink,'applied':False}
            try:
                profiles=current_config()['channels']
                # Reapply faders for new card-to-slot mapping before moving apps.
                for affected in (slot,result['previous_slot']):
                    self._set_slot_gains(affected,profiles)
                affected_members=set()
                for key in (card,result['swapped']):
                    if key is not None:
                        affected_members.update(manager.channel_apps(key,profiles[key]))
                self.route_apps(force_members=affected_members)
            except Exception as exc:
                # Mapping is transactional: swap back to previous assignment.
                manager.swap_output_slot(card,result['previous_slot'])
                self.sync_all_gains()
                raise AudioError('Saída não alterada: '+str(exc)) from exc
            return {**result,'sink_name':sink,'applied':True}

    def unassign(self,req):
        with self.mutex:
            target=manager.normalize_key(req.get('app',''))
            member=manager.normalize_key(req.get('member',''))
            profiles=current_config()['channels']
            if target not in profiles or member not in manager.channel_apps(target,profiles[target]):
                raise ValueError('Associação não encontrada')
            default=pactl('get-default-sink')
            if default not in physical():raise AudioError('Não há saída física padrão para devolver aplicativo')
            streams=[s for s in json_list('sink-inputs') if app_key(s)==member]
            for item in streams:
                pactl('move-sink-input',str(item['index']),default)
            result=manager.unassign_app(target,member)
            self.reconcile_bridges()
            return result

    def dispatch(self,req):
        op=req.get('op')
        if op=='ping':return {'ready':True,'version':VERSION}
        if op=='performance':
            with self.mutex:
                return {'version':VERSION,'owned_modules':len(self.owned),
                        'active_channel_bridges':len([k for k in self.owned if k.startswith(('mon:','str:'))]),
                        'active_slots':sorted(self.last_active_slots),
                        'idle_pending':sorted(self.idle_since),
                        'pool_sinks':list(POOL.values())}
        if op=='plugins_status':return plugins.status()
        if op=='plugins_folder':return {'folder':plugins.set_folder(req.get('folder'))}
        if op in ('plugins_add','plugins_remove','plugins_bypass',
                  'plugins_save_preset','plugins_load_preset'):
            channel=req.get('channel')
            if channel not in current_config()['channels']:
                raise ValueError('Canal de plugin não encontrado')
            if op=='plugins_add':return plugins.add(channel,req.get('plugin_id'))
            if op=='plugins_remove':return plugins.remove(channel,req.get('position'))
            if op=='plugins_bypass':return plugins.bypass(channel,req.get('position'),True)
            if op=='plugins_save_preset':
                plugins.save_preset(channel,req.get('name'))
                return {'saved':req.get('name')}
            return plugins.load_preset(channel,req.get('name'))
        if op=='status':return self.snapshot()
        if op=='discover':return self.discover()
        if op=='master_status':return self.master_status()
        if op=='master_volume':return self.set_master(req.get('bus'),req.get('volume'))
        if op=='monitor_output':return self.set_monitor_output(req.get('name'))
        if op=='configure':return self.configure(req)
        if op=='set_channel_output':return self.set_channel_output(req)
        if op in ('assign_app','group_join'):return self.assign(req)
        if op in ('unassign_app','group_leave'):return self.unassign(req)
        if op=='create_output':
            new=manager.create_output(req.get('name'))
            self.sync_all_gains()
            return new
        if op=='remove':
            if req.get('confirm') is not True:raise ValueError('Confirme exclusão')
            key=manager.normalize_key(req.get('app',''))
            channels=current_config()['channels']
            if key not in channels:raise ValueError('Canal não encontrado')
            slot=channels[key]['slot']
            if channels[key].get('apps'):
                raise AudioError('Remova os aplicativos do cartão antes de excluí-lo')
            manager.remove_channel(key)
            self.set_gain('mon:'+slot,0);self.set_gain('str:'+slot,0)
            self.reconcile_bridges()
            return {'removed':True,'app':key}
        if op=='add':
            key=manager.normalize_key(req.get('app',''))
            item=manager.put_channel(key,name=req.get('name'))
            self.sync_all_gains()
            return {'app':key,'profile':item}
        if op=='reassign':raise ValueError('Use os nomes livres dos cartões; não reatribua slots físicos')
        raise ValueError('Operação desconhecida')

    def shutdown(self):
        with self.mutex:
            try:
                # Never leave live applications attached to silent bam_* sinks
                # when this controller is deliberately stopped. Pool stays 9/9.
                available=physical()
                default=pactl('get-default-sink')
                fallback=default if default in available else (self.target if self.target in available else None)
                if not fallback:
                    print('BAM: sem saída física; pontes preservadas para evitar silêncio.',flush=True)
                    return
                names=sink_names()
                owned_indices={names.get(name) for name in POOL.values()}
                for stream in json_list('sink-inputs'):
                    if stream.get('sink') in owned_indices and type(stream.get('index')) is int \
                            and stream.get('index') not in self.bridge_inputs.values():
                        pactl('move-sink-input',str(stream['index']),fallback)
                table=module_table()
                # Unload only exact modules registered by this process.
                for key in reversed(tuple(self.owned)):
                    mid=self.owned[key]
                    if matches(table.get(mid),self.specs[key]):
                        try:pactl('unload-module',str(mid))
                        except AudioError:pass
                table=module_table()
                self.owned={key:mid for key,mid in self.owned.items() if matches(table.get(mid),self.specs[key])}
                if self.owned:self._save_owned()
                else:state_path().unlink(missing_ok=True)
            except Exception as exc:print('BAM v0.9.38 cleanup warning:',exc,flush=True)
