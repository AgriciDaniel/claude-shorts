"""install.sh and uninstall.sh: only our own files are written and removed, nothing of the user's is lost.

Uses a throwaway home and stand-ins for node and npm. The approval gate gets a state folder of
its own: in process through approval_gate._home, for uninstall.sh through bwrap.
Run: python3 -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from setup_sandbox import ROOT, script

sys.path.insert(0, str(ROOT / "scripts"))
import approval_gate  # noqa: E402
import installer  # noqa: E402

# What install.sh, uninstall.sh and the npm stand-in call. rsync is not among them.
TOOLS = ("bash", "env", "dirname", "sed", "mkdir")
VERSION_1 = "575fe5f"
OLD_VERSIONS = ("a369fad", "3bdbbcb")  # main before the hotfix, and the hotfix


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "my home"
        self.config = self.home / ".claude"
        self.log = self.tmp / "npm.log"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.home.mkdir()
        for tool in TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        script(self.bin / "python3", f'exec "{sys.executable}" "$@"\n')
        script(self.bin / "node", "exit 0\n")
        self.npm('[ "$1" != ci ] || { mkdir -p node_modules/remotion && : > node_modules/remotion/index.js; }\n')
        # A copy, so that a test can take files out of the version it installs.
        self.source = self.tmp / "clone"
        shutil.copytree(ROOT, self.source, ignore=shutil.ignore_patterns(
            "node_modules", ".git", ".remotion", "__pycache__", ".pytest_cache", "tests", "*.jpeg"))
        (self.source / "agents").mkdir(exist_ok=True)
        (self.source / "agents" / installer.AGENT).write_text("the agent")

    @property
    def skill(self):
        return self.config / "skills/shorts"

    def npm(self, body):
        script(self.bin / "npm", f'echo "$PWD: $*" >> "{self.log}"\n{body}')

    def env(self, **more):
        return {"HOME": str(self.home), "PATH": str(self.bin), "TMPDIR": str(self.tmp), **more}

    def install(self, **env):
        done = subprocess.run([str(self.bin / "bash"), str(self.source / "install.sh")], env=self.env(**env),
                              cwd=self.tmp, capture_output=True, text=True, timeout=60)
        done.text = done.stdout + done.stderr
        return done

    def ok(self, done):
        self.assertEqual(done.returncode, 0, done.text)
        return done

    def backups(self):
        return sorted((self.config / "shorts-backups").glob("*"))

    def files(self, folder):
        """Every file with its content, to show that nothing changed."""
        return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    def old_install(self, commit):
        """What install.sh of an older version left, with an edited file and a file of the user."""
        made = subprocess.run(["git", "-C", str(ROOT), "archive", commit, "SKILL.md", "scripts", "references", "remotion"],
                              capture_output=True, timeout=30)
        if made.returncode:
            self.skipTest(f"commit {commit} is not in this clone")
        self.skill.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(made.stdout)) as tar:
            tar.extractall(self.skill, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        (self.skill / "remotion/node_modules/old").mkdir(parents=True)
        (self.skill / "remotion/node_modules/old/x.js").write_text("old")
        with open(self.skill / "references/scoring-rubric.md", "a") as f:
            f.write("\nmy own rule\n")
        (self.skill / "my notes.md").write_text("mine")


@unittest.skipIf(os.name == "nt", "the skill runs in WSL on Windows")
class Install(Case):
    def test_installs_packages_in_the_installed_copy(self):
        for attempt in ("first install", "install again"):
            with self.subTest(attempt):
                self.log.unlink(missing_ok=True)
                done = self.ok(self.install())
                self.assertTrue((self.skill / "remotion/node_modules").is_dir())
                calls = self.log.read_text().splitlines()
                self.assertEqual([c for c in calls if ": ci" in c], calls[:1], "npm ci must run exactly once")
                self.assertTrue(calls[0].startswith(f"{self.skill}/remotion: ci"), calls)
                self.assertIn("exec --no -- remotion browser ensure", calls[1])
                self.assertNotIn("node_modules/remotion", done.stdout)
                self.assertEqual(self.backups(), [], "nothing was edited, so there is nothing to back up")

    def test_everything_needed_is_there_and_listed_with_its_checksum(self):
        self.ok(self.install())
        manifest = json.loads((self.skill / "install-manifest.json").read_text())
        for name in ("SKILL.md", "LICENSE", "setup.sh", "uninstall.sh", "requirements.lock", "requirements-gpu.lock",
                     "scripts/approval_gate.py", "scripts/installer.py", "models/SHA256SUMS", "remotion/src/index.ts"):
            self.assertEqual(installer.sha256(self.skill / name), manifest["files"][name], name)
        there = set(self.files(self.skill)) - {"install-manifest.json"}
        self.assertEqual({f for f in there if "node_modules" not in f}, set(manifest["files"]))
        self.assertTrue(os.access(self.skill / "scripts/preflight.sh", os.X_OK))
        self.assertEqual((self.config / "agents" / installer.AGENT).read_text(), "the agent")

    def test_works_without_the_agent_file(self):
        shutil.rmtree(self.source / "agents")
        self.assertIn("was not installed", self.ok(self.install()).stdout)
        self.assertFalse((self.config / "agents").exists())

    def test_claude_config_dir(self):
        other = self.tmp / "other config"
        self.ok(self.install(CLAUDE_CONFIG_DIR=str(other)))
        self.assertTrue((other / "skills/shorts/SKILL.md").is_file())
        self.assertTrue((other / "agents" / installer.AGENT).is_file())
        self.assertFalse(self.config.exists())

    def test_stops_before_copying_without_node_npm_or_python(self):
        for tool in ("node", "npm", "python3"):
            with self.subTest(missing=tool):
                (self.bin / tool).rename(self.tmp / tool)
                done = self.install()
                (self.tmp / tool).rename(self.bin / tool)
                self.assertEqual(done.returncode, 1)
                self.assertRegex(done.stderr, "node not found|npm not found|Python 3.9 or newer not found")
                self.assertFalse(self.skill.exists(), "copied files before stopping")

    def test_reports_a_failed_package_install(self):
        self.npm("echo 'npm error network' >&2; exit 1\n")
        done = self.install()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("npm error network", done.text)
        self.assertIn("Remotion packages were not installed", done.text)
        self.assertNotIn("Next steps", done.text)

    def test_a_missing_chrome_is_only_a_warning(self):
        self.npm('[ "$1" = ci ] && mkdir node_modules\n')
        self.assertIn("WARNING: Chrome", self.ok(self.install()).stderr)

    def test_edited_files_are_backed_up_and_own_files_stay(self):
        self.ok(self.install())
        (self.skill / "SKILL.md").write_text("my version")
        (self.skill / "references/mine.md").write_text("mine")
        (self.config / "agents" / installer.AGENT).write_text("my agent")
        self.assertIn("You had changed SKILL.md", self.ok(self.install()).stdout)
        backup, = self.backups()
        self.assertEqual(self.files(backup), {"shorts/SKILL.md": b"my version", f"agents/{installer.AGENT}": b"my agent"})
        self.assertEqual((self.skill / "SKILL.md").read_bytes(), (self.source / "SKILL.md").read_bytes())
        self.assertEqual((self.skill / "references/mine.md").read_text(), "mine")

    def test_a_dropped_file_is_removed_and_an_own_file_is_not(self):
        extra = self.source / "scripts/old_helper.py"
        extra.write_text("pass")
        self.ok(self.install())
        extra.unlink()
        (self.skill / "scripts/mine.py").write_text("mine")
        self.assertIn("scripts/old_helper.py", self.ok(self.install()).stdout)
        self.assertFalse((self.skill / "scripts/old_helper.py").exists())
        self.assertTrue((self.skill / "scripts/mine.py").exists())
        self.assertEqual(self.files(self.backups()[0]), {"shorts/scripts/old_helper.py": b"pass"})

    def test_a_file_that_the_manifest_wrongly_names_is_saved_before_it_goes(self):
        """The manifest is a plain file. Whoever adds a name and its checksum makes the file look like ours."""
        self.ok(self.install())
        note, path = self.skill / "references/my-notes.md", self.skill / "install-manifest.json"
        note.write_text("mine")
        manifest = json.loads(path.read_text())
        manifest["files"]["references/my-notes.md"] = installer.sha256(note)
        path.write_text(json.dumps(manifest))
        done = self.ok(self.install())
        backup, = self.backups()
        self.assertIn(f"references/my-notes.md. Copies are in {backup}", done.stdout)
        self.assertEqual(self.files(backup), {"shorts/references/my-notes.md": b"mine"})

    def test_updates_old_versions_that_have_no_manifest(self):
        for commit in OLD_VERSIONS:
            with self.subTest(commit):
                shutil.rmtree(self.config, ignore_errors=True)
                self.old_install(commit)
                # A file of an even older version that later ones dropped, unchanged.
                gone = "remotion/src/components/HormoziCaptions.tsx"
                old = subprocess.run(["git", "-C", str(ROOT), "log", "--format=%H", "--diff-filter=A", "--", gone],
                                     capture_output=True, text=True).stdout.split()[-1]
                (self.skill / gone).write_bytes(subprocess.run(
                    ["git", "-C", str(ROOT), "show", f"{old}:{gone}"], capture_output=True).stdout)
                before = self.files(self.skill)
                self.ok(self.install())
                backup, = self.backups()
                self.assertEqual(self.files(backup / "shorts"), {k: v for k, v in before.items() if "node_modules" not in k})
                self.assertEqual((self.skill / "my notes.md").read_text(), "mine")
                self.assertFalse((self.skill / gone).exists())
                rubric = "references/scoring-rubric.md"
                self.assertEqual((self.skill / rubric).read_bytes(), (self.source / rubric).read_bytes())
                self.ok(self.install())
                self.assertEqual(len(self.backups()), 1, "the second update has nothing to save")

    def test_names_version_1_0_0_and_leaves_it_alone(self):
        """It lives under another name, so Claude would go on loading it beside this one."""
        old = self.config / "skills/claude-shorts"
        old.mkdir(parents=True)
        (old / "SKILL.md").write_text("---\nname: claude-shorts\n---\nA skill of somebody else.")
        self.assertNotIn("1.0.0", self.ok(self.install()).text)
        made = subprocess.run(["git", "-C", str(ROOT), "archive", VERSION_1, "SKILL.md", "scripts", "references", "remotion"],
                              capture_output=True, timeout=30)
        if made.returncode:
            self.skipTest("version 1.0.0 is not in this clone")
        with tarfile.open(fileobj=io.BytesIO(made.stdout)) as tar:
            tar.extractall(old, **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
        before = self.files(old)
        text = self.ok(self.install()).stdout
        self.assertIn(f"Version 1.0.0 of this skill is still in {old}", text)
        self.assertIn(f"mv '{old}' ", text)
        self.assertIn("lets Claude run any command", text)
        self.assertEqual(self.files(old), before)
        self.assertIn("lets Claude run any command", self.old_copies(self.source))

    def old_copies(self, root):
        done = subprocess.run([sys.executable, "-I", str(root / "scripts/installer.py"), "old-copies"], env=self.env(),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def test_a_plugin_names_an_old_copy_in_the_skills_folder(self):
        """A plugin is not installed by install.sh, so an older skills/shorts stays beside it with its open rights."""
        self.assertEqual(self.old_copies(self.source), "")
        self.old_install(OLD_VERSIONS[0])
        before = self.files(self.config)
        text = self.old_copies(self.source)
        self.assertEqual(text.count("\n"), 1, text)
        for words in (str(self.skill), "before 2.0", "lets Claude run any command", f"mv '{self.skill}' "):
            self.assertIn(words, text)
        self.assertEqual(self.files(self.config), before)
        self.ok(self.install())
        self.assertEqual(self.old_copies(self.source), "", "this version asks for its rights one by one")
        (self.skill / "SKILL.md").write_text("---\nname: shorts\n---\nAnother skill about short trousers.")
        self.assertEqual(self.old_copies(self.source), "")

    def refused(self, *words):
        before = self.files(self.tmp)
        done = self.install()
        self.assertEqual(done.returncode, 1, done.text)
        for word in words:
            self.assertIn(word, done.stderr)
        self.assertEqual(self.files(self.tmp), before, "changed something before refusing")

    def test_foreign_folder_is_refused(self):
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_text("---\nname: shorts\n---\nAnother skill about short trousers.")
        self.refused("is not this skill", "Move or rename it")

    def test_link_is_refused(self):
        self.skill.parent.mkdir(parents=True)
        (self.tmp / "elsewhere").mkdir()
        self.skill.symlink_to(self.tmp / "elsewhere")
        self.refused("is a link to", "remove the link")

    def test_git_checkout_is_refused(self):
        shutil.copytree(self.source, self.skill)
        (self.skill / ".git").mkdir()
        self.refused("git checkout", "git pull")

    def test_linked_folder_inside_the_skill_is_refused(self):
        self.ok(self.install())
        shutil.move(self.skill / "references", self.tmp / "my references")
        (self.skill / "references").symlink_to(self.tmp / "my references")
        self.refused("not a plain folder")

    def test_manifest_with_a_path_outside_is_refused(self):
        self.ok(self.install())
        path = self.skill / "install-manifest.json"
        manifest = json.loads(path.read_text())
        manifest["files"]["../../settings.json"] = "0"
        path.write_text(json.dumps(manifest))
        self.refused("unexpected name")

    def test_a_stopped_install_is_finished_by_the_next_one(self):
        """Stops after the third file, as a full disk would."""
        for start in ("nothing", *OLD_VERSIONS[:1]):
            with self.subTest(start):
                shutil.rmtree(self.config, ignore_errors=True)
                if start != "nothing":
                    self.old_install(start)
                write, calls = installer.replace_file, []

                def full(data, target, mode):
                    calls.append(target)
                    if len(calls) > 4:
                        raise OSError(28, "No space left on device")
                    write(data, target, mode)
                with mock.patch.object(installer, "replace_file", full), self.assertRaises(installer.InstallError):
                    installer.install(self.source, self.config)
                saved = len(self.backups())
                self.ok(self.install())
                self.assertEqual((self.skill / "scripts/py.sh").read_bytes(), (self.source / "scripts/py.sh").read_bytes())
                self.assertLessEqual(len(self.backups()), saved + (start != "nothing"))


@unittest.skipIf(os.name == "nt", "the skill runs in WSL on Windows")
class Uninstall(Case):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(approval_gate, "_home", lambda: self.tmp / "gate"),
                      mock.patch.dict(os.environ, {"HOME": str(self.home)})):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("SHORTS_VENV", "HF_HOME", "HF_HUB_CACHE", "CLAUDE_CONFIG_DIR", approval_gate.TICKET_ENV):
            os.environ.pop(name, None)

    def call(self, *more):
        """installer.py uninstall in this process. Returns exit code and output."""
        out, err = io.StringIO(), io.StringIO()
        argv = ["installer.py", "uninstall", "--config-dir", str(self.config), *more]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = installer.main()
            except SystemExit as stop:
                code = stop.code
        self.stdout, self.stderr = out.getvalue(), err.getvalue()
        return code, self.stdout + self.stderr

    def plan(self):
        code, text = self.call()
        self.assertEqual(code, 3, text)
        return json.loads(self.stdout)

    def approve(self, plan):
        os.environ[approval_gate.TICKET_ENV] = approval_gate._issue(plan["plan_id"])
        code, text = self.call("--plan", plan["plan_id"])
        self.assertEqual(code, 0, text)
        return text

    @unittest.skipUnless(shutil.which("bwrap"), "needs bwrap to keep the real approval folder out")
    def test_without_a_person_nothing_changes(self):
        self.ok(self.install())
        before = self.files(self.config)
        state = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/state"
        if not state.is_dir():
            self.skipTest(f"{state} is not there, and a test makes nothing in the real home")
        for place in (self.source, self.skill):
            done = subprocess.run([shutil.which("bwrap"), "--dev-bind", "/", "/", "--tmpfs", str(state),
                                   str(self.bin / "bash"), str(place / "uninstall.sh")],
                                  env=self.env(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
            if "bwrap:" in done.stderr:
                self.skipTest("bwrap does not work here: " + done.stderr.strip())
            self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
            plan = json.loads(done.stdout)
            self.assertEqual(plan["plan"]["target"], str(self.skill))
            self.assertRegex(plan["next"]["in_claude_code_with_the_plugin"], r"python3 -I ")
            # uninstall.sh reads the plan id with sed, because jq may be missing.
            found = subprocess.run(["sed", "-n", r's/^ *"plan_id": "\([0-9a-f]*\)".*/\1/p'], input=done.stdout,
                                   capture_output=True, text=True).stdout
            self.assertEqual(found, plan["plan_id"] + "\n")
            self.assertEqual(self.files(self.config), before)

    def test_every_name_is_shown_before_the_question(self):
        self.ok(self.install())
        (self.skill / "my notes.md").write_text("mine")
        manifest = json.loads((self.skill / "install-manifest.json").read_text())
        self.plan()
        going, staying = self.stderr.split("Would stay:\n")
        self.assertEqual({line.strip() for line in going.splitlines()[1:]},
                         {*manifest["files"], "remotion/node_modules/", str(self.config / "agents" / installer.AGENT)})
        self.assertEqual(staying, "  my notes.md\n")

    def test_plan_names_what_goes_and_what_stays(self):
        self.ok(self.install())
        (self.skill / "SKILL.md").write_text("my version")
        (self.skill / "my notes.md").write_text("mine")
        plan = self.plan()["plan"]
        self.assertLessEqual(len(plan["details"]), approval_gate.PROMPT_LINES)
        text = "\n".join(plan["details"])
        for words in ("DELETE scripts/", "DELETE remotion/node_modules/", "KEEP, changed by you (1): SKILL.md",
                      "KEEP, added by you (1): my notes.md"):
            self.assertIn(words, text)
        self.assertIn("scripts/py.sh", plan["params"]["files"])
        self.assertNotIn("SKILL.md", plan["params"]["files"])

    def test_removes_everything_when_nothing_is_the_users(self):
        self.ok(self.install())
        (self.config / "settings.json").write_text("{}")
        text = self.approve(self.plan())
        self.assertIn("Uninstalled", text)
        self.assertEqual(self.files(self.config), {"settings.json": b"{}"})
        self.assertFalse(self.skill.exists())
        self.assertIn("not installed", self.call()[1])

    def test_keeps_edited_and_added_files_and_can_install_again(self):
        self.ok(self.install())
        (self.skill / "SKILL.md").write_text("my version")
        (self.skill / "scripts/mine.py").write_text("mine")
        (self.config / "agents" / installer.AGENT).write_text("my agent")
        text = self.approve(self.plan())
        self.assertIn("because you changed them: SKILL.md", text)
        self.assertIn("because you added them: scripts/mine.py", text)
        self.assertEqual(set(self.files(self.config)), {
            "skills/shorts/SKILL.md", "skills/shorts/scripts/mine.py", "skills/shorts/install-manifest.json",
            f"agents/{installer.AGENT}"})
        code, text = self.call()
        self.assertEqual(code, 0, text)
        self.assertIn("These files are yours", text)
        self.ok(self.install())
        backup, = self.backups()
        self.assertEqual((backup / "shorts/SKILL.md").read_text(), "my version")
        self.assertEqual((self.skill / "scripts/mine.py").read_text(), "mine")

    def test_old_versions_without_a_manifest(self):
        for commit in OLD_VERSIONS:
            with self.subTest(commit):
                shutil.rmtree(self.config, ignore_errors=True)
                self.old_install(commit)
                self.approve(self.plan())
                left = set(self.files(self.skill)) - {"install-manifest.json"}
                self.assertEqual(left, {"my notes.md", "references/scoring-rubric.md"})

    def test_a_file_changed_after_the_plan_stops_it(self):
        self.ok(self.install())
        plan = self.plan()
        (self.skill / "SKILL.md").write_text("changed in between")
        before = self.files(self.config)
        os.environ[approval_gate.TICKET_ENV] = approval_gate._issue(plan["plan_id"])
        code, text = self.call("--plan", plan["plan_id"])
        self.assertEqual(code, approval_gate.EXIT_BAD_PLAN)
        self.assertIn("differs", text)
        self.assertEqual(self.files(self.config), before)

    def test_linked_packages_folder_loses_only_the_link(self):
        self.ok(self.install())
        shutil.move(self.skill / "remotion/node_modules", self.tmp / "shared modules")
        (self.skill / "remotion/node_modules").symlink_to(self.tmp / "shared modules")
        self.approve(self.plan())
        self.assertFalse(self.skill.exists())
        self.assertTrue((self.tmp / "shared modules/remotion/index.js").exists())

    def test_foreign_folder_is_refused(self):
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_text("another skill")
        code, text = self.call()
        self.assertEqual(code, 1)
        self.assertIn("is not this skill", text)

    def test_says_what_stays_and_how_big_it_is(self):
        self.ok(self.install())
        for path in (".shorts-skill/a", ".shorts-skill.old-20261222-120000/a", ".claude/shorts-backups/x/a",
                     ".cache/huggingface/hub/models--Systran--faster-whisper-large-v3/blobs/a"):
            (self.home / path).parent.mkdir(parents=True)
            (self.home / path).write_bytes(bytes(2_000_000))
        text = self.approve(self.plan())
        for name in (".shorts-skill ", ".shorts-skill.old-20261222-120000 ", "shorts-backups ", "faster-whisper-large-v3 "):
            self.assertRegex(text, r"2 MB  \S.*" + re.escape(name))
        self.assertTrue((self.home / ".shorts-skill/a").exists())


if __name__ == "__main__":
    unittest.main()
