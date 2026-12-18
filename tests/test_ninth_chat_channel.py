"""Ninth Chat channel must preserve legacy 8-channel audio and user profiles."""
import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import core
import manager


class ChatChannelTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        root = pathlib.Path(self.dir.name)
        for name, value in (
            ("CONFIG_DIR", root), ("CONFIG_PATH", root / "channels.json"),
        ):
            previous = getattr(manager, name)
            setattr(manager, name, value)
            self.addCleanup(setattr, manager, name, previous)

    def profile(self, slots):
        channels = {}
        for i, slot in enumerate(slots):
            channels["ch-test" + str(i)] = {
                "name": "My " + slot, "slot": slot, "enabled": True,
                "apps": ["steam"] if slot == "game" else [],
                "monitor_volume": 42 + i,
                "stream_volume": 73 - i, "stream_enabled": False,
            }
        data = {"schema": 1, "channels": channels}
        manager.CONFIG_PATH.write_text(json.dumps(data, indent=2))
        return data

    def test_existing_five_channels_unchanged(self):
        slots = ["browser", "music", "system", "game", "aux_1"]
        old = self.profile(slots)
        before_bytes = manager.CONFIG_PATH.read_bytes()
        self.assertTrue(manager.ensure_chat_channel())
        new = manager.load_config()["channels"]
        self.assertEqual(len(new), 6)
        for key, value in old["channels"].items():
            self.assertEqual(new[key], value)
        chat = next(x for x in new.values() if x["slot"] == "chat")
        self.assertEqual(chat["name"], "Chat")
        self.assertEqual(chat["apps"], [])
        self.assertEqual(chat["monitor_volume"], 100)
        backups = list(manager.CONFIG_DIR.glob("channels.before-chat-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), before_bytes)

    def test_full_old_pool_can_grow_to_nine(self):
        self.profile(manager.POOL_SLOTS[:-1])
        self.assertTrue(manager.ensure_chat_channel())
        self.assertEqual(len(manager.load_config()["channels"]), 9)

    def test_repeated_start_has_no_new_backup_or_writes(self):
        self.profile(manager.POOL_SLOTS[:-1])
        self.assertTrue(manager.ensure_chat_channel())
        before = manager.CONFIG_PATH.read_bytes()
        self.assertFalse(manager.ensure_chat_channel())
        self.assertEqual(manager.CONFIG_PATH.read_bytes(), before)
        self.assertEqual(len(list(manager.CONFIG_DIR.glob("channels.before-chat-*.json"))), 1)

    def test_sink_names_retains_original_eight(self):
        self.assertEqual(manager.POOL_SLOTS[:-1],
                         ("browser", "music", "system", "game", "aux_1",
                          "aux_2", "aux_3", "aux_4"))
        self.assertEqual(core.POOL["chat"], "bam_chat")

    def test_missing_chat_recovers_without_touching_other_eight(self):
        original = dict(zip(manager.POOL_SINKS.values(),range(50,59)))
        missing = dict(original)
        missing.pop("bam_chat")
        with patch.object(core, "sink_names", side_effect=[missing, missing, missing, original]), \
             patch.object(core, "module_table", return_value={}), \
             patch.object(core, "pactl") as call, patch.object(core.time, "sleep"):
            self.assertEqual(core.ensure_pool(), original)
            call.assert_called_once_with("load-module", "module-null-sink",
                                         "sink_name=bam_chat", "sink_properties=device.description=BAM_CHAT")

    def test_missing_an_original_sink_remains_blocking(self):
        known = dict(zip(list(core.POOL.values())[1:], range(50,58)))
        with patch.object(core, "sink_names", return_value=known), \
             patch.object(core, "module_table", return_value={}), \
             patch.object(core, "pactl") as call, patch.object(core.time, "sleep"), \
             patch.object(core.time, "monotonic", side_effect=[0,2]):
            with self.assertRaisesRegex(core.AudioError, "bam_browser"):
                core.ensure_pool()
            self.assertEqual(call.call_count, 1)

    def test_protected_app_remains_protected(self):
        self.profile(["game"])
        with self.assertRaises(ValueError):
            manager.assign_app("ch-test0", "gnome-shell")

    def test_existing_chat_slot_is_not_reassigned(self):
        self.profile(["browser", "chat"])
        self.assertFalse(manager.ensure_chat_channel())
        self.assertEqual(len(manager.load_config()["channels"]), 2)

    def test_ninth_card_no_modification_of_existing_associations(self):
        original = self.profile(["game"])
        manager.ensure_chat_channel()
        self.assertEqual(manager.load_config()["channels"]["ch-test0"]["apps"],
                         original["channels"]["ch-test0"]["apps"])

    def test_missing_chat_never_retargets_playing_app(self):
        self.profile(["chat"])
        manager.assign_app("ch-test0", "discord")
        controller = core.Controller()
        controller.target = "alsa_output.physical"
        stream = {"index": 101, "sink": 701, "owner_module": None,
                  "properties": {"application.id": "discord"}}
        sinks = {name: n for n, name in enumerate(
            list(core.POOL.values())[:-1], 100)}
        declared={88: {"name":"module-null-sink", "args":"sink_name=bam_chat"}}
        with patch.object(core, "sink_names", return_value=sinks), \
             patch.object(core, "module_table", return_value=declared), \
             patch.object(core, "json_list", return_value=[stream]), \
             patch.object(controller, "_move_playback") as moved, \
             patch.object(core, "pactl") as call, patch.object(core.time, "sleep"), \
             patch.object(core.time, "monotonic", side_effect=[0,2,3,5]):
            for forced in [set(), {"discord"}]:
                with self.assertRaisesRegex(core.AudioError, "bam_chat"):
                    controller.route_apps(force_members=forced)
            moved.assert_not_called()
            call.assert_not_called()

    def test_app_members_per_channel_remains_eight(self):
        self.assertEqual(manager.MAX_CHANNELS, 9)
        self.assertEqual(manager.MAX_APPS_PER_CHANNEL, 8)

    def test_chat_uses_independent_fixed_sink(self):
        keys = set(core.POOL.values())
        self.assertEqual(len(keys), 9)
        self.assertIn("bam_chat", keys)
        self.assertNotEqual(core.POOL["chat"], core.POOL["game"])


if __name__ == "__main__":
    unittest.main()
