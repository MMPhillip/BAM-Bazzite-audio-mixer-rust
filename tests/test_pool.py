import importlib.util
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('bam_pipewire_staged', ROOT / 'pool' / 'instalar-pool.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def cp(args, text='', code=0):
    return CompletedProcess(args, code, text, '' if code == 0 else text)


class StagedPipeWirePoolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = Path(self.tmp.name) / '.config'
        self.env = patch.dict(os.environ, {'XDG_CONFIG_HOME': str(self.cfg)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.uid = patch.object(mod.os, 'geteuid', return_value=1000)
        self.uid.start()
        self.addCleanup(self.uid.stop)
        self.calls = []
        self.devices = {
            'alsa_output.usb-example.analog-stereo',
            'alsa_output.pci-hdmi-stereo',
        }
        self.active = set()
        self.listed_timers = []
        self.enabled = set()
        self.run_patch = patch.object(mod, 'run', side_effect=self.fake_run)
        self.run_patch.start()
        self.addCleanup(self.run_patch.stop)
        self.target = mod.config_dir() / mod.FILENAME

    def fake_run(self, *args, timeout=6):
        self.calls.append(args)
        if args[:3] == ('pactl', 'list', 'short'):
            return cp(args, '\n'.join(f'{i}\t{name}\tPipeWire' for i,name in enumerate(sorted(self.devices),1)))
        if args == ('pactl', 'get-default-sink'):
            return cp(args, 'alsa_output.usb-example.analog-stereo\n')
        if 'list-units' in args:
            return cp(args, '')
        if 'list-unit-files' in args:
            return cp(args, '\n'.join(f'{unit} enabled enabled' for unit in sorted(self.enabled)))
        if 'list-timers' in args:
            return cp(args, '\n'.join(self.listed_timers))
        if 'is-active' in args:
            name = args[-1]
            return cp(args, 'active\n' if name in self.active else 'inactive\n', 0 if name in self.active else 3)
        return cp(args, 'unexpected', 1)

    def silent(self, fn, *args):
        with redirect_stdout(io.StringIO()) as out:
            res = fn(*args)
        return res, out.getvalue()

    def test_exact_nine_names(self):
        self.assertEqual(len(mod.NAMES), 9)
        self.assertEqual(len(set(mod.NAMES)), 8)
        self.assertEqual(mod.NAMES, ('bam_browser','bam_music','bam_system','bam_game','bam_aux_1','bam_aux_2','bam_aux_3','bam_aux_4','bam_chat'))

    def test_config_has_nine_modules_and_no_bridges(self):
        data = mod.generated_config()
        self.assertIn('pulse.cmd = [', data)
        self.assertEqual(data.count('cmd = "load-module"'), 9)
        self.assertEqual(data.count('module-null-sink'), 10) # one explanatory comment
        self.assertNotIn('module-loopback', data)
        self.assertNotIn('module-remap', data)
        for n in mod.NAMES:
            self.assertEqual(data.count('sink_name='+n+' '), 1)

    def test_check_clean_passes_without_file_changes(self):
        (ok, already), text = self.silent(mod.check, self.target)
        self.assertTrue(ok)
        self.assertFalse(already)
        self.assertFalse(self.target.exists())
        self.assertIn('APROVADA', text)

    def test_check_refuses_active_bam_service(self):
        self.active = {'bam-rust-channel-manager.service'}
        (ok,_), text = self.silent(mod.check, self.target)
        self.assertFalse(ok)
        self.assertIn('bam-rust-channel-manager', text)

    def test_check_refuses_active_bam_timer(self):
        self.active = {'bam-rust-native-restore-retry.timer'}
        self.listed_timers = ['- - - bam-rust-native-restore-retry.timer bam-rust-native-restore.service']
        (ok,_), text = self.silent(mod.check, self.target)
        self.assertFalse(ok)
        self.assertIn('bam-rust-native-restore-retry.timer', text)

    def test_check_refuses_disabled_now_but_enabled_on_boot(self):
        self.enabled = {'bam-rust-channel-manager.service'}
        (ok,_), text = self.silent(mod.check, self.target)
        self.assertFalse(ok)
        self.assertIn('habilitado no login', text)

    def test_inactive_bam_timer_is_not_a_blocker(self):
        self.listed_timers = ['- - - bam-rust-native-restore-retry.timer bam-rust-native-restore.service']
        (ok,_), _ = self.silent(mod.check, self.target)
        self.assertTrue(ok)

    def test_refuses_running_virtual_sinks(self):
        self.devices.add('bam_browser')
        (ok,_), text = self.silent(mod.check, self.target)
        self.assertFalse(ok)
        self.assertIn('duplicação', text)

    def test_refuses_other_virtual_conf(self):
        p = self.cfg / 'pipewire' / 'pipewire-pulse.conf.d' / 'other.conf'
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('pulse.cmd = [ { cmd = "load-module" args = "module-null-sink sink_name=bam_music" } ]')
        (ok,_), txt = self.silent(mod.check, self.target)
        self.assertFalse(ok)
        self.assertIn('other.conf', txt)

    def test_refuses_to_overwrite_user_file(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_text('user custom contents')
        res, _ = self.silent(mod.apply, self.target)
        self.assertEqual(res, 2)
        self.assertEqual(self.target.read_text(), 'user custom contents')

    def test_apply_only_writes_file_without_mutating_pulse(self):
        res, txt = self.silent(mod.apply, self.target)
        self.assertEqual(res, 0)
        self.assertTrue(self.target.is_file())
        self.assertEqual(self.target.read_text(), mod.generated_config())
        self.assertIn('NENHUM serviço reiniciado', txt)
        for cmd in self.calls:
            self.assertFalse(any(term in cmd for term in ('restart','stop','start','load-module','unload-module','enable','disable')))

    def test_apply_idempotent(self):
        self.silent(mod.apply, self.target)
        before = self.target.stat().st_mtime_ns
        r,txt = self.silent(mod.apply, self.target)
        self.assertEqual(r, 0)
        self.assertEqual(self.target.stat().st_mtime_ns, before)
        self.assertIn('Nada a fazer', txt)

    def test_rollback_removes_only_owned(self):
        self.silent(mod.apply, self.target)
        r,_ = self.silent(mod.rollback, self.target)
        self.assertEqual(r, 0)
        self.assertFalse(self.target.exists())

    def test_rollback_refuses_modified_config(self):
        self.silent(mod.apply, self.target)
        self.target.write_text(mod.generated_config()+'\n# changed')
        r,_ = self.silent(mod.rollback, self.target)
        self.assertEqual(r,2)
        self.assertTrue(self.target.exists())

    def test_symlink_is_refused(self):
        self.target.parent.mkdir(parents=True)
        original = Path(self.tmp.name)/'myfile.conf'
        original.write_text('hands off')
        self.target.symlink_to(original)
        r,_=self.silent(mod.apply, self.target)
        self.assertEqual(r,2)
        self.assertEqual(original.read_text(),'hands off')

    def test_verify_reports_8(self):
        self.silent(mod.apply, self.target)
        self.devices.update(mod.NAMES)
        r,txt=self.silent(mod.verify, self.target)
        self.assertEqual(r,0)
        self.assertIn('9/9',txt)

    def test_verify_reports_0(self):
        self.silent(mod.apply, self.target)
        r,txt=self.silent(mod.verify, self.target)
        self.assertEqual(r,1)
        self.assertIn('0/9',txt)

    def test_rejects_root_for_apply(self):
        with patch.object(mod.os,'geteuid',return_value=0):
            r,txt=self.silent(mod.apply,self.target)
        self.assertEqual(r,2)
        self.assertIn('sem sudo',txt)


if __name__ == '__main__':
    unittest.main()
