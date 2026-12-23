"""preflight.sh and detect_gpu.sh: valid JSON in every case, and problems found before the work starts.

Run: python3 -m unittest discover -s tests -v
"""
import json
import locale
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from setup_sandbox import ROOT, script

NEEDED = ("ffmpeg", "ffprobe", "jq")


def has_locale(name):
    # Without it bash prints a warning and goes on with a decimal point, so the test would show nothing.
    before = locale.setlocale(locale.LC_NUMERIC)
    try:
        locale.setlocale(locale.LC_NUMERIC, name)
        return True
    except locale.Error:
        return False
    finally:
        locale.setlocale(locale.LC_NUMERIC, before)


@unittest.skipIf(os.name == "nt", "the skill runs in WSL on Windows")
class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def call(self, name, *args, **env):
        done = subprocess.run(["bash", str(self.root / "scripts" / name), *args], cwd=self.tmp,
                              env={**os.environ, "HOME": str(self.tmp), "PATH": f"{self.bin}:{os.environ['PATH']}",
                                   "SHORTS_VENV": str(self.tmp / "env"),
                                   "CLAUDE_CONFIG_DIR": str(self.tmp / ".claude"), **env},
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        return done


@unittest.skipUnless(all(map(shutil.which, NEEDED)), "needs " + ", ".join(NEEDED))
class Preflight(Case):
    @classmethod
    def setUpClass(cls):
        cls.clips = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.clips.cleanup)
        make = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], cwd=cls.clips.name, check=True, timeout=60)
        make("-f", "lavfi", "-i", "testsrc=size=320x180:duration=2.52", "-f", "lavfi", "-i", "sine=duration=2.52",
             "-c:v", "mpeg4", "-c:a", "aac", "plain.mp4")
        make("-display_rotation", "90", "-i", "plain.mp4", "-c", "copy", "turned.mp4")
        make("-i", "plain.mp4", "-an", "-c", "copy", "silent.mp4")
        make("-i", "plain.mp4", "-vn", "-c", "copy", "sound.m4a")
        make("-i", "sound.m4a", "-i", "plain.mp4", "-map", "0:a", "-map", "1:v", "-frames:v", "1", "-c:a", "copy", "-c:v", "mjpeg",
             "-disposition:v", "attached_pic", "cover.m4a")

    def setUp(self):
        super().setUp()
        self.root = self.tmp / "skill with space"
        for name in ("scripts", "models"):
            shutil.copytree(ROOT / name, self.root / name, ignore=shutil.ignore_patterns("__pycache__"))
        script(self.root / "remotion/node_modules/.remotion/x/chrome-headless-shell", "")
        # Packages that can be imported stand for a finished environment.
        site = self.tmp / "site"
        for name in ("faster_whisper", "av", "numpy", "cv2"):
            (site / name).mkdir(parents=True)
            (site / name / "__init__.py").touch()
        script(self.tmp / "env/bin/python3", f'shift\nPYTHONPATH="{site}" exec "{sys.executable}" -S "$@"\n')
        script(self.bin / "node", "echo v24.0.0\n")

    def clip(self, name, source="plain.mp4"):
        shutil.copy(Path(self.clips.name) / source, self.tmp / name)
        return name

    def check(self, *args, passes=True, **env):
        done = self.call("preflight.sh", *args, **env)
        got = json.loads(done.stdout)
        self.assertEqual(got["pass"], passes, got)
        self.assertEqual(done.returncode, 0 if passes else 1, done.stderr)
        self.assertEqual(done.stderr, "")
        return got

    def test_a_path_like_an_address_is_opened_as_a_file(self):
        """Such a folder can lie in a project. The stand-in for ffprobe notes what it is given and opens nothing."""
        script(self.bin / "ffprobe", f'for last; do :; done\nprintf "%s" "$last" > "{self.tmp}/given"\n')
        name = "http:/127.0.0.1/talk.mp4"
        (self.tmp / name).parent.mkdir(parents=True)
        self.clip(name)
        for given, wanted in ((name, f"./{name}"), (f"{self.tmp}/{name}", f"{self.tmp}/{name}")):
            with self.subTest(given):
                self.check(given, passes=False)
                self.assertEqual((self.tmp / "given").read_text(), wanted)

    def test_every_file_name_gives_valid_json(self):
        for name in ("plain.mp4", "my talk.mp4", 'say "hi".mp4', "back\\slash.mp4", "-dash.mp4", "it's é 今日.mp4", "two\nlines.mp4",
                     # ffmpeg reads these as an address or a list, not as the file that is here.
                     "data:talk.mp4", "concat:talk.mp4"):
            with self.subTest(name):
                got = self.check(self.clip(name))
                self.assertEqual(got["input"], name)
                self.assertEqual((got["duration"], got["resolution"]), (2.52, "320,180"))
                self.assertEqual((got["errors"], got["warnings"]), ([], []))

    @unittest.skipUnless(has_locale("de_DE.UTF-8"), "the locale de_DE.UTF-8 is not installed")
    def test_comma_locale(self):
        got = self.check(self.clip("a.mp4"), LC_ALL="de_DE.UTF-8")
        self.assertEqual((got["duration"], got["warnings"]), (2.52, []))

    def test_rotation_counts(self):
        self.assertEqual(self.check(self.clip("a.mp4", "turned.mp4"))["resolution"], "180,320")

    def test_inputs_that_cannot_work(self):
        (self.tmp / "junk.mp4").write_text("no video")
        for name, words in (("gone.mp4", "not found"), ("junk.mp4", "Not a video"),
                            (self.clip("silent.mp4", "silent.mp4"), "no sound track"),
                            (self.clip("sound.m4a", "sound.m4a"), "Not a video"),
                            (self.clip("cover.m4a", "cover.m4a"), "Not a video")):
            with self.subTest(name):
                got = self.check(name, passes=False)
                self.assertEqual(len(got["errors"]), 1, got)
                self.assertIn(words, got["errors"][0])

    def test_free_space_is_checked_where_the_run_folder_will_be(self):
        asked = self.tmp / "asked"
        script(self.bin / "df", f'printf "%s\\n" "$*" >> "{asked}"\n'
                                'echo "Filesystem 1024-blocks Used Available Capacity Mounted on"\n'
                                'echo "//nas/my share 900 899 1 100% /mnt/my disk"\n')
        name = self.clip("a.mp4")
        got = self.check(name, SHORTS_TMP=str(self.tmp / "not yet/there"))
        self.assertIn("Low disk space", got["warnings"][0])
        self.assertIn("SHORTS_TMP", got["warnings"][0])
        self.check(name, SHORTS_TMP="", TMPDIR=str(self.bin))
        self.assertEqual([line.split(" ", 1)[1] for line in asked.read_text().splitlines()], [str(self.tmp), str(self.bin)])

    def test_node_versions(self):
        name = self.clip("a.mp4")
        for version, warns in (("v18.20.1", True), ("v20.0.0", True), ("v22.1.0", False), ("v25.0.0", False)):
            script(self.bin / "node", f"echo {version}\n")
            got = self.check(name)
            self.assertEqual(bool(got["warnings"]), warns, version)
        self.assertNotRegex((ROOT / "scripts/preflight.sh").read_text(), r"(?i)(node(\.js)?|install) ?18")

    def test_missing_parts_are_named_with_the_command(self):
        name = self.clip("a.mp4")
        shutil.rmtree(self.root / "remotion/node_modules/.remotion")
        self.assertIn("Chrome", self.check(name)["warnings"][0])
        shutil.rmtree(self.root / "remotion/node_modules")
        model = next((self.root / "models").glob("*.onnx"))
        model.write_bytes(model.read_bytes()[:-1])
        (self.tmp / "site/cv2/__init__.py").write_text("raise ImportError('broken')")
        errors = self.check(name, passes=False)["errors"]
        self.assertEqual(len(errors), 3, errors)
        for error, words in zip(errors, ("Remotion packages", "cv2", "face model")):
            self.assertIn(words, error)
            self.assertIn(f'bash "{self.root}/setup.sh"', error)
        got = self.check(name, passes=False, SHORTS_VENV=str(self.tmp / "nothing"))
        self.assertEqual(got["venv"], "none")
        # "env" is there and works, but only seen from this folder.
        got = self.check(name, passes=False, SHORTS_VENV="env")
        self.assertEqual(got["venv"], "none")
        self.assertIn("Give the whole path", got["errors"][-1])

    def test_an_old_copy_with_open_rights_is_a_warning(self):
        old = self.tmp / ".claude/skills/shorts"
        for name in ("scripts/snap_boundaries.py", "remotion/render.mjs"):
            script(old / name, "")
        (old / "SKILL.md").write_text("---\nname: shorts\nallowed-tools:\n  - Bash\n  - Read\n---\n")
        warning, = self.check(self.clip("a.mp4"))["warnings"]
        self.assertIn(f"mv {old} ", warning)
        self.assertIn("lets Claude run any command", warning)

    def test_existing_exports_are_mentioned(self):
        (self.tmp / "-out").mkdir()
        (self.tmp / "-out/short_01_yt.mp4").touch()
        self.assertIn("has 1 existing", self.check(self.clip("a.mp4"), "-out")["warnings"][0])

    def test_usage(self):
        done = self.call("preflight.sh")
        self.assertEqual(done.returncode, 2)
        self.assertIn("Usage", json.loads(done.stderr)["error"])
        done = self.call("preflight.sh", "--help")
        self.assertEqual(done.returncode, 0)
        self.assertIn("Usage", done.stdout)


class DetectGpu(Case):
    root = ROOT

    def detect(self):
        done = self.call("detect_gpu.sh")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_card_and_encoders(self):
        script(self.bin / "nvidia-smi", "echo 'NVIDIA \"X\" 5070, 600.1'; echo 'Second, 600.1'\n")
        cases = (("echo ' V....D h264_nvenc NVENC'; echo ' V....D hevc_nvenc NVENC'\n", True, ["h264_nvenc", "hevc_nvenc"]),
                 ("echo ' V....D libx264 H.264'\n", False, []), ("exit 1\n", False, []))
        for body, nvenc, encoders in cases:
            with self.subTest(encoders):
                script(self.bin / "ffmpeg", body)
                got = self.detect()
                self.assertTrue(got["gpu_detected"])
                self.assertEqual((got["gpu_name"], got["driver_version"]), ("NVIDIA X 5070", "600.1"))
                self.assertEqual((got["nvenc_available"], got["encoders"]), (nvenc, encoders))

    def test_broken_driver_is_no_card(self):
        script(self.bin / "nvidia-smi", "echo 'NVIDIA-SMI has failed'; exit 9\n")
        got = self.detect()
        self.assertEqual((got["gpu_detected"], got["gpu_name"], got["nvenc_available"]), (False, "none", False))

    def test_no_perl_patterns(self):
        # grep -P is missing on macOS
        self.assertNotRegex((ROOT / "scripts/detect_gpu.sh").read_text(), r"grep -\w*P")


if __name__ == "__main__":
    unittest.main()
