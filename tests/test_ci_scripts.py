"""The scripts in ci/ pass on a good small repo and fail on a planted bad change.

The bad characters are written as escapes, so that this file is clean itself.
Run: python3 -m unittest test_ci_scripts   (from the tests folder)
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / "ci"
FACT = {"id": "limit", "fact": "Longest video", "value": "3 minutes", "used_in": ["README.md"],
        "source": "https://example.com/limits", "source_date": "none on page", "opened": "2026-12-22",
        "recheck_by": "2027-03-22", "note": ""}


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class SmallRepo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "a repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.write("README.md", "# Demo\n\nSee https://example.com/docs - it helps.\n")
        self.write("CHANGELOG.md", "# Changelog\n\n## Unreleased\n\n## 2.0.0\n\n## v1.1.0\n")
        self.write(".claude-plugin/plugin.json", '{"version": "2.0.0"}\n')
        self.write("remotion/package.json", '{"version": "2.0.0", "dependencies": {"react": "19.0.0"}}\n')
        self.write("requirements.txt", "numpy<3\n")
        self.write("docs/facts.json", json.dumps({"facts": [FACT]}))
        self.write("allowed.txt", "# hosts\nexample.com\n")
        self.write("scripts/approval_gate.py", (ROOT / "scripts/approval_gate.py").read_bytes())
        self.write("models/a.onnx", b"model")
        self.write("models/SHA256SUMS", hashlib.sha256(b"model").hexdigest() + "  a.onnx\n")
        self.base = self.commit()

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def git(self, *args):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                               "-c", "core.autocrlf=false", *args],
                              capture_output=True, text=True, check=True, timeout=30, env=env).stdout.strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def script(self, name, *args, code=0):
        done = subprocess.run([sys.executable, "-I", str(CI / name), *map(str, args)],
                              capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def changes(self, code=0):
        return self.script("check_changes.py", "--repo", self.repo, "--allow", self.repo / "allowed.txt",
                           "--base", self.base, "--head", self.commit(), code=code)


class CheckRepo(SmallRepo):
    def fails(self, *texts):
        out = self.script("check_repo.py", self.repo, code=1)
        for text in texts:
            self.assertIn(text, out)

    def test_good_repo(self):
        self.assertIn(" 0 problems", self.script("check_repo.py", self.repo))

    def test_hidden_character(self):
        for char in ("\u200b", "\u202e", "\U000e0041"):
            with self.subTest(char=ascii(char)):
                self.write("remotion/a.ts", f"const a = 1;\nconst b{char} = 2;\n")
                self.fails("remotion/a.ts:2", f"U+{ord(char):04X}", "Delete it")

    def test_hidden_character_that_is_allowed(self):
        self.write("a.txt", "a\u200bb\n")
        self.write("ci/unicode_allow.txt", "a.txt U+200B\n")
        self.script("check_repo.py", self.repo)
        self.write("b.txt", "a\u200bb\n")
        self.fails("b.txt:1")

    def test_dash_in_markdown_only(self):
        self.write("a.py", "# 1\u20132\n")
        self.script("check_repo.py", self.repo)
        for dash in ("\u2013", "\u2014"):
            with self.subTest(dash=ascii(dash)):
                self.write("docs/a.md", f"one\ntwo {dash} three\n")
                self.fails("docs/a.md:2", "long dash")

    def test_versions_differ(self):
        self.write("remotion/package.json", '{"version": "1.0.0"}')
        self.fails("remotion/package.json says 1.0.0", "CHANGELOG.md says 2.0.0", "Set the same number")

    def test_no_version(self):
        self.write("CHANGELOG.md", "# Changelog\n")
        self.write(".claude-plugin/plugin.json", "{}")
        self.fails("CHANGELOG.md has no version heading", "plugin.json has no version")

    def test_changed_or_missing_gate(self):
        gate = self.repo / "scripts/approval_gate.py"
        gate.write_bytes(gate.read_bytes() + b"\n")
        self.fails("approval_gate.py is not the unchanged version")
        gate.unlink()
        self.fails("approval_gate.py is missing")

    def test_model_checksum(self):
        self.write("models/b.onnx", b"model")
        self.fails("models/b.onnx is not in models/SHA256SUMS")
        self.write("models/a.onnx", b"other")
        self.fails("models/a.onnx does not match")
        shutil.rmtree(self.repo / "models")
        self.fails("models/SHA256SUMS is missing")

    def test_facts(self):
        for change, text in (({"value": ""}, "limit: value must be text"),
                             ({"recheck_by": "soon"}, "recheck_by must be a date"),
                             ({"opened": None}, "opened is null"),
                             ({"used_in": ["gone.md"]}, "gone.md, which does not exist")):
            with self.subTest(change=change):
                self.write("docs/facts.json", json.dumps({"facts": [{**FACT, **change}]}))
                self.fails(text)
        self.write("docs/facts.json", json.dumps({"facts": [{k: v for k, v in FACT.items() if k != "source"}]}))
        self.fails("limit: add source")

    def test_no_repo(self):
        with tempfile.TemporaryDirectory() as empty:
            self.script("check_repo.py", empty, code=2)


class CheckFacts(SmallRepo):
    def test_due_and_not_due(self):
        facts = self.repo / "docs/facts.json"
        self.assertIn("No outside fact", self.script("check_facts.py", "--file", facts, "--today", "2027-03-21"))
        out = self.script("check_facts.py", "--file", facts, "--today", "2027-03-22", code=1)
        self.assertIn("- [ ] 2027-03-22 `limit`: Longest video", out)

    def test_broken_file(self):
        self.write("docs/facts.json", "{")
        self.script("check_facts.py", "--file", self.repo / "docs/facts.json", code=2)


class CheckChanges(SmallRepo):
    def test_harmless_change(self):
        self.write("README.md", "# Demo\n\nSee https://example.com/docs - it helps a lot.\n")
        self.assertNotIn("##", self.changes())

    def test_new_host(self):
        self.write("README.md", "See https://example.com/docs and https://Tracker.invalid:8443/a?b=c.\n")
        out = self.changes(code=1)
        self.assertIn("tracker.invalid (first at README.md:1)", out)
        self.assertIn("## FAIL: 1 new host", out)

    def test_user_name_before_the_host(self):
        self.write("a.sh", "curl https://example.com@other.invalid/x\n")
        self.assertIn("other.invalid (first at a.sh:1)", self.changes(code=1))

    def test_the_given_list_counts_and_not_the_one_in_the_pull_request(self):
        kept = self.repo.parent / "base list.txt"
        shutil.copy(self.repo / "allowed.txt", kept)
        self.write("allowed.txt", "example.com\nnew.invalid\n")
        self.write("a.txt", "https://new.invalid/\n")
        self.script("check_changes.py", "--repo", self.repo, "--allow", kept,
                    "--base", self.base, "--head", self.commit(), code=1)

    def test_new_url_on_an_allowed_host_is_listed(self):
        self.write("a.txt", "https://example.com/new\n")
        self.assertIn("a.txt:1: https://example.com/new", self.changes())

    def test_address_without_https_is_listed(self):
        self.write("a.sh", "curl other.com/x\ncurl https://$HOST/x\n")
        out = self.changes()
        self.assertIn("a.sh:1: other.com", out)
        self.assertIn("a.sh:2: https://$HOST/x", out)

    def test_dependencies(self):
        self.write("requirements.txt", "numpy<4\nleft-pad==1.0\n")
        self.write("remotion/package.json", '{"dependencies": {"react": "19.0.0", "other": "1.0.0"}, '
                                            '"scripts": {"postinstall": "node x.js"}}')
        out = self.changes()
        self.assertIn("requirements.txt: changed numpy: numpy\\x3c4", out)
        self.assertIn("requirements.txt: NEW left-pad", out)
        self.assertIn("remotion/package.json: NEW dependencies: other", out)
        self.assertIn("NEW scripts: postinstall", out)
        self.assertNotIn("react", out)

    def test_package_from_another_registry(self):
        self.write("remotion/package-lock.json", json.dumps({"packages": {"node_modules/a": {
            "version": "1.0.0", "resolved": "https://registry.invalid/a.tgz", "hasInstallScript": True,
            "funding": {"url": "https://money.invalid/a"}}}}, indent=2))
        out = self.changes(code=1)
        self.assertIn("registry.invalid", out)
        self.assertIn("runs a script when it is installed", out)
        self.assertNotIn("money.invalid", out)

    def test_long_list_of_packages_keeps_install_scripts(self):
        packages = {f"node_modules/a{n:03}": {"version": "1.0.0"} for n in range(100)}
        packages["node_modules/z"] = {"version": "1.0.0", "hasInstallScript": True}
        self.write("remotion/package-lock.json", json.dumps({"packages": packages}, indent=2))
        out = self.changes()
        self.assertIn("NEW node_modules/z", out)
        self.assertIn("... and 41 more", out)

    def test_files_that_need_care(self):
        names = ("setup.sh", "install.sh", "uninstall.sh", "scripts/installer.py", "hooks/hooks.json",
                 ".github/workflows/ci.yml", "scripts/approval_gate.py", "models/a.onnx", "SKILL.md", "agents/a.md")
        for name in names:
            self.write(name, "changed\n")
        out = self.changes()
        for name in names:
            self.assertRegex(out, rf"(?m)^{name} \((new|changed)\)$")

    def test_quoted_text_is_plain(self):
        self.write("a.txt", "https://example.com/```<b>::error::x\n")
        self.write("b.txt", "https:" "//ex\u0430mple.com/\n")
        out = self.changes(code=1)
        self.assertNotIn("::error", out)
        self.assertTrue(out.isascii())
        self.assertIn("unusual characters", out)

    def test_wrong_commit(self):
        self.script("check_changes.py", "--repo", self.repo, "--base", "nothing", "--head", "HEAD", code=2)


if __name__ == "__main__":
    unittest.main()
