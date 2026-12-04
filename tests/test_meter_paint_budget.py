"""Meter redrawing is based on actual rendered LED differences."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ui"))
from meter_paint_budget import led_count, visible_leds, needs_meter_redraw


class MeterPaintBudgetTests(unittest.TestCase):
    def test_led_count_matches_meter_draw_algorithm(self):
        self.assertEqual(led_count(0), 8)
        self.assertEqual(led_count(140), 20)
        self.assertEqual(led_count(800), 64)

    def test_no_repaint_inside_same_visible_led(self):
        self.assertFalse(needs_meter_redraw(0.50, 0.51, 140))

    def test_repaint_when_led_count_changes(self):
        self.assertTrue(needs_meter_redraw(0.50, 0.56, 140))

    def test_immediate_clear_to_silence(self):
        self.assertTrue(needs_meter_redraw(0.7, 0.0, 140))

    def test_unallocated_widget_does_not_queue_redraw(self):
        self.assertFalse(needs_meter_redraw(0.0, 0.7, 0))

    def test_vertical_meter_uses_same_visual_rule(self):
        self.assertEqual(visible_leds(1.0, 280), 40)
        self.assertEqual(visible_leds(0.0, 280), 0)


if __name__ == "__main__":
    unittest.main()
