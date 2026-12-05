"""Offline regression tests for the single-file public ZIP downloader."""
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SCRIPT = Path(__file__).resolve().parents[1] / "tools/bam-fetch-update.py"
spec = importlib.util.spec_from_file_location("bam_fetch_update", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def archive(version="0.9.38.19", overrides=None):
    payloads = {
        "VERSION.txt": version + "\n",
        "tools/bam-upgrade-repeatable.py": "print('hello')\n",
        "tools/bam-enable-chat.py": "# chat setup\n",
        "backend/core.py": "# core\n",
        "backend/server.py": "# server\n",
        "backend/manager.py": "# manager\n",
        "ui/bam_ui.py": "# ui\n",
        "ui/bam_transport.py": "# transport\n",
    }
    if overrides:
        payloads.update(overrides)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in payloads.items():
            z.writestr(mod.ROOT + "/" + name, data)
    return stream.getvalue()


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_download_and_verify(self):
        result = mod.unpack_checked(archive(), self.root / "src")
        self.assertEqual(result, "0.9.38.19")
        self.assertTrue((self.root / "src/ui/bam_ui.py").is_file())

    def test_no_arbitrary_files_extracted(self):
        data = archive(overrides={"README.md": "not required", "archive/legacy.rs": "skip"})
        mod.unpack_checked(data, self.root / "src")
        self.assertFalse((self.root / "src/README.md").exists())
        self.assertFalse((self.root / "src/archive").exists())

    def test_bad_version_rejected(self):
        with self.assertRaises(mod.BootstrapError):
            mod.unpack_checked(archive(version="something-else"), self.root / "src")

    def test_missing_required_rejected(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr(mod.ROOT + "/VERSION.txt", "0.9.38.19\n")
        with self.assertRaises(mod.BootstrapError):
            mod.unpack_checked(data.getvalue(), self.root / "src")

    def test_path_traversal_rejected(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr(mod.ROOT + "/../leak", "bad")
        with self.assertRaises(mod.BootstrapError):
            mod.unpack_checked(data.getvalue(), self.root / "src")
        self.assertFalse((self.root / "leak").exists())

    def test_symlink_entry_rejected(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            z.writestr(mod.ROOT + "/VERSION.txt", "0.9.38.19\n")
            link = zipfile.ZipInfo(mod.ROOT + "/backend/core.py")
            link.create_system = 3
            link.external_attr = (0o120777 << 16)
            z.writestr(link, "other")
        with self.assertRaises(mod.BootstrapError):
            mod.unpack_checked(data.getvalue(), self.root / "src")

    def test_inspect_never_invokes_updater(self):
        with patch.object(mod.subprocess, "run") as run:
            self.assertEqual(mod.run("inspect", download=lambda: archive()), 0)
        run.assert_not_called()

    def test_check_invokes_only_check(self):
        with patch.object(mod.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertEqual(mod.run("check", download=lambda: archive()), 0)
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[-1], "--check")
        self.assertTrue(cmd[-2].endswith("bam-upgrade-repeatable.py"))

    def test_upgrade_requires_explicit_mode(self):
        with patch.object(mod.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertEqual(mod.run("upgrade", download=lambda: archive()), 0)
        self.assertEqual(run.call_args.args[0][-1], "--upgrade")


if __name__ == "__main__":
    unittest.main()
