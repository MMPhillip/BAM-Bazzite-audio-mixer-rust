"""Regression for duplicated PipeWire module IDs in owned.json."""
import importlib
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import core


class BridgeAliasTests(unittest.TestCase):
    def setUp(self):
        self.monitor = "alsa_output.usb-Headset.2"
        self.specs = core.module_specs(self.monitor)
        self.modules = {
            925: {"name":"module-loopback",
                  "args":"source=bam_browser.monitor sink=bam_stream_master_v1 "
                         "latency_msec=40 source_dont_move=true sink_dont_move=true"},
            928: {"name":"module-loopback",
                  "args":"source=bam_browser.monitor sink="+self.monitor+" "
                         "latency_msec=40 source_dont_move=true sink_dont_move=true"},
        }

    def test_exact_user_diagnostic_drops_only_mon_game_alias(self):
        old = {"mon:browser": 928, "mon:game": 925,
               "str:browser": 925}
        clean, removed = core.valid_owned_entries(old, self.specs, self.modules)
        self.assertEqual(removed, ["mon:game"])
        self.assertEqual(clean, {"mon:browser": 928, "str:browser": 925})
        self.assertEqual(old["mon:game"], 925)
        self.assertEqual(len(self.modules), 2)

    def test_ambiguous_duplicate_refused(self):
        with self.assertRaises(core.AudioError):
            core.valid_owned_entries({"mon:game": 111, "str:game": 111},
                                     self.specs, self.modules)

    def test_nonduplicate_reference_is_not_changed(self):
        old = {"mon:game": 925}
        self.assertEqual(core.valid_owned_entries(old, self.specs, self.modules),
                         (old, []))

    def test_unique_valid_pair_preserved(self):
        old = {"mon:browser": 928, "str:browser": 925}
        self.assertEqual(core.valid_owned_entries(old, self.specs, self.modules),
                         (old, []))

    def test_manifest_repair_has_exact_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "owned.json"
            old = {"owner":core.OWNER,"target":self.monitor,
                   "modules":{"mon:game":925, "str:browser":925}}
            with patch.object(core, "state_path", return_value=path):
                core.atomic(path, old)
                raw = path.read_bytes()
                backup = core.save_alias_repair(old, {"str:browser":925}, self.monitor)
                self.assertEqual(backup.read_bytes(), raw)
                self.assertEqual(core.safe_read(path)["modules"], {"str:browser":925})

    def test_refuse_changed_manifest_before_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "owned.json"
            old = {"owner":core.OWNER,"target":self.monitor,"modules":{"mon:game":925}}
            with patch.object(core, "state_path", return_value=path):
                core.atomic(path, {"owner":core.OWNER,"target":self.monitor,"modules":{}})
                with self.assertRaises(core.AudioError):
                    core.save_alias_repair(old, {}, self.monitor)
                self.assertEqual(list(path.parent.glob("*before-alias*")), [])


if __name__ == "__main__":
    unittest.main()
