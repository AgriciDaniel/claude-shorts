"""cleanup.py deletes the known files of one run after approval, and nothing else.

The approval gate gets a state folder of its own through approval_gate._home, so the
real one is never written. For the command line, bwrap hides it.
Run: python3 -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import approval_gate  # noqa: E402
import cleanup  # noqa: E402
import shorts_run  # noqa: E402


@unittest.skipIf(os.name == "nt", "run folders need Unix owners and modes")
class Cleanup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.video = self.tmp / 'my "first" talk.mp4'
        self.video.write_bytes(b"video")
        for patch in (mock.patch.object(approval_gate, "_home", lambda: self.tmp / "gate"),
                      mock.patch.dict(os.environ, {"SHORTS_TMP": str(self.tmp / "runs")})):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop(approval_gate.TICKET_ENV, None)
        self.run_ = shorts_run.new(self.video, self.tmp / "out")
        (self.tmp / "out").mkdir()
        (self.tmp / "out/short_01_yt.mp4").write_bytes(b"export")
        self.fill("transcript.json", "clips/clip_01.mp4", "clips/clip_02.mp4.part.mp4", "render/short_01.mp4")

    def fill(self, *names):
        for name in names:
            (self.run_.dir / name).write_bytes(bytes(1500))

    def there(self):
        return {str(p.relative_to(self.run_.dir)) for p in self.run_.dir.rglob("*") if p.is_symlink() or not p.is_dir()}

    def call(self, *more, folder=None):
        out, err = io.StringIO(), io.StringIO()
        argv = ["cleanup.py", "--run", str(folder or self.run_.dir), *more]
        code = 0
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cleanup.main()
            except SystemExit as stop:
                code = stop.code
        return code, json.loads(out.getvalue() or err.getvalue())

    def approve(self, plan, code=0):
        os.environ[approval_gate.TICKET_ENV] = approval_gate._issue(plan["plan_id"])
        got, result = self.call("--plan", plan["plan_id"])
        self.assertEqual(got, code, result)
        return result

    def test_without_approval_nothing_is_deleted(self):
        before = self.there()
        for args, code in ((("--dry-run",), 0), ((), 3)):
            got, result = self.call(*args)
            self.assertEqual(got, code, result)
            self.assertEqual(self.there(), before)
        self.assertEqual(result["plan"]["target"], str(self.run_.dir))
        self.assertEqual(result["plan"]["items"], 5)
        self.assertEqual(result["plan"]["params"]["files"]["clips/clip_01.mp4"], 1500)
        self.assertIn("2 KB  transcript.json", " ".join(result["plan"]["details"]))
        self.assertEqual(self.call("--plan", result["plan_id"])[0], 3, "a plan without a ticket must not run")
        self.assertEqual(self.there(), before)

    def test_after_approval_the_run_is_gone_and_the_rest_stays(self):
        result = self.approve(self.call()[1])
        self.assertEqual((result["deleted"], result["kept"], result["run_dir_removed"]), (5, [], True))
        self.assertFalse(self.run_.dir.exists())
        self.assertTrue(self.video.exists())
        self.assertTrue((self.tmp / "out/short_01_yt.mp4").exists())

    def test_files_of_the_user_and_links_stay(self):
        self.fill("notes.txt", "clips/mine.mp4")
        (self.run_.dir / "clips/clip_09.mp4").symlink_to(self.video)
        shutil.rmtree(self.run_.dir / "render")
        (self.run_.dir / "render").symlink_to(self.tmp / "out")
        kept = ["clips/clip_09.mp4", "clips/mine.mp4", "notes.txt", "render"]
        plan = self.call()[1]
        self.assertIn("KEEP, not from the run (4)", plan["plan"]["details"][-1])
        result = self.approve(plan)
        self.assertEqual(result["kept"], kept)
        self.assertEqual(self.there(), set(kept))
        self.assertTrue(self.video.exists())
        self.assertTrue((self.tmp / "out/short_01_yt.mp4").exists())

    def test_a_video_or_output_folder_inside_the_run_stays(self):
        data = json.loads((self.run_.dir / "run.json").read_text())
        data["input"]["path"] = str(self.run_.dir / "clips/clip_01.mp4")
        data["output_dir"] = str(self.run_.dir / "render")
        shorts_run.write_json(self.run_.dir / "run.json", data)
        self.approve(self.call()[1])
        self.assertEqual(self.there(), {"clips/clip_01.mp4", "render/short_01.mp4"})

    def test_a_change_after_the_plan_stops_it(self):
        plan = self.call()[1]
        self.fill("clips/clip_03.mp4")
        before = self.there()
        self.assertIn("differs", self.approve(plan, code=approval_gate.EXIT_BAD_PLAN)["error"])
        self.assertEqual(self.there(), before)

    def test_many_files_still_fit_in_a_prompt(self):
        self.fill(*(f"clips/clip_{n:02d}.mp4" for n in range(1, 40)), *(f"render/short_{n:02d}.mp4" for n in range(1, 40)))
        details = self.call()[1]["plan"]["details"]
        self.assertLessEqual(len(details), approval_gate.PROMPT_LINES)
        self.assertIn("render/ 39 files, render/short_01.mp4 to render/short_39.mp4", " ".join(details))

    def test_other_folders_are_refused(self):
        for folder in (self.tmp / "out", self.tmp, "/", self.tmp / "nothing"):
            code, result = self.call(folder=folder)
            self.assertEqual(code, 1)
            self.assertIn("not a run folder", result["error"])
        self.assertTrue((self.tmp / "out/short_01_yt.mp4").exists())

    @unittest.skipUnless(shutil.which("bwrap"), "needs bwrap to keep the real approval folder out")
    def test_command_line_without_a_person(self):
        state = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".local/state"
        if not state.is_dir():
            self.skipTest(f"{state} is not there, and a test makes nothing in the real home")
        before = self.there()
        done = subprocess.run(["bwrap", "--dev-bind", "/", "/", "--tmpfs", str(state), sys.executable, "-I",
                               str(ROOT / "scripts/cleanup.py"), "--run", str(self.run_.dir)],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        if "bwrap:" in done.stderr:
            self.skipTest("bwrap does not work here: " + done.stderr.strip())
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        answer = json.loads(done.stdout)
        self.assertEqual(answer["status"], "approval_required")
        # py.sh starts this script with -I. The approved run must have it too, or it could load a file of the user.
        self.assertRegex(answer["next"]["in_claude_code_with_the_plugin"], r"python3 -I \S*approval_gate\.py")
        self.assertEqual(self.there(), before)


if __name__ == "__main__":
    unittest.main()
