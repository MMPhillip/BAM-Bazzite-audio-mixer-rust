"""Tests for the conservative unified fresh installer (no system mutations)."""
import importlib.util
import pathlib
import tempfile
import unittest
from unittest.mock import patch

SOURCE = pathlib.Path(__file__).resolve().parents[1] / "tools/bam-deploy.py"
spec = importlib.util.spec_from_file_location("bam_deploy", SOURCE)
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class DeployTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = pathlib.Path(t.name)
        self.root = root
        changes = {
            "HOME": root,
            "CONFIG": root / ".config",
            "DATA": root / ".local/share",
            "STATE": root / ".local/state",
            "APP": root / ".local/share/bam-mixer-v0938",
            "POOL": root / ".config/pipewire/pipewire-pulse.conf.d/96-bam-fixed-sinks.conf",
            "UNIT": root / ".config/systemd/user/bam-mixer-v0938.service",
            "LAUNCHER": root / ".local/bin/bam-mixer-v0938",
            "DESKTOP": root / ".local/share/applications/io.github.bam.AudioMixer.v0938.desktop",
            "AUTOSTART": root / ".config/autostart/io.github.bam.AudioMixer.v09389-after-login.desktop",
            "STARTUP": root / ".local/share/bam-startup-v09389/startup.py",
            "MANIFEST": root / ".local/state/bam-unified-installer/manifest.json",
        }
        for key, value in changes.items():
            previous = getattr(deploy, key)
            setattr(deploy, key, value)
            self.addCleanup(setattr, deploy, key, previous)
        self.mock_enabled = patch.object(deploy, "unit_enabled", return_value=False)
        self.mock_legacy = patch.object(deploy, "active_legacy", return_value=[])
        self.mock_cmd = patch.object(deploy, "command")
        self.mock_root = patch.object(deploy.os, "geteuid", return_value=1000)
        for target in (self.mock_enabled, self.mock_legacy, self.mock_root):
            target.start()
            self.addCleanup(target.stop)
        self.patcher = self.mock_cmd.start()
        self.addCleanup(self.mock_cmd.stop)
        self.patcher.return_value.returncode = 0
        self.patcher.return_value.stdout = "inactive"

    def test_clean_check(self):
        self.assertTrue(deploy.preflight())

    def test_occupied_install_refused(self):
        deploy.APP.mkdir(parents=True)
        with self.assertRaises(deploy.InstallError):
            deploy.preflight()

    def test_symlink_destination_refused(self):
        deploy.LAUNCHER.parent.mkdir(parents=True)
        deploy.LAUNCHER.symlink_to(self.root / "fake")
        with self.assertRaises(deploy.InstallError):
            deploy.preflight()

    def test_legacy_active_refused(self):
        with patch.object(deploy, "active_legacy", return_value=["bam-audio.service"]):
            with self.assertRaises(deploy.InstallError):
                deploy.preflight()

    def test_fresh_install_and_rollback(self):
        self.assertEqual(deploy.apply(), 0)
        self.assertTrue(deploy.APP.is_dir())
        self.assertTrue(deploy.POOL.is_file())
        self.assertTrue(deploy.AUTOSTART.is_file())
        self.assertTrue(deploy.MANIFEST.is_file())
        self.assertEqual(deploy.rollback(), 0)
        self.assertFalse(deploy.APP.exists())
        self.assertFalse(deploy.POOL.exists())
        self.assertFalse(deploy.MANIFEST.exists())

    def test_changed_file_blocks_rollback(self):
        deploy.apply()
        deploy.LAUNCHER.write_text("changed")
        with self.assertRaises(deploy.InstallError):
            deploy.rollback()
        self.assertTrue(deploy.APP.exists())

    def test_user_profiles_never_removed(self):
        profile = deploy.CONFIG / "bam-mixer-v0938/channels.json"
        profile.parent.mkdir(parents=True)
        profile.write_text('{"schema":1,"channels":{}}')
        deploy.apply()
        deploy.rollback()
        self.assertTrue(profile.exists())


if __name__ == "__main__":
    unittest.main()
