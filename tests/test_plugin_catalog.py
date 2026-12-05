"""Plugin system: safe discovery, strict Linux-only catalog, chains and presets."""
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import plugins


class PluginsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.settings = self.root / "config/plugins.json"
        self.folder = self.root / "my-plugins"
        self.folder.mkdir()
        (self.folder / "sub").mkdir()
        (self.folder / "sub/reverb.so").write_bytes(b"library stub")
        (self.folder / "synth.clap").write_bytes(b"library stub")
        (self.folder / "echo.lv2").mkdir()
        (self.folder / "echo.lv2/manifest.ttl").write_text("dummy")
        (self.folder / "fx.vst3").mkdir()
        (self.folder / "windows.dll").write_bytes(b"rejected")

    def test_requires_chosen_folder(self):
        self.assertEqual(plugins.scan(self.settings), [])

    def test_recursive_linux_only_catalog(self):
        plugins.set_folder(self.folder, self.settings)
        found = plugins.scan(self.settings)
        self.assertEqual(set(p["format"] for p in found),
                         {"ladspa", "lv2", "clap", "vst3"})
        self.assertEqual(len(found), 4)
        self.assertTrue(all(p["status"].startswith("catalogado;") for p in found))

    def test_scan_never_follows_symlink(self):
        outside = self.root / "other"
        outside.mkdir()
        (outside / "private.so").write_bytes(b"private")
        (self.folder / "external").symlink_to(outside, target_is_directory=True)
        plugins.set_folder(self.folder, self.settings)
        self.assertEqual(len(plugins.scan(self.settings)), 4)

    def test_selected_folder_persists(self):
        value = plugins.set_folder(self.folder, self.settings)
        self.assertEqual(plugins.read(self.settings)["folder"], value)

    def test_refuse_nonexisting_or_symlink_folder(self):
        with self.assertRaises(plugins.PluginError):
            plugins.set_folder(self.root / "missing", self.settings)
        alias = self.root / "alias"
        alias.symlink_to(self.folder, target_is_directory=True)
        with self.assertRaises(plugins.PluginError):
            plugins.set_folder(alias, self.settings)

    def test_chain_is_bypassed_and_no_dsp(self):
        plugins.set_folder(self.folder, self.settings)
        chain = plugins.add("ch-chat", "ladspa:sub/reverb.so", self.settings)
        self.assertEqual(chain[0], {"plugin": "ladspa:sub/reverb.so", "bypass": True})
        self.assertFalse(plugins.status(self.settings)["dsp_enabled"])
        with self.assertRaisesRegex(plugins.PluginError, "DSP"):
            plugins.bypass("ch-chat", 0, False, self.settings)
        self.assertTrue(plugins.read(self.settings)["chains"]["ch-chat"][0]["bypass"])

    def test_reject_plugin_outside_selected_folder(self):
        plugins.set_folder(self.folder, self.settings)
        with self.assertRaises(plugins.PluginError):
            plugins.add("ch-chat", "ladspa:../../other/private.so", self.settings)

    def test_presets_roundtrip_bypassed(self):
        plugins.set_folder(self.folder, self.settings)
        plugins.add("ch-chat", "lv2:echo.lv2", self.settings)
        plugins.save_preset("ch-chat", "Stream Voice", self.settings)
        plugins.remove("ch-chat", 0, self.settings)
        self.assertEqual(plugins.load_preset("ch-chat", "Stream Voice", self.settings),
                         [{"plugin": "lv2:echo.lv2", "bypass": True}])

    def test_protected_config_and_channel_id(self):
        plugins.set_folder(self.folder, self.settings)
        with self.assertRaises(plugins.PluginError):
            plugins.add("gnome-shell", "lv2:echo.lv2", self.settings)
        alias = self.root / "redirect.json"
        alias.symlink_to(self.settings)
        with self.assertRaises(plugins.PluginError):
            plugins.read(alias)

    def test_chain_limit_and_order(self):
        plugins.set_folder(self.folder, self.settings)
        for _ in range(plugins.MAX_CHAIN):
            plugins.add("ch-chat", "lv2:echo.lv2", self.settings)
        with self.assertRaises(plugins.PluginError):
            plugins.add("ch-chat", "lv2:echo.lv2", self.settings)
        removed = plugins.remove("ch-chat", 0, self.settings)
        self.assertEqual(len(removed), plugins.MAX_CHAIN - 1)


if __name__ == "__main__":
    unittest.main()
