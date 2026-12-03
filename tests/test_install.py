import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class InstallationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ai-working-install-")
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.prefix = self.root / "local"
        self.skill = self.root / "skills/agent-collab"

    def install(self, success=True):
        result = subprocess.run([sys.executable, str(ROOT / "scripts/install.py"), "--prefix", str(self.prefix),
                                 "--skill-dir", str(self.skill)], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result

    def test_install_and_repeat_are_self_contained(self):
        first = self.install()
        self.assertTrue(json.loads(first.stdout)["installed"])
        self.install()
        cli = self.prefix / "bin/agent-collab"
        self.assertEqual(cli.read_bytes(), (ROOT / "scripts/agent_collab.py").read_bytes())
        for command in ([str(cli), "--help"],
                        [sys.executable, str(self.skill / "scripts/agent_collab.py"), "--help"]):
            result = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("register", result.stdout)
        self.assertTrue((self.skill / "references/usage.md").is_file())
        manifest = json.loads((self.prefix / "share/agent-collab/install-manifest.json").read_text())
        self.assertTrue(all(pathlib.Path(p).is_relative_to(self.root) for p in manifest["files"]))

    def test_unowned_file_is_preserved_before_any_other_write(self):
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_text("fictional existing user skill")
        self.install(success=False)
        self.assertFalse((self.prefix / "bin/agent-collab").exists())
        self.assertEqual((self.skill / "SKILL.md").read_text(), "fictional existing user skill")

    def test_locally_edited_installation_is_preserved(self):
        self.install()
        cli = self.prefix / "bin/agent-collab"
        cli.write_text("fictional local user edit")
        self.install(success=False)
        self.assertEqual(cli.read_text(), "fictional local user edit")

    def test_symlink_destination_cannot_write_outside_installation(self):
        outside = self.root / "other"
        outside.mkdir()
        self.prefix.symlink_to(outside, target_is_directory=True)
        self.install(success=False)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
