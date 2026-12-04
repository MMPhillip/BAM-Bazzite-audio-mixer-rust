"""Portable BAM profile backup tests. No PipeWire or desktop required."""
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest.mock import patch

PATH = pathlib.Path(__file__).resolve().parents[1] / "tools" / "bam-backup.py"
spec = importlib.util.spec_from_file_location("bam_backup", PATH)
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


class PortableBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.config = self.root / "config"
        self.config.mkdir()
        original = backup.CONFIG
        backup.CONFIG = self.config
        self.addCleanup(setattr, backup, "CONFIG", original)
        self.channels = {"schema": 1, "channels": {
            "browser": {"name": "Navegador", "slot": "browser", "apps": ["zen"],
                        "monitor_volume": 65, "stream_volume": 45,
                        "enabled": True, "stream_enabled": False}
        }}
        (self.config / "channels.json").write_text(json.dumps(self.channels))
        (self.config / "audio.json").write_text(
            json.dumps({"masters": {"monitor": 75, "stream": 50},
                        "monitor_output": "auto"}))

    def test_export_and_validate(self):
        target = self.root / "profiles.zip"
        self.assertEqual(backup.exported(target), 0)
        contents = backup.inspect(target)
        self.assertEqual(json.loads(contents["channels.json"]), self.channels)
        self.assertIn("audio.json", contents)

    def test_no_overwrite_archive(self):
        target = self.root / "profiles.zip"
        backup.exported(target)
        with self.assertRaises(backup.BackupError):
            backup.exported(target)

    def test_restore_only_empty_directory(self):
        target = self.root / "profiles.zip"
        backup.exported(target)
        (self.config / "channels.json").unlink()
        (self.config / "audio.json").unlink()
        with patch.object(backup, "active_service", return_value=False):
            self.assertEqual(backup.restore(target, apply=True), 0)
        self.assertEqual(json.loads((self.config / "channels.json").read_text()), self.channels)

    def test_restore_refuses_existing_profiles(self):
        target = self.root / "profiles.zip"
        backup.exported(target)
        with self.assertRaises(backup.BackupError):
            backup.restore(target, apply=True)

    def test_restore_refuses_active_engine(self):
        target = self.root / "profiles.zip"
        backup.exported(target)
        (self.config / "channels.json").unlink()
        (self.config / "audio.json").unlink()
        with patch.object(backup, "active_service", return_value=True):
            with self.assertRaises(backup.BackupError):
                backup.restore(target, apply=True)
        self.assertFalse((self.config / "channels.json").exists())

    def test_bad_channel_slot_rejected(self):
        self.channels["channels"]["browser"]["slot"] = "unsafe"
        with self.assertRaises(backup.BackupError):
            backup.parse_config("channels.json", json.dumps(self.channels).encode())

    def test_symlink_refused(self):
        (self.config / "channels.json").unlink()
        (self.config / "channels.json").symlink_to(self.root / "outside")
        with self.assertRaises(backup.BackupError):
            backup.read_local("channels.json")


if __name__ == "__main__":
    unittest.main()
