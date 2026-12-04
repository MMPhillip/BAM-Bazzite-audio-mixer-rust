"""GUI setter regression tests without GTK or an active PipeWire session."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ui"))
from gtk_change_guard import (
    set_text_if_changed, set_tooltip_if_changed, set_active_if_changed,
    set_sensitive_if_changed, set_value_if_changed, set_class_if_changed,
)


class FakeWidget:
    def __init__(self):
        self.text = ""
        self.tooltip = None
        self.active = False
        self.sensitive = True
        self.value = 100.0
        self.classes = set()
        self.counts = {}

    def change(self, field, value):
        self.counts[field] = self.counts.get(field, 0) + 1
        setattr(self, field, value)

    def get_text(self):
        return self.text

    def set_text(self, value):
        self.change("text", value)

    def get_tooltip_text(self):
        return self.tooltip

    def set_tooltip_text(self, value):
        self.change("tooltip", value)

    def get_active(self):
        return self.active

    def set_active(self, value):
        self.change("active", value)

    def get_sensitive(self):
        return self.sensitive

    def set_sensitive(self, value):
        self.change("sensitive", value)

    def get_value(self):
        return self.value

    def set_value(self, value):
        self.change("value", value)

    def has_css_class(self, name):
        return name in self.classes

    def add_css_class(self, name):
        self.counts["css"] = self.counts.get("css", 0) + 1
        self.classes.add(name)

    def remove_css_class(self, name):
        self.counts["css"] = self.counts.get("css", 0) + 1
        self.classes.discard(name)


class GtkNoopGuardTests(unittest.TestCase):
    def test_text(self):
        w = FakeWidget()
        self.assertTrue(set_text_if_changed(w, "Canal"))
        self.assertFalse(set_text_if_changed(w, "Canal"))
        self.assertEqual(w.counts["text"], 1)

    def test_tooltip(self):
        w = FakeWidget()
        self.assertTrue(set_tooltip_if_changed(w, "Monitor"))
        self.assertFalse(set_tooltip_if_changed(w, "Monitor"))
        self.assertEqual(w.counts["tooltip"], 1)

    def test_toggle(self):
        w = FakeWidget()
        self.assertFalse(set_active_if_changed(w, False))
        self.assertTrue(set_active_if_changed(w, True))
        self.assertFalse(set_active_if_changed(w, True))
        self.assertEqual(w.counts["active"], 1)

    def test_sensitivity(self):
        w = FakeWidget()
        self.assertFalse(set_sensitive_if_changed(w, True))
        self.assertTrue(set_sensitive_if_changed(w, False))
        self.assertFalse(set_sensitive_if_changed(w, False))
        self.assertEqual(w.counts["sensitive"], 1)

    def test_value(self):
        w = FakeWidget()
        self.assertFalse(set_value_if_changed(w, 100))
        self.assertTrue(set_value_if_changed(w, 65))
        self.assertFalse(set_value_if_changed(w, 65))
        self.assertEqual(w.counts["value"], 1)

    def test_css_class(self):
        w = FakeWidget()
        self.assertFalse(set_class_if_changed(w, "bam-online", False))
        self.assertTrue(set_class_if_changed(w, "bam-online", True))
        self.assertFalse(set_class_if_changed(w, "bam-online", True))
        self.assertTrue(set_class_if_changed(w, "bam-online", False))
        self.assertEqual(w.counts["css"], 2)


if __name__ == "__main__":
    unittest.main()
