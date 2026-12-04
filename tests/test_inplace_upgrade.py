"""Regression tests for the opt-in migration of an existing BAM installation."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "tools/bam-upgrade.py"
spec = importlib.util.spec_from_file_location("bam_upgrade", SOURCE)
up = importlib.util.module_from_spec(spec)
spec.loader.exec_module(up)


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        for name, value in {
            "HOME": home,
            "APP": home / ".local/share/bam-mixer-v0938",
            "STATE": home / ".local/state/bam-upgrade-v0938",
            "RECORD": home / ".local/state/bam-upgrade-v0938/upgrade-manifest.json",
            "BACKUP": home / ".local/state/bam-upgrade-v0938/previous-app",
        }.items():
            old = getattr(up, name)
            setattr(up, name, value)
            self.addCleanup(setattr, up, name, old)
        (up.APP / "backend").mkdir(parents=True)
        (up.APP / "ui").mkdir()
        (up.APP / "backend/server.py").write_text("old backend")
        (up.APP / "backend/manager.py").write_text("old manager")
        (up.APP / "ui/bam_ui.py").write_text("old UI")
        (up.APP / "VERSION").write_text("0.9.38.10\n")
        (up.APP / "extra.txt").write_text("private file kept in backup")
        self.patcher1 = patch.object(up.os, "geteuid", return_value=1000)
        self.patcher1.start()
        self.addCleanup(self.patcher1.stop)
        self.patcher2 = patch.object(up, "check_inactive", return_value=True)
        self.mock_stopped = self.patcher2.start()
        self.addCleanup(self.patcher2.stop)

    def test_preflight_existing_app(self):
        self.assertIn("backend/server.py", up.preflight())

    def test_upgrade_backup_and_rollback(self):
        self.assertEqual(up.upgrade(), 0)
        self.assertEqual((up.APP / "VERSION").read_text().strip(), up.VERSION)
        self.assertIn("0.9.38", (up.APP / "backend/core.py").read_text())
        self.assertEqual((up.BACKUP / "backend/server.py").read_text(), "old backend")
        self.assertEqual(up.rollback(), 0)
        self.assertEqual((up.APP / "backend/server.py").read_text(), "old backend")
        self.assertEqual((up.APP / "extra.txt").read_text(), "private file kept in backup")

    def test_upgrade_refuses_existing_backup(self):
        up.STATE.mkdir(parents=True)
        up.BACKUP.mkdir()
        with self.assertRaises(up.UpgradeError):
            up.preflight()

    def test_upgrade_refuses_modified_symlink(self):
        (up.APP / "extra.txt").unlink()
        (up.APP / "extra.txt").symlink_to(up.APP / "VERSION")
        with self.assertRaises(up.UpgradeError):
            up.preflight()

    def test_upgrade_refuses_running_backend(self):
        self.mock_stopped.side_effect = up.UpgradeError("running")
        with self.assertRaises(up.UpgradeError):
            up.preflight()

    def test_rollback_refuses_modified_update(self):
        up.upgrade()
        (up.APP / "ui/bam_ui.py").write_text("modified")
        with self.assertRaises(up.UpgradeError):
            up.rollback()
        self.assertEqual((up.BACKUP / "backend/server.py").read_text(), "old backend")

    def test_profiles_untouched(self):
        profile = up.HOME / ".config/bam-mixer-v0938/channels.json"
        profile.parent.mkdir(parents=True)
        profile.write_text('{"schema":1,"channels":{}}')
        up.upgrade()
        self.assertTrue(profile.is_file())
        up.rollback()
        self.assertEqual(json.loads(profile.read_text())["schema"], 1)


if __name__ == "__main__":
    unittest.main()
