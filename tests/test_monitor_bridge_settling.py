"""Bounded delayed loopback destination verification without unsafe routing."""
import pathlib
import sys
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import core


class DestinationSettlingTests(unittest.TestCase):
    def setUp(self):
        self.destination = "alsa_output.usb-Test_Headset"
        self.spec = core.expected("loop", "bam_browser", self.destination)
        self.module = {"name": self.spec[0], "args": " ".join(
            k + "=" + v for k, v in self.spec[1].items())}
        self.module_patch = patch.object(core, "module_table",
                                         return_value={925: self.module})
        self.names_patch = patch.object(core, "sink_names",
                                        return_value={self.destination: 86})
        self.sleep_patch = patch.object(core.time, "sleep", return_value=None)
        self.module_patch.start()
        self.names_patch.start()
        self.sleep_patch.start()
        self.addCleanup(self.module_patch.stop)
        self.addCleanup(self.names_patch.stop)
        self.addCleanup(self.sleep_patch.stop)

    def test_transient_wrong_sink_then_correct(self):
        with patch.object(core, "module_owner_streams", side_effect=[
            {925: [{"index": 100, "sink": 90}]},
            {925: [{"index": 100, "sink": 86}]},
        ]) as streams:
            result = core.verified_bridge_stream(925, self.spec, "mon:browser novo")
        self.assertEqual(result["index"], 100)
        self.assertEqual(streams.call_count, 2)

    def test_correct_destination_immediate(self):
        with patch.object(core, "module_owner_streams",
                          return_value={925: [{"index": 100, "sink": 86}]}) as streams:
            result = core.verified_bridge_stream(925, self.spec, "mon:browser")
        self.assertEqual(result["sink"], 86)
        self.assertEqual(streams.call_count, 1)

    def test_persistent_wrong_sink_fails_closed(self):
        with patch.object(core, "module_owner_streams",
                          return_value={925: [{"index": 100, "sink": 90}]}), \
             patch.object(core.time, "monotonic", side_effect=[0, 0, 2]):
            with self.assertRaisesRegex(core.AudioError,
                                        "esperado=86, observado=90"):
                core.verified_bridge_stream(925, self.spec, "mon:browser novo",
                                            timeout=1.0)

    def test_unknown_index_fails_immediately(self):
        with patch.object(core, "module_owner_streams",
                          return_value={925: [{"index": "100", "sink": 86}]}):
            with self.assertRaisesRegex(core.AudioError, "identificador válido"):
                core.verified_bridge_stream(925, self.spec, "mon:browser")

    def test_multiple_streams_are_never_accepted(self):
        with patch.object(core, "module_owner_streams",
                          return_value={925: [{"index": 100, "sink": 86},
                                              {"index": 101, "sink": 90}]}):
            with self.assertRaisesRegex(core.AudioError, "múltiplos fluxos"):
                core.verified_bridge_stream(925, self.spec, "mon:browser")

    def test_module_identity_changes_mid_wait(self):
        with patch.object(core, "module_owner_streams",
                          return_value={925: [{"index": 100, "sink": 90}]}), \
             patch.object(core, "module_table", side_effect=[
                 {925: self.module},
                 {925: self.module},
                 {925: {"name": "module-null-sink", "args": ""}},
             ]):
            with self.assertRaisesRegex(core.AudioError, "mudou de identidade"):
                core.verified_bridge_stream(925, self.spec, "mon:browser novo")


if __name__ == "__main__":
    unittest.main()
