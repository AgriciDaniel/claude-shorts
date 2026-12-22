"""install.sh must leave a skill that can render.

It copies the Remotion project without node_modules, so it has to install the
packages in the copy. Uses a throwaway home and a stand-in for npm.
Run: python3 -m unittest discover -s tests -v
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from setup_sandbox import ROOT, script

# What install.sh itself calls, without node and npm.
TOOLS = ("bash", "dirname", "mkdir", "cp", "chmod", "rsync", "find", "sort", "cat")


@unittest.skipUnless(shutil.which("rsync"), "needs rsync")
class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.skill = self.tmp / "home/.claude/skills/shorts"
        self.log = self.tmp / "npm.log"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for tool in TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        script(self.bin / "node", "exit 0\n")
        self.npm("mkdir -p node_modules/remotion && : > node_modules/remotion/index.js\n")

    def npm(self, body):
        script(self.bin / "npm", f'echo "$PWD: $*" >> "{self.log}"\n{body}')

    def install(self):
        env = dict(os.environ, HOME=str(self.tmp / "home"), PATH=str(self.bin))
        return subprocess.run([str(self.bin / "bash"), str(ROOT / "install.sh")], env=env,
                              capture_output=True, text=True, timeout=60)

    def test_installs_packages_in_the_installed_copy(self):
        for attempt in ("first install", "install again"):
            with self.subTest(attempt):
                self.log.unlink(missing_ok=True)
                done = self.install()
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertTrue((self.skill / "remotion/node_modules").is_dir())
                calls = self.log.read_text().splitlines()
                self.assertEqual(len(calls), 1, calls)
                self.assertTrue(calls[0].startswith(f"{self.skill}/remotion: ci"), calls)
                # The list of copied files must not grow by every npm package.
                self.assertNotIn("node_modules/remotion", done.stdout)

    def test_stops_before_copying_without_node_or_npm(self):
        for tool in ("node", "npm"):
            with self.subTest(missing=tool):
                (self.bin / tool).rename(self.tmp / tool)
                done = self.install()
                (self.tmp / tool).rename(self.bin / tool)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(f"{tool} not found", done.stdout + done.stderr)
                self.assertFalse(self.skill.exists(), "copied files before stopping")

    def test_reports_a_failed_package_install(self):
        self.npm("echo 'npm error network' >&2; exit 1\n")
        done = self.install()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("npm error network", done.stdout + done.stderr)
        self.assertIn("Remotion packages were not installed", done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
