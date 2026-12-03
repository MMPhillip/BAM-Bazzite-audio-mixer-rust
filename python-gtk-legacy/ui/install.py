#!/usr/bin/env python3
"""Install only the BAM GTK UI (with local backup/rollback). Never touches audio services."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import tempfile

VERSION = '0.9.31'
HOME = Path.home()
DEST = HOME / '.local/share/bam-rust/ui'
BACKUPS = HOME / '.local/share/bam-rust/ui-backups'
BIN = HOME / '.local/bin/bam-ui'
DESKTOP = HOME / '.local/share/applications/io.github.bam.AudioMixer.desktop'
SOURCES = ('bam_ui.py', 'bam_transport.py', 'viewmodel.py', 'ui_preferences.py', 'bam_meters.py', 'bam_meter_probe.py', 'bam_output_devices.py', 'bam_microphone_meter.py', 'drag_model.py', 'app_picker_model.py', 'app_events.py', 'interaction_state.py')


def atomic_copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=str(target.parent), delete=False) as temp:
        name = Path(temp.name)
    try:
        shutil.copy2(source, name)
        os.replace(name, target)
    finally:
        name.unlink(missing_ok=True)


def atomic_text(value, target, mode):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=str(target.parent), delete=False, mode='w', encoding='utf-8') as temp:
        temp.write(value)
        name = Path(temp.name)
    try:
        os.chmod(name, mode)
        os.replace(name, target)
    finally:
        name.unlink(missing_ok=True)


def backup_existing():
    existing = [(name, DEST / name) for name in SOURCES if (DEST / name).is_file()]
    # Include the legacy v0.6.1 UI even if it doesn't carry viewmodel.py.
    other = [('launcher', BIN), ('desktop', DESKTOP)]
    existing.extend((name, path) for name, path in other if path.is_file())
    if not existing:
        return None
    folder = BACKUPS / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    folder.mkdir(parents=True, exist_ok=False)
    for name, path in existing:
        shutil.copy2(path, folder / name)
    return folder


def rollback_folder(folder):
    if not folder.is_dir():
        raise FileNotFoundError('Backup inexistente: ' + str(folder))
    for name in SOURCES:
        old = folder / name
        dest = DEST / name
        if old.is_file():
            atomic_copy(old, dest)
        elif dest.exists():
            dest.unlink()
    for name, dest in [('launcher', BIN), ('desktop', DESKTOP)]:
        old = folder / name
        if old.is_file():
            atomic_copy(old, dest)
    print('UI restaurada do backup:', folder)
    print('Nenhum serviço de áudio foi reiniciado.')



def validate_sources():
    """Check the distributable UI source without touching the user's system."""
    source = Path(__file__).resolve().parent
    for name in SOURCES:
        item = source / name
        if not item.is_file() or item.is_symlink():
            raise FileNotFoundError('Fonte da interface ausente ou não regular: ' + name)
        compile(item.read_text(encoding='utf-8'), str(item), 'exec')
    return source


def check_installation():
    """Read-only preflight; deliberately does not require a running audio service."""
    source = validate_sources()
    targets = [DEST / name for name in SOURCES] + [BIN, DESKTOP]
    for path in targets:
        if path.is_symlink():
            raise RuntimeError('Destino é um link simbólico; verifique manualmente: ' + str(path))
    existing = [p for p in targets if p.exists()]
    print('BAM v0.9.31: pré-checagem da instalação da UI — SOMENTE LEITURA')
    print('Fontes Python válidas:', len(SOURCES), 'arquivos de', source)
    print('Instalação atual:', len(existing), 'arquivo(s) presentes entre', len(targets))
    print('Próxima instalação: fará backup dos arquivos existentes e instalará apenas a UI.')
    print('Motor de áudio, API, Stream, Monitor, canais e configurações: não serão alterados.')
    print('Para instalar voluntariamente: bash ./instalar-ui.sh')
    return 0


def verify_installation():
    """Compare the installed UI files to the source package; no modifications."""
    source = validate_sources()
    missing, different = [], []
    for name in SOURCES:
        target = DEST / name
        if not target.is_file() or target.is_symlink():
            missing.append(name)
        elif target.read_bytes() != (source / name).read_bytes():
            different.append(name)
    if not BIN.is_file() or BIN.is_symlink():
        missing.append('launcher')
    elif BIN.read_text(encoding='utf-8') != launcher_contents():
        different.append('launcher')
    if not DESKTOP.is_file() or DESKTOP.is_symlink():
        missing.append('desktop')
    elif DESKTOP.read_text(encoding='utf-8') != desktop_contents():
        different.append('desktop')
    print('BAM v0.9.31: verificação da interface instalada — SOMENTE LEITURA')
    if missing:
        print('Ausentes:', ', '.join(missing))
    if different:
        print('Diferentes do pacote:', ', '.join(different))
    if missing or different:
        print('A interface instalada não corresponde integralmente ao pacote.')
        return 1
    print('Todos os', len(SOURCES) + 2, 'arquivos da UI correspondem ao pacote.')
    print('Não afirma que o motor/API estejam atualizados; só verifica a UI instalada.')
    return 0


def launcher_contents():
    return '#!/usr/bin/env bash\nexec /usr/bin/python3 "$HOME/.local/share/bam-rust/ui/bam_ui.py" "$@"\n'


def desktop_contents():
    exe = str(BIN).replace('\\', '\\\\').replace('"', '\\"').replace('$', '\\$').replace('`', '\\`')
    return ('[Desktop Entry]\nType=Application\nName=BAM Mixer\n'
            'Comment=Monitor e Stream - mixer de canais BAM\nExec="' + exe + '"\n'
            'Icon=multimedia-volume-control\nTerminal=false\nCategories=AudioVideo;Audio;Mixer;\nStartupNotify=true\n')


def install():
    source = Path(__file__).resolve().parent
    for name in SOURCES:
        text = (source / name).read_text(encoding='utf-8')
        compile(text, str(source / name), 'exec')
    saved = backup_existing()
    try:
        DEST.mkdir(parents=True, exist_ok=True)
        for name in SOURCES:
            atomic_copy(source / name, DEST / name)
            (DEST / name).chmod(0o644)
        atomic_text('#!/usr/bin/env bash\nexec /usr/bin/python3 "$HOME/.local/share/bam-rust/ui/bam_ui.py" "$@"\n', BIN, 0o755)
        # Exec always points to the fixed, installed user launcher.
        exe = str(BIN).replace('\\', '\\\\').replace('"', '\\"').replace('$', '\\$').replace('`', '\\`')
        desktop = ('[Desktop Entry]\nType=Application\nName=BAM Mixer\n'
                   'Comment=Monitor e Stream - mixer de canais BAM\nExec="' + exe + '"\n'
                   'Icon=multimedia-volume-control\nTerminal=false\nCategories=AudioVideo;Audio;Mixer;\nStartupNotify=true\n')
        atomic_text(desktop, DESKTOP, 0o644)
    except Exception:
        if saved:
            rollback_folder(saved)
        raise
    print('BAM Mixer UI ' + VERSION + ' instalada no perfil do usuário.')
    print('Backup anterior:', saved if saved else 'nenhuma UI anterior')
    print('Abra o BAM Mixer no menu de aplicativos ou use:', BIN)
    print('Motor, API, OBS, perfis e serviços de áudio NÃO foram modificados.')


def uninstall():
    for path in (DESKTOP, BIN):
        path.unlink(missing_ok=True)
    for name in SOURCES:
        (DEST / name).unlink(missing_ok=True)
    print('UI removida. Serviços, canais e preferências preservados.')


def main():
    p = argparse.ArgumentParser(description='BAM Mixer UI ' + VERSION)
    g = p.add_mutually_exclusive_group()
    g.add_argument('--check', action='store_true', help='Pré-checagem somente leitura')
    g.add_argument('--verify', action='store_true', help='Compara os arquivos da UI instalada com este pacote')
    g.add_argument('--uninstall', action='store_true')
    g.add_argument('--rollback', action='store_true', help='Restaurar UI anterior salva no backup mais recente')
    a = p.parse_args()
    if a.check:
        return check_installation()
    elif a.verify:
        return verify_installation()
    elif a.uninstall:
        uninstall()
    elif a.rollback:
        candidates = sorted((p for p in BACKUPS.glob('*') if p.is_dir()), reverse=True)
        if not candidates:
            p.error('Não existe backup anterior da interface')
        rollback_folder(candidates[0])
    else:
        install()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
