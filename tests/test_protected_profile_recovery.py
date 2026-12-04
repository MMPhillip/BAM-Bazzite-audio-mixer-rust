"""Regression: saved GNOME/internal app membership must not kill BAM API."""
import importlib
import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import manager


class ProfileRepairTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = pathlib.Path(temp.name)
        config = self.base / "channels.json"
        for attr, value in [("CONFIG_PATH", config), ("CONFIG_DIR", self.base)]:
            old = getattr(manager, attr)
            setattr(manager, attr, value)
            self.addCleanup(setattr, manager, attr, old)

    def config(self, apps):
        obj = {"schema": 1, "channels": {
            "ch-game": {"name": "Game", "slot": "game", "enabled": True,
                        "monitor_volume": 70, "stream_volume": 42,
                        "apps": apps},
            "ch-music": {"name": "Music", "slot": "music", "apps": ["vlc"]},
        }}
        manager.CONFIG_PATH.write_text(json.dumps(obj), encoding="utf-8")
        return obj

    def test_exact_gnome_shell_case_preserves_other_members_and_faders(self):
        original = self.config(["steam", "wine64-preloader", "gnome-shell"])
        removed = manager.repair_protected_members()
        self.assertEqual(removed, {"ch-game": ["gnome-shell"]})
        result = json.loads(manager.CONFIG_PATH.read_text())
        self.assertEqual(result["channels"]["ch-game"]["apps"], ["steam", "wine64-preloader"])
        for attr in ("name", "slot", "enabled", "monitor_volume", "stream_volume"):
            self.assertEqual(result["channels"]["ch-game"][attr],
                             original["channels"]["ch-game"][attr])
        self.assertEqual(result["channels"]["ch-music"], original["channels"]["ch-music"])
        self.assertEqual(manager.member_owners(result)["wine64-preloader"], "ch-game")
        backups = list(self.base.glob("channels.before-protected-fix-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text()), original)

    def test_idempotent_without_extra_backup(self):
        self.config(["steam", "gnome-shell"])
        manager.repair_protected_members()
        self.assertEqual(manager.repair_protected_members(), {})
        self.assertEqual(len(list(self.base.glob("channels.before-protected-fix-*.json"))), 1)

    def test_valid_profile_is_never_rewritten(self):
        self.config(["steam"])
        previous = manager.CONFIG_PATH.read_bytes()
        self.assertEqual(manager.repair_protected_members(), {})
        self.assertEqual(manager.CONFIG_PATH.read_bytes(), previous)
        self.assertFalse(list(self.base.glob("channels.before-protected-fix-*.json")))

    def test_protected_channel_identity_refused_without_change(self):
        original = self.config(["vlc"])
        obj = json.loads(manager.CONFIG_PATH.read_text())
        obj["channels"]["gnome-shell"] = obj["channels"].pop("ch-game")
        manager.CONFIG_PATH.write_text(json.dumps(obj))
        before = manager.CONFIG_PATH.read_bytes()
        with self.assertRaises(ValueError):
            manager.repair_protected_members()
        self.assertEqual(manager.CONFIG_PATH.read_bytes(), before)

    def test_other_invalid_duplicate_members_still_fail_closed(self):
        self.config(["steam", "steam", "gnome-shell"])
        before = manager.CONFIG_PATH.read_bytes()
        with self.assertRaises(ValueError):
            manager.repair_protected_members()
        self.assertEqual(manager.CONFIG_PATH.read_bytes(), before)

    def test_backup_failure_must_not_rewrite_profile(self):
        self.config(["gnome-shell"])
        before = manager.CONFIG_PATH.read_bytes()
        with patch.object(manager.os, "open", side_effect=PermissionError("backup denied")):
            with self.assertRaises(PermissionError):
                manager.repair_protected_members()
        self.assertEqual(manager.CONFIG_PATH.read_bytes(), before)

    def test_future_assignments_to_protected_apps_remain_forbidden(self):
        self.config(["steam"])
        with self.assertRaisesRegex(ValueError, "Protected/internal"):
            manager.assign_app("ch-game", "gnome-shell")
        self.assertEqual(json.loads(manager.CONFIG_PATH.read_text())
                         ["channels"]["ch-game"]["apps"], ["steam"])

    def test_import_sanitizer_does_not_change_original(self):
        original = self.config(["gnome-shell", "steam"])
        cleaned, removed = manager.remove_protected_members(original)
        self.assertEqual(removed["ch-game"], ["gnome-shell"])
        self.assertEqual(original["channels"]["ch-game"]["apps"], ["gnome-shell", "steam"])
        self.assertEqual(cleaned["channels"]["ch-game"]["apps"], ["steam"])


if __name__ == "__main__":
    unittest.main()
