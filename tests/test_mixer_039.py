"""Regressions for the integrated GTK4 mixer, without real audio or a display."""
import pathlib
import sys
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'backend'), str(ROOT/'ui'), str(ROOT)]
import core
import instalar
import layout
import bam_ui
import bam_output_devices as devices
import ui_preferences
import vlc_direct


class Mixer039(unittest.TestCase):
    def test_install_manifest_and_versions(self):
        instalar.verify()
        self.assertEqual(core.VERSION, bam_ui.VERSION)
        self.assertEqual(core.VERSION, instalar.VERSION)
        listed = {s.split('  ',1)[1] for s in (ROOT/'SHA256SUMS').read_text().splitlines()}
        for name in ['backend/plugins.py','backend/ladspa_host.py','backend/vlc_direct.py',
                     'ui/layout.py','ui/visual.py','bam.png','VERSION.txt']:
            self.assertIn(name, listed)

    def test_pages_cover_all_channels(self):
        for count in range(10):
            keys = list(range(count))
            for width,height in [(645,235),(900,450),(1200,620),(2400,880)]:
                for table in (True, False):
                    def page(n):
                        return layout.pages(keys,width,height,table,200,64 if table else 292,n)
                    _,total,cols,_,_ = page(0)
                    if table:
                        self.assertEqual(cols,1)
                    self.assertEqual([k for i in range(total) for k in page(i)[4]], keys)
                    self.assertEqual(page(99)[0],total-1)

    def test_view_preserves_link_ratio(self):
        data=ui_preferences.normalize(dict(schema=1,view='table',linked={'music':True},
                                          link_ratios={'music':[80,30]}))
        self.assertEqual(data['view'],'table')
        self.assertEqual(data['link_ratios']['music'],[80,30])

    def test_input_gain_only_changes_capture(self):
        name='alsa_input.usb-test.mono'
        with patch.object(devices,'list_microphones',return_value=[{'name':name}]), \
             patch.object(devices,'_call') as command, patch.object(devices,'read_microphone_volume',return_value=40):
            self.assertEqual(devices.set_capture_gain(name,40),40)
            for invalid in ('bam_music.monitor','alsa_input.unplugged'):
                with self.assertRaises(devices.DeviceInventoryError):
                    devices.set_capture_gain(invalid,30)
            command.assert_called_once_with(['pactl','set-source-volume',name,'40%'],timeout=4)

    def test_route_uses_assigned_slot(self):
        channel=dict(slot='chat',apps=['vlc'])
        config={'channels':{'speaker':channel}}
        self.assertEqual(vlc_direct.output(config),'bam_chat')
        channel['enabled']=False
        self.assertIsNone(vlc_direct.output(config))

    def test_retry_only_diverted_monitor(self):
        controller=core.Controller()
        current={'mon:chat':1,'mon:music':2}
        ids={'mon:chat':101,'mon:music':102}
        specs=core.module_specs('hdmi')
        table={mid:dict(name=specs[key][0],args=' '.join(k+'='+v for k,v in specs[key][1].items()))
               for key,mid in current.items()}
        rows={1:[dict(index=101,sink=130)],2:[dict(index=102,sink=126)]}
        def move(*args):
            rows[1][0]['sink']=126
        with patch.object(core,'module_table',return_value=table), patch.object(core.time,'sleep'), \
             patch.object(core,'sink_names',return_value={'hdmi':126}), \
             patch.object(core,'module_owner_streams',return_value=rows) as read, \
             patch.object(core,'pactl',side_effect=move) as command:
            controller._confirm_monitor(current,ids,specs,'hdmi')
            command.assert_called_once_with('move-sink-input','101','hdmi')
            self.assertEqual(read.call_count,5)
