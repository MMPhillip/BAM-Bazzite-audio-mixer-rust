"""Native compiled LADSPA mono/stereo effects and explicit port parameters."""
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import plugins
import ladspa_host as host


class StereoLadspaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("gcc"):
            raise unittest.SkipTest("gcc unavailable")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.lib_dir = pathlib.Path(cls.tmp.name)
        for name in ("gain", "stereo"):
            subprocess.run(["gcc", "-shared", "-fPIC", "-O2",
                            str(ROOT / f"tests/fixtures/ladspa_test_{name}.c"),
                            "-o", str(cls.lib_dir / f"{name}.so")],
                           check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home = pathlib.Path(t.name)
        self.folder = self.home / "plugins"
        self.folder.mkdir()
        for name in ("gain", "stereo"):
            shutil.copyfile(self.lib_dir / f"{name}.so", self.folder / f"{name}.so")
        mock = patch.object(plugins, "settings_path",
                            return_value=self.home / "plugins.json")
        mock.start()
        self.addCleanup(mock.stop)
        plugins.set_folder(self.folder)
        self.input = self.home / "stereo.wav"
        self.output = self.home / "processed.wav"
        self.frames = [(1000, -2000), (5000, -7000), (12000, 2000), (0, -1000)]
        with wave.open(str(self.input), "wb") as audio:
            audio.setnchannels(2)
            audio.setsampwidth(2)
            audio.setframerate(48000)
            audio.writeframes(struct.pack("<8h", *(v for pair in self.frames for v in pair)))

    def samples(self):
        with wave.open(str(self.output), "rb") as audio:
            self.assertEqual(audio.getnchannels(), 2)
            self.assertEqual(audio.getframerate(), 48000)
            return list(zip(*[iter(struct.unpack("<8h", audio.readframes(4)))] * 2))

    def test_native_stereo_plugin_processes_two_channels_and_two_controls(self):
        old = self.input.read_bytes()
        result = host.render("ladspa:stereo.so", self.input, self.output,
                             gain=0.25, controls={"4": 0.5, "5": 0.125})
        self.assertEqual(result["channels"], 2)
        self.assertFalse(result["live_pipewire_modified"])
        for actual, orig in zip(self.samples(), self.frames):
            self.assertLessEqual(abs(actual[0] - orig[0] / 2), 1)
            self.assertLessEqual(abs(actual[1] - (orig[1] / 2 + 4096)), 2)
        self.assertEqual(old, self.input.read_bytes())

    def test_stereo_file_with_mono_plugin_uses_two_independent_instances(self):
        host.render("ladspa:gain.so", self.input, self.output, gain=0.5)
        for actual, orig in zip(self.samples(), self.frames):
            self.assertLessEqual(abs(actual[0] - orig[0] / 2), 1)
            self.assertLessEqual(abs(actual[1] - orig[1] / 2), 1)

    def test_no_extra_control_key_or_boolean_values(self):
        with self.assertRaisesRegex(host.HostError, "Controle"):
            host.render("ladspa:stereo.so", self.input, self.output,
                        controls={"63": 2.0})
        self.assertFalse(self.output.exists())
        with self.assertRaises(host.HostError):
            host.render("ladspa:stereo.so", self.input, self.output,
                        controls={"4": True})
        self.assertFalse(self.output.exists())

    def test_invalid_control_index_is_rejected_without_creating_output(self):
        for values in ({"../../bad": 2.0}, {"04": 1.0}, {"4": float("nan")}):
            with self.subTest(values=values), self.assertRaises(host.HostError):
                host.render("ladspa:stereo.so", self.input, self.output,
                            controls=values)
        self.assertFalse(self.output.exists())

    def test_stereo_host_crash_preserves_original(self):
        old = self.input.read_bytes()
        with patch.object(host.subprocess, "run", return_value=subprocess.CompletedProcess(
            ["worker"], -11, b"", b"segfault")):
            with self.assertRaises(host.HostError):
                host.render("ladspa:stereo.so", self.input, self.output)
        self.assertEqual(self.input.read_bytes(), old)
        self.assertFalse(self.output.exists())

    def test_original_mono_host_still_works(self):
        mono = self.home / "mono.wav"
        with wave.open(str(mono), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(48000)
            audio.writeframes(struct.pack("<2h", 2000, -2000))
        host.render("ladspa:gain.so", mono, self.output, gain=0.5)
        with wave.open(str(self.output), "rb") as audio:
            self.assertEqual(audio.getnchannels(), 1)
            self.assertEqual(struct.unpack("<2h", audio.readframes(2)),
                             (1000, -1000))


if __name__ == "__main__":
    unittest.main()
