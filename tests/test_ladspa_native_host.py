"""Native LADSPA smoke tests: actual compiled plugin, offline DSP and failure isolation."""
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
import ladspa_host
import plugins


class LadspaNativeHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("gcc"):
            raise unittest.SkipTest("gcc unavailable to compile LADSPA fixture")
        cls.temp = tempfile.TemporaryDirectory()
        root = pathlib.Path(cls.temp.name)
        cls.library = root / "ladspa_test_gain.so"
        source = ROOT / "tests/fixtures/ladspa_test_gain.c"
        subprocess.run(["gcc", "-shared", "-fPIC", "-O2",
                        str(source), "-o", str(cls.library)],
                       check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        self.folder = self.root / "plugins"
        self.folder.mkdir()
        self.lib = self.folder / "test_gain.so"
        shutil.copyfile(self.library, self.lib)
        self.config = self.root / "plugins.json"
        self._config_mock = patch.object(plugins, "settings_path", return_value=self.config)
        self._config_mock.start()
        self.addCleanup(self._config_mock.stop)
        plugins.set_folder(self.folder)
        self.input = self.root / "input.wav"
        self.output = self.root / "rendered.wav"
        self.samples = [0, 1000, -2000, 14000, -14000, 25000, -25000, 0]
        with wave.open(str(self.input), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(48000)
            audio.writeframes(struct.pack("<8h", *self.samples))

    def test_native_gain_changes_samples_without_touching_source(self):
        original = self.input.read_bytes()
        result = ladspa_host.render("ladspa:test_gain.so", self.input, self.output,
                                    gain=0.5)
        self.assertEqual(result["host"], "ladspa-mono-offline")
        self.assertFalse(result["live_pipewire_modified"])
        self.assertEqual(self.input.read_bytes(), original)
        with wave.open(str(self.output), "rb") as audio:
            self.assertEqual(audio.getframerate(), 48000)
            frames = struct.unpack("<8h", audio.readframes(8))
        for actual, sample in zip(frames, self.samples):
            self.assertLessEqual(abs(actual - round(sample / 2)), 1)

    def test_different_gain_roundtrip(self):
        ladspa_host.render("ladspa:test_gain.so", self.input, self.output, gain=2.0)
        with wave.open(str(self.output), "rb") as audio:
            frames = struct.unpack("<8h", audio.readframes(8))
        self.assertEqual(frames[1], 2000)
        self.assertEqual(frames[2], -4000)
        self.assertEqual(frames[3], 28000)

    def test_missing_plugin_not_executed(self):
        with self.assertRaises(ladspa_host.HostError):
            ladspa_host.render("ladspa:missing.so", self.input, self.output)
        self.assertFalse(self.output.exists())

    def test_non_ladspa_rejected(self):
        with self.assertRaises(ladspa_host.HostError):
            ladspa_host.render("clap:processor.clap", self.input, self.output)

    def test_refuse_overwrite_source_or_output(self):
        with self.assertRaises(ladspa_host.HostError):
            ladspa_host.render("ladspa:test_gain.so", self.input, self.input)
        self.output.write_text("keep me")
        with self.assertRaises(ladspa_host.HostError):
            ladspa_host.render("ladspa:test_gain.so", self.input, self.output)
        self.assertEqual(self.output.read_text(), "keep me")

    def test_subprocess_timeout_leaves_no_output(self):
        with patch.object(ladspa_host.subprocess, "run",
                          side_effect=subprocess.TimeoutExpired("test", 0.01)):
            with self.assertRaisesRegex(ladspa_host.HostError, "prazo"):
                ladspa_host.render("ladspa:test_gain.so", self.input, self.output)
        self.assertFalse(self.output.exists())

    def test_subprocess_crash_leaves_no_output(self):
        result = subprocess.CompletedProcess(["worker"], -11, b"", b"segmentation fault")
        with patch.object(ladspa_host.subprocess, "run", return_value=result):
            with self.assertRaisesRegex(ladspa_host.HostError, "Host LADSPA falhou"):
                ladspa_host.render("ladspa:test_gain.so", self.input, self.output)
        self.assertFalse(self.output.exists())

    def test_live_bypass_remains_mandatory_after_offline_success(self):
        ladspa_host.render("ladspa:test_gain.so", self.input, self.output)
        plugins.add("ch-chat", "ladspa:test_gain.so")
        self.assertTrue(plugins.status()["chains"]["ch-chat"][0]["bypass"])
        self.assertFalse(plugins.status()["dsp_enabled"])
        with self.assertRaises(plugins.PluginError):
            plugins.bypass("ch-chat", 0, False)


if __name__ == "__main__":
    unittest.main()
