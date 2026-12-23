"""validate.sh must pass a good export, fail a bad one, and say what it could not check.

ffprobe's csv writer ends the line with a comma when a stream has side data,
such as the ICC profile that Remotion 4.0.423 writes or a rotation tag. The
validator then read "1080," instead of "1080" and rejected the file.

Needs ffmpeg, ffprobe and jq. Run: python3 -m unittest test_validate
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_export import BSD_PASTE, TOOLS, ffmpeg, make_clip, make_run, script, segment, shim


@unittest.skipUnless(all(map(shutil.which, TOOLS)), "needs ffmpeg, ffprobe and jq")
class Validate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / "out"
        self.out.mkdir()

    def clip(self, name, size="1080x1920", rate=30, seconds=3, extra=()):
        return make_clip(self.out / name, size=size, rate=rate, seconds=seconds, extra=extra)

    def validate(self, *args, env=None):
        done = script("validate.sh", *(args or ("--output-dir", self.out)), env=env)
        result = json.loads(done.stdout)
        self.assertEqual(done.returncode, 0 if result["pass"] else 1, done.stderr)
        return result

    def issues(self, *args, **kw):
        return {f["file"]: f["issues"] for f in self.validate(*args, **kw)["files"]}

    def test_plain_file_passes_as_valid_json(self):
        self.clip("short_01_yt.mp4")
        result = self.validate()
        self.assertTrue(result["pass"])
        self.assertEqual(result["files"][0]["not_checked"], [])

    def test_file_with_side_data_passes(self):
        plain = make_clip(self.tmp / "plain.mp4", size="1080x1920")
        target = self.out / "short_01_yt.mp4"
        ffmpeg("-display_rotation", "180", "-i", plain, "-c", "copy", target)
        side_data = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", str(target)],
            capture_output=True, text=True, timeout=60).stdout
        self.assertIn("[SIDE_DATA]", side_data, "fixture lost its side data")
        self.assertEqual(self.issues(), {"short_01_yt.mp4": []})

    def test_wrong_size_and_codec_still_fail(self):
        self.clip("short_01_yt.mp4", size="720x1280", extra=("-c:v", "mpeg4"))
        self.assertEqual(self.issues()["short_01_yt.mp4"], [
            "Resolution is 720x1280, expected 1080x1920",
            "Video codec is mpeg4, expected h264",
        ])

    def test_junk_and_silence_fail(self):
        (self.out / "short_01_yt.mp4").write_text("this is not a video")
        self.clip("short_02_yt.mp4", extra=("-af", "volume=0"))
        self.clip("short_03_yt.mp4", extra=("-an",))
        found = self.issues()
        self.assertEqual(found["short_01_yt.mp4"], ["File is not playable or corrupt"])
        self.assertIn("silent", found["short_02_yt.mp4"][0])
        self.assertEqual(found["short_03_yt.mp4"], ["No audio track found"])

    def test_duration_limits(self):
        self.clip("short_01_yt.mp4", seconds=2)
        self.clip("short_02_yt.mp4", seconds=2.6)
        self.clip("short_03_yt.mp4", seconds=180, rate=1)
        self.clip("short_04_yt.mp4", seconds=182, rate=1)
        found = self.issues()
        self.assertEqual([name for name, issues in found.items() if issues], ["short_01_yt.mp4", "short_04_yt.mp4"])

    def test_frame_rate(self):
        for name, rate in (("short_01_tt.mp4", "24000/1001"), ("short_02_ig.mp4", 60),
                           ("short_03_tt.mp4", 15), ("short_04_yt.mp4", 15)):
            self.clip(name, rate=rate)
        files = {f["file"]: f for f in self.validate()["files"]}
        self.assertEqual(files["short_01_tt.mp4"]["fps"], 23.976)
        self.assertEqual([n for n, f in files.items() if not f["pass"]], ["short_03_tt.mp4"])
        # YouTube names no limit, so this is only a warning.
        self.assertEqual(files["short_04_yt.mp4"]["warnings"], ["Frame rate is 15, outside 23 to 60"])

    def test_size_limits(self):
        for name in ("short_01_yt.mp4", "short_01_tt.mp4", "short_01_ig.mp4"):
            os.truncate(self.clip(name), 301_000_000)  # a sparse file takes no space
        self.assertEqual({n: bool(i) for n, i in self.issues().items()},
                         {"short_01_ig.mp4": True, "short_01_tt.mp4": False, "short_01_yt.mp4": False})

    def test_volume_that_cannot_be_measured_is_named(self):
        self.clip("short_01_yt.mp4")
        shim(self.tmp / "tools", "ffmpeg", "exit 1\n")
        env = {"PATH": f"{self.tmp / 'tools'}:{os.environ['PATH']}"}
        result = self.validate(env=env)
        self.assertEqual((result["not_checked"], result["files"][0]["not_checked"]), (1, ["volume"]))
        self.assertIn("volume", script("validate.sh", "--output-dir", self.out, env=env).stderr)

    def test_mac_tools_comma_locale_and_no_bc(self):
        self.clip("short_01_yt.mp4", seconds=23, rate=5)
        shim(self.tmp / "tools", "paste", BSD_PASTE % shutil.which("paste"))
        shim(self.tmp / "tools", "bc", "exit 127\n")
        env = {"PATH": f"{self.tmp / 'tools'}:{os.environ['PATH']}", "LC_ALL": "de_DE.UTF-8"}
        self.assertEqual(self.issues(env=env), {"short_01_yt.mp4": []})

    def test_run_checks_its_own_files(self):
        run, env = make_run(self.tmp, self.out, [segment(1), segment(2), segment(3, 6.0)], platform="tiktok")
        for number in (1, 2, 3):
            run.rendered(number).write_bytes(b"x")
        self.clip("short_01_tt.mp4")
        self.clip("short_03_tt.mp4")
        self.clip("short_09_tt.mp4", size="720x1280")  # of another run
        found = self.issues("--run", run.dir, env=env)
        self.assertEqual(found["short_01_tt.mp4"], [])
        self.assertIn("missing", found["short_02_tt.mp4"][0])
        self.assertIn("the segment lasts 6", found["short_03_tt.mp4"][0])
        self.assertEqual(len(found), 3)
        self.assertIn("short_01_ig.mp4", self.issues("--run", run.dir, "--platform", "instagram", env=env))

    def test_an_older_export_is_not_the_result_of_this_run(self):
        """After a failed render the export rightly keeps the older file under its name."""
        run, env = make_run(self.tmp, self.out, [segment(1), segment(2)], platform="tiktok")
        for number in (1, 2):
            self.clip(f"short_0{number}_tt.mp4")
        run.rendered(2).write_bytes(b"x")
        os.utime(self.out / "short_02_tt.mp4", (1000, 1000))
        found = self.issues("--run", run.dir, env=env)
        self.assertIn("not rendered", found["short_01_tt.mp4"][0])
        self.assertIn("older than the render", found["short_02_tt.mp4"][0])

    def test_a_damaged_picture_fails(self):
        clip = self.clip("short_01_yt.mp4", extra=("-bf", "0"))
        packets = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pos,size", "-of",
                                  "csv=p=0", str(clip)], capture_output=True, text=True, timeout=60).stdout.split()
        with clip.open("r+b") as handle:
            for size, position in (map(int, p.split(",")[:2]) for p in packets[2:]):
                handle.seek(position)
                handle.write(bytes(size))
        self.assertIn("picture cannot be played", self.issues()["short_01_yt.mp4"][0])

    def test_usage_errors(self):
        for args in ([], ["--output-dir"], ["--run"], ["--wrong"], ["--output-dir", self.out, "--platform", "x"]):
            done = script("validate.sh", *args)
            self.assertEqual(done.returncode, 2, args)
            self.assertFalse(json.loads(done.stderr)["pass"])
        self.assertEqual(script("validate.sh", "--output-dir", self.out).returncode, 1)  # empty folder
        self.assertEqual(script("validate.sh", "--help").returncode, 0)


if __name__ == "__main__":
    unittest.main()
