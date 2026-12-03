"""Regression tests for the current Python/GTK4 frontend (no retired BAM Dual)."""
import os
import pathlib
import sys
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'ui'))
import bam_transport
import bam_meters
import bam_source_discovery

class FrontendIndependenceTests(unittest.TestCase):
    def test_socket_uses_current_runtime_fallback(self):
        with patch.dict(os.environ, {'XDG_RUNTIME_DIR':'', 'BAM_CONTROL_SOCKET':'', 'XDG_STATE_HOME':'/tmp/retired-bam'}):
            self.assertEqual(bam_transport.socket_path(),
                pathlib.Path(f'/run/user/{os.getuid()}/bam-mixer-v0938/control.sock'))
    def test_socket_allows_runtime_override(self):
        with patch.dict(os.environ, {'XDG_RUNTIME_DIR':'/tmp/test-runtime','BAM_CONTROL_SOCKET':''}):
            self.assertEqual(bam_transport.socket_path(),
                pathlib.Path('/tmp/test-runtime/bam-mixer-v0938/control.sock'))
    def test_explicit_socket_override(self):
        with patch.dict(os.environ, {'BAM_CONTROL_SOCKET':'/tmp/custom.sock'}):
            self.assertEqual(bam_transport.socket_path(),pathlib.Path('/tmp/custom.sock'))
    def test_meter_validates_real_stream_monitor(self):
        sinks=[{'name':'bam_stream_master_v1','index':44,'monitor_source':'bam_stream_master_v1.monitor'}]
        sources=[{'name':'bam_stream_master_v1.monitor','monitor_of_sink':44}]
        self.assertEqual(bam_source_discovery.sources_for_outputs({'stream':'bam_stream_master_v1'},sinks,sources),
            {'stream':'bam_stream_master_v1.monitor'})
    def test_meter_rejects_wrong_monitor_owner(self):
        sinks=[{'name':'bam_stream_master_v1','index':44}]
        sources=[{'name':'bam_stream_master_v1.monitor','monitor_of_sink_name':'foreign_sink'}]
        with self.assertRaises(bam_source_discovery.ProbeError):
            bam_source_discovery.sources_for_outputs({'stream':'bam_stream_master_v1'},sinks,sources)
    def test_meter_rejects_legacy_per_app_sink(self):
        self.assertFalse(bam_meters.channel_sink_name('example.app','bam_cm_example_app_12345678'))
        self.assertTrue(bam_meters.channel_sink_name('example.app','bam_browser'))
    def test_monitor_meter_follows_selected_physical_output(self):
        name = 'alsa_output.usb-Example_Headphones.analog-stereo'
        sinks = [{'name': name, 'index': 91, 'monitor_source': name + '.monitor'}]
        sources = [{'name': name + '.monitor', 'index': 92,
                    'monitor_of_sink_name': name}]
        with patch.object(bam_meters, 'run_readonly',
                          side_effect=[__import__('json').dumps(sinks),
                                       __import__('json').dumps(sources)]):
            self.assertEqual(bam_meters.discover_monitor_source(name),
                             {'monitor': name + '.monitor'})

    def test_monitor_meter_rejects_unrelated_or_missing_source(self):
        name = 'alsa_output.usb-Example_Headphones.analog-stereo'
        self.assertEqual(bam_meters.discover_monitor_source('bam_browser'), {})
        sinks = [{'name': name, 'index': 91}]
        sources = [{'name': name + '.monitor',
                    'monitor_of_sink_name': 'another_sink'}]
        with patch.object(bam_meters, 'run_readonly',
                          side_effect=[__import__('json').dumps(sinks),
                                       __import__('json').dumps(sources)]):
            self.assertEqual(bam_meters.discover_monitor_source(name), {})

    def test_master_monitor_selection_wakes_discovery(self):
        meter = bam_meters.MeterService(which=lambda _: None)
        meter.set_monitor_sink('alsa_output.test')
        self.assertEqual(meter.monitor_sink, 'alsa_output.test')
        self.assertTrue(meter.master_rescan_event.is_set())
        meter.master_rescan_event.clear()
        meter.set_monitor_sink('alsa_output.test')
        self.assertFalse(meter.master_rescan_event.is_set())
        meter.set_monitor_sink(None)
        self.assertIsNone(meter.monitor_sink)
        self.assertTrue(meter.master_rescan_event.is_set())

    def test_ui_runtime_does_not_reference_bamctl(self):
        for name in ('bam_transport.py','bam_meters.py','bam_output_devices.py',
                     'bam_source_discovery.py','bam_ui.py'):
            with self.subTest(module=name):
                self.assertNotIn('bamctl',(ROOT/'ui'/name).read_text().lower())
        self.assertFalse((ROOT/'ui'/'bam_meter_probe.py').exists())

if __name__=='__main__':unittest.main()
