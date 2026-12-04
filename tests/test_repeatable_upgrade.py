"""Repeatable update regression tests without PipeWire or user services."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "tools/bam-upgrade-repeatable.py"
spec = importlib.util.spec_from_file_location("bam_upgrade_repeatable", SOURCE)
up = importlib.util.module_from_spec(spec)
spec.loader.exec_module(up)


class RepeatableUpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        src = root / "source"
        (src / "backend").mkdir(parents=True)
        (src / "ui").mkdir()
        (src / "backend/server.py").write_text("new backend")
        (src / "ui/bam_ui.py").write_text("new ui")
        (src / "VERSION.txt").write_text("0.9.38.18\n")
        app = root / "installed"
        (app / "backend").mkdir(parents=True)
        (app / "ui").mkdir()
        (app / "backend/server.py").write_text("old backend")
        (app / "ui/bam_ui.py").write_text("old ui")
        (app / "VERSION").write_text("0.9.38.17\n")
        for name, path in {
            "BASE": src, "APP": app, "STATE": root / "state",
            "HISTORY": root / "state/transactions",
            "HEAD": root / "state/current.json",
        }.items():
            old = getattr(up, name)
            setattr(up, name, path)
            self.addCleanup(setattr, up, name, old)
        stub = patch.object(up, "stopped", return_value=None)
        stub.start()
        self.addCleanup(stub.stop)
        # Exercise the original 0.9.38.18 -> .19 fixture independent of
        # the repository's newer production release version.
        version_mock = patch.object(up, "VERSION", "0.9.38.18")
        version_mock.start()
        self.addCleanup(version_mock.stop)
        self.root = root

    def test_check_no_mutation(self):
        up.preflight()
        self.assertFalse(up.HISTORY.exists())
        self.assertEqual(up.version_of(up.APP), "0.9.38.17")

    def test_first_upgrade_and_rollback(self):
        self.assertEqual(up.perform_upgrade(), 0)
        self.assertEqual(up.version_of(up.APP), "0.9.38.18")
        self.assertEqual(up.read_head(), "0.9.38.18")
        self.assertEqual(up.perform_rollback(), 0)
        self.assertEqual(up.version_of(up.APP), "0.9.38.17")
        self.assertIsNone(up.read_head())
        self.assertTrue((up.HISTORY / "0.9.38.18/previous-app").is_dir())

    def test_legacy_backup_not_touched(self):
        up.STATE.mkdir(parents=True)
        (up.STATE / "previous-app").mkdir()
        (up.STATE / "previous-app/preserve.txt").write_text("do not touch")
        (up.STATE / "upgrade-manifest.json").write_text('{"version":"0.9.38.17"}')
        up.perform_upgrade()
        self.assertEqual((up.STATE / "previous-app/preserve.txt").read_text(), "do not touch")

    def test_two_consecutive_upgrades_and_stepwise_rollback(self):
        up.perform_upgrade()
        with patch.object(up, "VERSION", "0.9.38.19"):
            (up.BASE / "VERSION.txt").write_text("0.9.38.19\n")
            (up.BASE / "backend/server.py").write_text("newest backend")
            self.assertEqual(up.perform_upgrade(), 0)
            self.assertEqual(up.read_head(), "0.9.38.19")
            self.assertEqual(up.perform_rollback(), 0)
            self.assertEqual(up.read_head(), "0.9.38.18")
        self.assertEqual(up.version_of(up.APP), "0.9.38.18")
        self.assertEqual(up.perform_rollback(), 0)
        self.assertEqual(up.version_of(up.APP), "0.9.38.17")
        self.assertTrue((up.HISTORY / "0.9.38.19/previous-app").exists())

    def test_existing_transaction_refused(self):
        (up.HISTORY / up.VERSION).mkdir(parents=True)
        with self.assertRaises(up.UpgradeError):
            up.preflight()

    def test_rollback_refuses_modified_files(self):
        up.perform_upgrade()
        (up.APP / "backend/server.py").write_text("modified")
        with self.assertRaises(up.UpgradeError):
            up.perform_rollback()

    def test_rollback_with_regenerated_bytecode(self):
        up.perform_upgrade()
        cache = up.APP / "ui/__pycache__"
        cache.mkdir()
        (cache / "bam_ui.cpython-313.pyc").write_bytes(b"cache")
        self.assertEqual(up.perform_rollback(), 0)

    def test_head_integrity_rejects_modified_live_app(self):
        up.perform_upgrade()
        (up.APP / "ui/bam_ui.py").write_text("unexpected")
        with patch.object(up, "VERSION", "0.9.38.19"):
            (up.BASE / "VERSION.txt").write_text("0.9.38.19\n")
            with self.assertRaises(up.UpgradeError):
                up.preflight()

    def test_custom_profile_outside_app_unmodified(self):
        profile = self.root / "config/channels.json"
        profile.parent.mkdir()
        profile.write_text('{"schema":1,"channels":{}}')
        up.perform_upgrade()
        up.perform_rollback()
        self.assertEqual(json.loads(profile.read_text())["schema"], 1)


if __name__ == "__main__":
    unittest.main()
