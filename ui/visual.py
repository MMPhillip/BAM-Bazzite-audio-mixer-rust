"""UI-only palette and launcher icon discovery."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

PATH = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'bam-mixer-v0938'/'appearance.json'
THEMES = {
    'Estúdio': ('#15191F','#262D37','#54DFC1','Normal'),
    'Clássico': ('#1C1C1E','#303034','#70AAF4','Normal'),
    'Compacto': ('#101A26','#1D2B3B','#66B7FF','Compacto'),
    'Palco': ('#0C0C0E','#212126','#FFBA53','Amplo'),
    'Violeta': ('#1A1624','#2E253D','#CC9AFF','Normal'),
    'Claro': ('#E9EEF4','#FFFFFF','#146392','Normal'),
}
SIZES = ('Compacto','Normal','Amplo')
def color(value):
    return isinstance(value,str) and re.fullmatch('#[0-9a-fA-F]{6}',value)
def normalize(data):
    if not isinstance(data,dict):
        data={}
    profiles = dict(THEMES)
    user = {}
    extra=data.get('profiles')
    if isinstance(extra,dict):
        for name,values in extra.items():
            if (isinstance(name,str) and 0<len(name)<=36 and name not in THEMES and
                    isinstance(values,(list,tuple)) and len(values)==4 and
                    all(color(c) for c in values[:3]) and values[3] in SIZES):
                user[name]=tuple(values)
    profiles.update(user)
    selected=data.get('selected')
    if not isinstance(selected,str) or selected not in profiles:
        selected='Estúdio'
    colors=data.get('colors')
    if not isinstance(colors,dict):
        colors={}
    icons=data.get('icons')
    icons={k:v for k,v in icons.items() if isinstance(k,str) and isinstance(v,str) and len(v)<256} if isinstance(icons,dict) else {}
    return dict(icons=icons, selected=selected, profiles=user, colors={k:v for k,v in colors.items()
                if isinstance(k,str) and len(k)<=101 and color(v)})
def load():
    try:
        return normalize(json.loads(PATH.read_text()))
    except (OSError,ValueError):
        return normalize({})
def save(data):
    PATH.parent.mkdir(mode=0o700,exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile('w',dir=PATH.parent,delete=False) as f:
        try:
            json.dump(normalize(data), f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(f.name,PATH)
        finally:
            Path(f.name).unlink(missing_ok=True)
def palette(data):
    return {**THEMES,**data['profiles']}[data['selected']]
def channel_class(key):
    return 'strip-'+hashlib.sha256(key.encode()).hexdigest()[:20]
def ink(c):
    values=[int(c[i:i+2],16)/255 for i in (1,3,5)]
    y=sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
          for w,v in zip((.2126,.7152,.0722),values))
    return '#101318' if y>.19 else '#FAFAFC'
def stylesheet(data):
    bg,panel,accent,size=palette(data)
    fg,card=ink(bg),ink(panel)
    padding={'Compacto':5,'Normal':10,'Amplo':13}[size]
    css=f"""
    window.bam-channel-dialog {{background:#25262B;color:#F4F4F6;}}
    window.bam-channel-dialog .bam-popover-desc {{color:#D6D7DC;}}
    window.bam-window, .bam-stage, .bam-output-section {{background:{bg};color:{fg};}}
    .bam-top,.bam-foot,.bam-app-shelf,.bam-channel,.bam-output-grid,.bam-output-row,.bam-add-card {{background:{panel};color:{card};border-color:alpha({card},.22);}}
    .bam-channel {{padding:{padding}px;border-top:4px solid {accent};}}
    .bam-channel:hover,.bam-add-card:hover {{background:mix({panel},{card},.055);}}
    .bam-channel.bam-drop-ready {{background:mix({panel},{accent},.23);border-color:{accent};}}
    .bam-top .bam-title,.bam-channel .bam-app-label,.bam-channel .bam-number,.bam-channel .bam-fader-legend,
    .bam-output-grid .bam-output-name,.bam-output-grid .bam-master-value,.bam-add-title,
    .bam-output-grid .bam-output-icon,.bam-top .bam-icon-button,.bam-channel .bam-icon-button:not(:checked) {{color:{card};}}
    .bam-top .bam-version,.bam-foot .bam-foot-text,.bam-add-hint,.bam-output-grid .bam-output-meter-db {{color:alpha({card},.82);}}
    .bam-stage .bam-section-title,.bam-stage .bam-subtle,.bam-output-section .bam-section-title {{color:{fg};}}
    .bam-top .bam-online {{color:{'#147249' if card=='#101318' else '#70E6AF'};}}
    .bam-top .bam-offline,.bam-foot .bam-foot-error {{color:{'#A31F35' if card=='#101318' else '#FFB1A9'};}}
    .bam-channel.matrix-row {{padding:4px 9px;border-radius:8px;}}
    .matrix-row scale.bam-fader {{padding:5px 8px;}}
    .matrix-titles {{padding:0 10px;}}
    .matrix-row .bam-number {{font-size:12px;}}
    .bam-channel-app-icon {{padding:0;}}
    .matrix-row .bam-channel-header {{padding-bottom:0;}}
    .matrix-row .bam-icon-button {{min-width:20px;min-height:20px;padding:3px;}}
    scale.bam-fader highlight,scale.bam-master-scale highlight {{background:{accent};}}
    .bam-icon-button:checked,.bam-filter:checked {{background:{accent};color:{ink(accent)};border-color:{accent};}}
    """
    for key,c in data['colors'].items():
        selector='.bam-channel.'+channel_class(key)
        css+=f"""
        {selector} {{border-top-color:{c};background:mix({panel},{c},.09);}}
        {selector}:hover {{background:mix({panel},{c},.15);}}
        {selector}.bam-drop-ready {{border-color:{c};background:mix({panel},{c},.25);}}
        {selector} scale.bam-fader highlight {{background:{c};}}
        {selector} .bam-icon-button:checked {{background:{c};color:{ink(c)};border-color:{c};}}
        """
    return css

ALIASES={
 'zen':('app.zen_browser.zen','io.github.zen_browser.zen','zen-browser'),
 'zen-bin':('app.zen_browser.zen','zen-browser'), 'zen-browser':('app.zen_browser.zen','zen'),
 'discord':('com.discordapp.Discord','discord'), 'vlc':('org.videolan.VLC','vlc'),
 'obs':('com.obsproject.Studio','obs-studio'), 'obs-studio':('com.obsproject.Studio','obs'),
 'steam':('com.valvesoftware.Steam','steam'), 'steamwebhelper':('com.valvesoftware.Steam','steam'),
 'firefox':('org.mozilla.firefox','firefox'), 'spotify':('com.spotify.Client','spotify'),
 'chromium':('org.chromium.Chromium','chromium-browser'), 'chrome':('com.google.Chrome','google-chrome'),
 'vesktop':('dev.vencord.Vesktop','vesktop'), 'easyeffects':('com.github.wwmm.easyeffects',),
}
def normalized(key):
    return str(key).strip().casefold().removesuffix('.desktop')
def index_apps(infos):
    result={}
    for info in infos:
        try:
            icon=info.get_icon()
            if not icon: continue
            ident=normalized(info.get_id() or '')
            exe=normalized(os.path.basename(info.get_executable() or ''))
            names=[ident,exe,normalized(info.get_name() or ''),ident.split('.')[-1]]
            if hasattr(info,'get_startup_wm_class'):
                names.append(normalized(info.get_startup_wm_class() or ''))
            for rank,name in enumerate(names):
                if name and name not in ('flatpak','env','sh','bash','python3','electron') and (
                        name not in result or rank<result[name][0]):
                    result[name]=(rank,icon)
        except (AttributeError,TypeError,ValueError):
            continue
    return {k:v[1] for k,v in result.items()}
def candidates(key):
    name=normalized(key)
    yield name
    for alias in ALIASES.get(name,()):
        yield alias
    for group in ALIASES.values():
        for value in group:
            if normalized(value)==name:
                yield value
