"""Plugin API uses existing channel identities and never touches audio graphs."""
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
import core


class PluginApiIsolationTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.folder=pathlib.Path(t.name)
        self.folder.joinpath("ladspa").mkdir()
        self.folder.joinpath("ladspa/eq.so").write_bytes(b"test")
        self.conf=self.folder/"plugins.json"
        rootpatch=patch.object(core.plugins,"settings_path",return_value=self.conf)
        rootpatch.start()
        self.addCleanup(rootpatch.stop)
        self.channels={"ch-game":{"name":"Game","slot":"game","apps":[]}}
        configpatch=patch.object(core,"current_config",
                                 return_value={"schema":1,"channels":self.channels})
        configpatch.start()
        self.addCleanup(configpatch.stop)

    def test_catalog_and_add_while_audio_methods_never_called(self):
        ctrl=core.Controller()
        with patch.object(ctrl,"route_apps") as route, \
             patch.object(ctrl,"reconcile_bridges") as bridges, \
             patch.object(core,"pactl") as pulse:
            ctrl.dispatch({"op":"plugins_folder","folder":str(self.folder)})
            status=ctrl.dispatch({"op":"plugins_status"})
            self.assertFalse(status["dsp_enabled"])
            self.assertEqual(len(status["plugins"]),1)
            chain=ctrl.dispatch({"op":"plugins_add","channel":"ch-game",
                                 "plugin_id":"ladspa:ladspa/eq.so"})
            self.assertEqual(chain[0]["bypass"],True)
            self.assertEqual(ctrl.dispatch({"op":"plugins_status"})["chains"]["ch-game"],chain)
            route.assert_not_called()
            bridges.assert_not_called()
            pulse.assert_not_called()

    def test_unknown_channel_rejected(self):
        ctrl=core.Controller()
        with self.assertRaisesRegex(ValueError,"Canal"):
            ctrl.dispatch({"op":"plugins_add","channel":"ch-absent","plugin_id":"lv2:fake.lv2"})

    def test_bypass_cannot_enable_unimplemented_dsp(self):
        ctrl=core.Controller()
        ctrl.dispatch({"op":"plugins_folder","folder":str(self.folder)})
        ctrl.dispatch({"op":"plugins_add","channel":"ch-game",
                       "plugin_id":"ladspa:ladspa/eq.so"})
        with self.assertRaises(core.plugins.PluginError):
            core.plugins.bypass("ch-game",0,False)

if __name__=="__main__":
    unittest.main()
