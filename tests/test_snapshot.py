import ast
import pathlib
import re
import unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]

class SnapshotIntegrity(unittest.TestCase):
    def test_current_source_syntax(self):
        for folder in ('backend','ui','pool','startup','tools'):
            for file in (ROOT/folder).rglob('*.py'):
                with self.subTest(file=str(file)):
                    ast.parse(file.read_text(encoding='utf-8'))

    def test_generic_monitor(self):
        core=(ROOT/'backend/core.py').read_text(encoding='utf-8')
        self.assertIn('resolve_monitor_output',core)
        self.assertIn('eligible_outputs',core)
        for forbidden in ('Logitech_G_series_G435','application.process.binary == "zen"'):
            self.assertNotIn(forbidden,core)

    def test_direct_bridges_and_source(self):
        core=(ROOT/'backend/core.py').read_text(encoding='utf-8')
        ui=(ROOT/'ui/bam_meters.py').read_text(encoding='utf-8')
        self.assertIn('bam_stream_master_v1',core)
        self.assertIn('bam_stream_master_v1',ui)
        self.assertIn('BUSES = (MASTER_STR,)',core)

    def test_no_specific_app_aliases(self):
        manager=(ROOT/'backend/manager.py').read_text(encoding='utf-8')
        frontend=(ROOT/'ui/bam_ui.py').read_text(encoding='utf-8')
        self.assertIn('ALIAS = {}',manager)
        self.assertIn('PLAYBACK_ALIAS = {}',manager)
        self.assertNotIn('APP_DESKTOP_IDS',frontend)

    def test_bounded_cold_login_bridge_recovery(self):
        server=(ROOT/'backend/server.py').read_text(encoding='utf-8')
        self.assertIn('cold_login_deadline = time.monotonic() + 90.0', server)
        self.assertIn('next_cold_login_probe = time.monotonic() + 2.0', server)
        self.assertIn('controller.refresh_monitor_target()', server)
        self.assertIn('controller.route_apps()', server)
        self.assertIn('now < cold_login_deadline', server)

    def test_postlogin(self):
        startup=(ROOT/'startup/startup.py').read_text(encoding='utf-8')
        self.assertIn('after-login',startup)
        self.assertIn('ensure_api',startup)

if __name__=='__main__':unittest.main()
