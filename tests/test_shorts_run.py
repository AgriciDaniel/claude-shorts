"""Each run has a private folder of its own, and nothing is written outside it.

Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import shorts_run  # noqa: E402


@unittest.skipIf(os.name == "nt", "run folders need Unix owners and modes")
class RunFolder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.video = self.tmp / 'my "first" talk é.mp4'
        self.video.write_bytes(b"x" * 10)
        env = mock.patch.dict(os.environ, {"SHORTS_TMP": str(self.tmp / "runs with space")})
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(ROOT / "scripts/shorts_run.py"), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", timeout=30, cwd=self.tmp)

    def test_new_runs_are_separate_and_private(self):
        a, b = (shorts_run.new(self.video, self.tmp / "out") for _ in range(2))
        self.assertNotEqual(a.dir, b.dir)
        for folder in (a.dir, a.path("clips"), a.path("render")):
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertEqual(a.dir.parent, self.tmp / "runs with space")

    def test_a_disk_without_rights_is_named_and_nothing_stays(self):
        with mock.patch.object(shorts_run, "_private", side_effect=shorts_run.RunError("open to other users")), \
                self.assertRaisesRegex(shorts_run.RunError, "exFAT"):
            shorts_run.new(self.video)
        self.assertEqual(list((self.tmp / "runs with space").iterdir()), [])

    def test_show_gives_the_same_paths_as_new(self):
        made = self.cli("new", "--input", self.video)
        self.assertEqual(made.returncode, 0, made.stderr)
        paths = json.loads(made.stdout)
        self.assertEqual(paths["input"], str(self.video))
        self.assertEqual(paths["output_dir"], str(self.tmp / "shorts"))
        self.assertEqual(json.loads(self.cli("show", paths["run_dir"]).stdout), paths)

    def test_refuses_folders_that_are_not_a_run(self):
        real = shorts_run.new(self.video).dir
        link = real.with_name("run-20260101-000000-abcdefgh")
        link.symlink_to(real)
        plain = self.tmp / "run-20260101-000000-abcdefgi"
        plain.mkdir(mode=0o700)
        for folder in (self.tmp, plain, link, Path("/"), self.tmp / "missing"):
            with self.subTest(folder=folder), self.assertRaises(shorts_run.RunError):
                shorts_run.Run(folder)
        real.chmod(0o755)
        with self.assertRaises(shorts_run.RunError):
            shorts_run.Run(real)

    def test_only_known_names_inside_the_run(self):
        run = shorts_run.new(self.video)
        self.assertEqual(run.clip(3), run.dir / "clips/clip_03.mp4")
        self.assertEqual(run.rendered(12), run.dir / "render/short_12.mp4")
        for name in ("../x.json", "notes.txt", "clips/../../x.mp4", "clips/clip_1.mov", "/etc/passwd"):
            with self.subTest(name=name), self.assertRaises(shorts_run.RunError):
                run.inside(name)

    def test_notices_a_changed_or_missing_video(self):
        run = shorts_run.new(self.video)
        self.assertEqual(run.check_input(), self.video)
        self.video.write_bytes(b"another video")
        with self.assertRaisesRegex(shorts_run.RunError, "changed"):
            run.check_input()
        self.video.unlink()
        with self.assertRaisesRegex(shorts_run.RunError, "gone"):
            run.check_input()

    def test_errors_are_json_on_stderr(self):
        for args, code in ((["new", "--input", "nothing.mp4"], 1), (["show", self.tmp], 1), ([], 2)):
            done = self.cli(*args)
            self.assertEqual((done.returncode, done.stdout), (code, ""), args)
            self.assertNotIn("Traceback", done.stderr)
        self.assertIn("nothing.mp4", json.loads(self.cli("new", "--input", "nothing.mp4").stderr)["error"])


@unittest.skipIf(os.name == "nt", "py.sh is a Unix launcher")
class Launcher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.script = self.tmp / "hello.py"
        self.script.write_text("import sys, os\nprint(sys.flags.isolated, os.environ.get('LD_LIBRARY_PATH', ''), sys.argv[1:])\n")

    def run_it(self, *args, **env):
        return subprocess.run(["bash", str(ROOT / "scripts/py.sh"), *map(str, args)], cwd=self.tmp, capture_output=True,
                              text=True, timeout=30, env={"PATH": os.environ["PATH"], "HOME": str(self.tmp), **env})

    def test_uses_the_skill_environment_in_isolated_mode(self):
        venv = self.tmp / "my env"
        (venv / "bin").mkdir(parents=True)
        (venv / "bin/python3").symlink_to(sys.executable)
        libs = [venv / "lib/python3.12/site-packages/nvidia" / n / "lib" for n in ("cublas", "cudnn")]
        for lib in libs:
            lib.mkdir(parents=True)
        (self.tmp / "os.py").write_text("raise SystemExit('imported a file of the user')")
        done = self.run_it(self.script, "a b", SHORTS_VENV=str(venv))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("1 "), done.stdout)
        self.assertIn("['a b']", done.stdout)
        for lib in libs:
            self.assertIn(str(lib), done.stdout)

    def test_an_environment_without_the_whole_path_is_refused(self):
        """It would be looked for in the current folder, so a project could bring its own Python."""
        script = self.tmp / "env/bin/python3"
        script.parent.mkdir(parents=True)
        script.write_text(f'#!/bin/sh\ntouch "{self.tmp}/ran"\n')
        script.chmod(0o755)
        for name in ("env", "./env", "-env"):
            with self.subTest(name):
                done = self.run_it(self.script, SHORTS_VENV=name)
                self.assertEqual((done.returncode, done.stdout), (127, ""))
                self.assertIn("Give the whole path", done.stderr)
                self.assertFalse((self.tmp / "ran").exists())

    def test_says_what_to_do_without_the_environment(self):
        done = self.run_it(self.script)
        self.assertEqual(done.returncode, 127)
        self.assertIn("setup.sh", done.stderr)


class OtherOutputs(unittest.TestCase):
    """Without a run folder, --output is a name that the person types."""

    def test_only_own_files_are_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder).resolve()
            source, out = tmp / "in.json", tmp / "out.json"
            source.write_text("{}")
            self.assertEqual(shorts_run.claim_output(out, "a.py", [source]), out)
            shorts_run.save_result(out, "a.py", {"made_by": "somebody", "x": "\u4eca"})
            self.assertEqual(json.loads(out.read_text("utf-8")), {"made_by": "a.py", "x": "\u4eca"})
            shorts_run.claim_output(out, "a.py", [source])
            for name, script, inputs in ((out, "b.py", []), (out, "a.py", [out]), (source, "a.py", []), (tmp, "a.py", [])):
                with self.subTest(name=name, script=script), self.assertRaises(shorts_run.RunError):
                    shorts_run.claim_output(name, script, inputs)
            (tmp / "new.json.part").write_text("mine")
            with self.assertRaises(shorts_run.RunError):
                shorts_run.claim_output(tmp / "new.json", "a.py")

    def test_every_script_asks_before_it_works(self):
        """An own file under --output stays, whatever else is wrong with the command."""
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder).resolve()
            clip, mine = tmp / "clip_01.mp4", tmp / "settings.json"
            clip.write_bytes(b"x")
            text = '{"captions": [{"text": " a", "startMs": 0, "endMs": 9}], "segments": []}'
            (tmp / "t.json").write_text(text)
            mine.write_text('{"important": "settings"}')
            for script, args in {
                "transcribe.py": [clip], "detect_content.py": [clip], "clean_captions.py": ["--transcript", tmp / "t.json"],
                "snap_boundaries.py": ["--segments", tmp / "t.json", "--transcript", tmp / "t.json", "--input-video", clip],
                "compute_reframe.py": ["--clips-dir", tmp, "--content-type", "screen"],
            }.items():
                with self.subTest(script=script):
                    done = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / script), *map(str, args), "--output", str(mine)],
                                          capture_output=True, text=True, timeout=60)
                    self.assertEqual(done.returncode, 1)
                    self.assertIn("was not written by this script", done.stderr)
                    self.assertEqual(mine.read_text(), '{"important": "settings"}')


if __name__ == "__main__":
    unittest.main()
