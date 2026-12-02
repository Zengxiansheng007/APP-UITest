import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from p0.install import DEPENDENCIES, REQUIRED, diagnose, install


class InstallTest(unittest.TestCase):
    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.root = Path(storage.name)
        for name in {name for group in DEPENDENCIES.values() for name in group}:
            folder = self.root / "source" / name
            folder.mkdir(parents=True)
            (folder / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf8")
            for rel in REQUIRED[name]:
                (folder / rel).parent.mkdir(exist_ok=True)
                (folder / rel).write_text("# unit fixture")
        self.dest = self.root / "installed"
        install(self.dest, self.root / "source")

    def test_private_sources_and_entry_integrity_are_scoped(self):
        self.assertEqual(10, len(diagnose(self.dest)["platform_entries"]))
        self.assertFalse((self.dest / ".agents/skills/test-case-authoring").exists())
        target = self.dest / "private/upstream/archify/SKILL.md"
        target.write_text("changed")
        result = subprocess.run([sys.executable, "-m", "p0", "invoke", "test-point-discovery"],
                                cwd=self.dest, capture_output=True)
        fail = json.loads(result.stdout)
        self.assertEqual(fail["status"], "missing")
        self.assertIn(str(target.resolve()).casefold(), fail["reason"].casefold())
        self.assertTrue(fail["entry_version"])
        ok = subprocess.run([sys.executable, "-m", "p0", "invoke", "test-case-authoring"],
                              cwd=self.dest, capture_output=True)
        self.assertNotEqual(json.loads(ok.stdout)["status"], "missing")

    def test_existing_install_is_preserved(self):
        with self.assertRaises(FileExistsError):
            install(self.dest, self.root / "source")
        self.assertTrue(diagnose(self.dest)["ok"])
