"""The ninth Chat sink is additive: no live PipeWire mutations."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bam_chat_sink",
                                              ROOT / "tools/bam-enable-chat.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

BASE_SINKS = ("bam_browser", "bam_music", "bam_system", "bam_game",
              "bam_aux_1", "bam_aux_2", "bam_aux_3", "bam_aux_4")


class ChatSinkInstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        env = patch.dict(os.environ, {"XDG_CONFIG_HOME": str(root)})
        env.start()
        self.addCleanup(env.stop)
        uid = patch.object(mod.os, "geteuid", return_value=1000)
        uid.start()
        self.addCleanup(uid.stop)
        self.folder = mod.pool_dir()
        self.folder.mkdir(parents=True)
        self.original = self.folder / "96-bam-fixed-sinks.conf"
        self.original.write_text("\n".join("sink_name=" + s for s in BASE_SINKS))
        self.target = self.folder / mod.FILENAME
        self.original_bytes = self.original.read_bytes()

    def test_install_only_extra_file_and_leave_eight_untouched(self):
        self.assertEqual(mod.inspect(self.target), "ready")
        self.assertEqual(mod.install(self.target), 0)
        self.assertEqual(self.target.read_text(), mod.CONFIG)
        self.assertEqual(self.original.read_bytes(), self.original_bytes)

    def test_idempotent_without_duplicate_chat_sink(self):
        mod.install(self.target)
        self.assertEqual(mod.install(self.target), 0)
        self.assertEqual(mod.inspect(self.target), "installed")

    def test_missing_original_pool_rejected(self):
        self.original.unlink()
        with self.assertRaises(mod.ChatPoolError):
            mod.install(self.target)
        self.assertFalse(self.target.exists())

    def test_refuse_conflicting_chat_declaration(self):
        (self.folder / "90-other.conf").write_text("sink_name=bam_chat")
        with self.assertRaises(mod.ChatPoolError):
            mod.install(self.target)
        self.assertFalse(self.target.exists())

    def test_refuse_editing_an_existing_chat_file(self):
        self.target.write_text("user file")
        with self.assertRaises(mod.ChatPoolError):
            mod.install(self.target)
        self.assertEqual(self.target.read_text(), "user file")

    def test_only_installed_file_can_be_rolled_back(self):
        mod.install(self.target)
        self.assertEqual(mod.rollback(self.target), 0)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.original.read_bytes(), self.original_bytes)

    def test_rollback_rejects_modified_chat_file(self):
        mod.install(self.target)
        self.target.write_text("modified by user")
        with self.assertRaises(mod.ChatPoolError):
            mod.rollback(self.target)
        self.assertTrue(self.target.exists())

    def test_refuse_target_symlink(self):
        self.target.symlink_to(self.original)
        with self.assertRaises(mod.ChatPoolError):
            mod.install(self.target)
        self.assertEqual(self.original.read_bytes(), self.original_bytes)


if __name__ == "__main__":
    unittest.main()
