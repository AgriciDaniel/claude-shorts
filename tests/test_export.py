"""export.sh must deliver exactly this run's shorts, and say so when it cannot.

Needs ffmpeg, ffprobe and jq. Run: python3 -m unittest test_export
SHORTS_TEST_BASH=/path/to/bash-3.2 runs the scripts with that shell instead.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
BASH = os.environ.get("SHORTS_TEST_BASH", "bash")
TOOLS = ("ffmpeg", "ffprobe", "jq")

# Apple's paste prints its usage and stops when no file is named.
BSD_PASTE = '''for last in "$@"; do :; done
[ "$last" = - ] || { echo "usage: paste [-s] [-d delimiters] file ..." >&2; exit 1; }
exec %s "$@"
'''
# An ffmpeg that lists the GPU encoder. The probe with "-f null" and a real encode fail as told.
FAKE_FFMPEG = '''case " $* " in *" -encoders "*) echo " V....D h264_nvenc NVIDIA NVENC H.264 encoder"; exit 0;; esac
case " $* " in
  *lavfi*h264_nvenc*) %(trial)s ;;
  *h264_nvenc*) for last in "$@"; do :; done; printf broken > "$last"; echo "No capable devices found" >&2; exit 171 ;;
  *libx264*) %(cpu)s ;;
esac
exec %(real)s "$@"
'''


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, timeout=60, stdin=subprocess.DEVNULL)


def make_clip(path, color=None, size="270x480", rate=30, seconds=3, extra=()):
    source = f"color=c={color}" if color else "testsrc"
    ffmpeg("-f", "lavfi", "-i", f"{source}{':' if color else '='}size={size}:rate={rate}:duration={seconds}",
           "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", *extra, path)
    return path


def first_pixel(path):
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1", "-vf", "scale=1:1",
                           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60).stdout[:3]


def video_stream(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", str(path)],
                         capture_output=True, text=True, timeout=60).stdout
    return json.loads(out)["streams"][0]


def shim(folder, name, body):
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def make_run(tmp, output_dir, segments, platform="all"):
    """A run folder as the other scripts leave it, and the environment that finds it."""
    import shorts_run
    (tmp / "venv").mkdir()
    shim(tmp / "venv/bin", "python3", f'exec "{sys.executable}" "$@"\n')
    video = tmp / "talk.mp4"
    video.write_bytes(b"not opened by these scripts")
    old = os.environ.get("SHORTS_TMP")
    os.environ["SHORTS_TMP"] = str(tmp / "runs")
    try:
        run = shorts_run.new(video, output_dir)
    finally:
        os.environ.pop("SHORTS_TMP") if old is None else os.environ.update(SHORTS_TMP=old)
    shorts_run.write_json(run.path("snapped"), {"segments": segments, "platform": platform})
    return run, {"SHORTS_VENV": str(tmp / "venv")}


def script(name, *args, env=None, cwd=None):
    return subprocess.run([BASH, str(ROOT / "scripts" / name), *map(str, args)], capture_output=True, text=True,
                          timeout=100, cwd=cwd, env={**os.environ, **(env or {})}, stdin=subprocess.DEVNULL)


def segment(number, seconds=3.0):
    return {"id": number, "start": 10.0, "end": 10.0 + seconds, "duration": seconds}


@unittest.skipUnless(all(map(shutil.which, TOOLS)), "needs ffmpeg, ffprobe and jq")
class Export(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.renders = self.tmp / "renders"
        self.out = self.tmp / "out"
        self.renders.mkdir()

    def export(self, *args, platform="tiktok", env=None, code=0):
        done = script("export.sh", "--input-dir", self.renders, "--output-dir", self.out, "--platform", platform, *args, env=env)
        self.assertEqual(done.returncode, code, done.stderr)
        return json.loads(done.stdout) if done.stdout else None, done.stderr

    def fake_ffmpeg(self, trial="exit 0", cpu=":"):
        shim(self.tmp / "tools", "ffmpeg", FAKE_FFMPEG % {"trial": trial, "cpu": cpu, "real": shutil.which("ffmpeg")})
        return {"PATH": f"{self.tmp / 'tools'}:{os.environ['PATH']}"}

    def no_leftovers(self):
        self.assertEqual([p.name for p in self.out.iterdir() if ".part" in p.name], [])

    def test_a_second_video_replaces_nothing_and_is_the_one_reported(self):
        for color in ("blue", "red", "lime"):
            make_clip(self.renders / "short_01.mp4", color)
            result, _ = self.export(*(["--force"] if color == "lime" else []))
        self.assertGreater(first_pixel(result["files"][0]["file"])[1], 200)
        older = sorted(self.out.glob("*.older-*.mp4"))
        self.assertEqual(len(older), 2)
        self.assertIn(result["files"][0]["older_file_kept"], map(str, older))
        self.assertEqual({max(range(3), key=first_pixel(p).__getitem__) for p in older}, {0, 2})
        # Neither script takes a kept file for a new one.
        listed = json.loads(script("validate.sh", "--output-dir", self.out).stdout)["files"]
        self.assertEqual([f["file"] for f in listed], ["short_01_tt.mp4"])
        again = script("export.sh", "--input-dir", self.out, "--output-dir", self.tmp / "out2", "--platform", "tiktok")
        self.assertEqual(json.loads(again.stdout)["files_written"], 1)
        self.no_leftovers()

    def test_all_platforms_with_the_right_settings(self):
        make_clip(self.renders / "short_01.mp4", rate=60, extra=(
            "-vf", "scale=out_color_matrix=bt709,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"))
        result, _ = self.export(platform="all")
        self.assertEqual((result["shorts_exported"], result["files_written"], result["failed"]), (1, 3, 0))
        for entry in result["files"]:
            stream = video_stream(entry["file"])
            self.assertEqual((stream["profile"], stream["level"], stream["pix_fmt"], stream["avg_frame_rate"]),
                             ("High", 42, "yuv420p", "60/1"))
            self.assertEqual({stream.get(k) for k in ("color_space", "color_transfer", "color_primaries")}, {"bt709"})
            self.assertEqual(entry["duration"], "3s")
            self.assertIn(entry["encoder"], ("h264_nvenc", "libx264"))

    def test_gpu_that_fails_the_trial(self):
        make_clip(self.renders / "short_01.mp4")
        env = self.fake_ffmpeg(trial='echo "Cannot load libnvidia-encode" >&2; exit 171')
        result, err = self.export(env=env)
        self.assertEqual((result["nvenc"], result["files"][0]["encoder"]), (False, "libx264"))
        self.assertIn("Cannot load libnvidia-encode", err)

    def test_gpu_that_fails_later(self):
        make_clip(self.renders / "short_01.mp4")
        result, err = self.export(env=self.fake_ffmpeg())
        self.assertEqual((result["nvenc"], result["files"][0]["encoder"]), (True, "libx264"))
        self.assertIn("No capable devices found", err)
        self.no_leftovers()

    def test_failed_file_is_counted_and_the_others_go_on(self):
        make_clip(self.renders / "short_01.mp4")
        (self.renders / "short_02.mp4").write_text("this is not a video")
        make_clip(self.renders / "short_03.mp4")
        result, err = self.export(code=1)
        self.assertEqual((result["shorts_exported"], result["files_written"], result["failed"]), (2, 2, 1))
        self.assertIn("short_02_tt.mp4", result["failures"][0]["file"])
        self.assertIn("ffmpeg failed", result["failures"][0]["reason"])
        self.assertIn('"error"', err)
        self.no_leftovers()

    def test_failure_leaves_the_old_file_in_place(self):
        make_clip(self.renders / "short_01.mp4")
        result, _ = self.export()
        before = Path(result["files"][0]["file"]).read_bytes()
        self.export(env=self.fake_ffmpeg(cpu='echo "disk full" >&2; exit 1'), code=1)
        self.assertEqual([p.read_bytes() for p in self.out.iterdir()], [before])

    def test_mac_tools_comma_locale_and_no_bc(self):
        make_clip(self.renders / "short_01.mp4")
        shim(self.tmp / "tools", "paste", BSD_PASTE % shutil.which("paste"))
        shim(self.tmp / "tools", "bc", 'echo "bc: command not found" >&2; exit 127\n')
        result, _ = self.export(env={"PATH": f"{self.tmp / 'tools'}:{os.environ['PATH']}", "LC_ALL": "de_DE.UTF-8"})
        self.assertGreater(result["files"][0]["size_mb"], 0)

    def test_names_with_spaces_quotes_and_a_leading_dash(self):
        name = '-my "best" talk\'s: 1'
        (self.tmp / name).mkdir()
        make_clip(self.tmp / name / 'short_a "b" c.mp4')
        done = script("export.sh", "--input-dir", name, "--output-dir", name + " out", "--platform", "tiktok", cwd=self.tmp)
        self.assertEqual(done.returncode, 0, done.stderr)
        path = Path(json.loads(done.stdout)["files"][0]["file"])
        self.assertTrue(path.is_absolute() and path.is_file())
        self.assertEqual(path.name, 'short_a "b" c_tt.mp4')

    def test_usage_errors(self):
        make_clip(self.renders / "short_01.mp4")
        _, err = self.export(platform="facebook", code=2)
        self.assertIn("facebook", json.loads(err)["error"])
        self.assertFalse(self.out.exists())
        for args in ([], ["--platform"], ["--input-dir"], ["--wrong"], ["--run", "a", "--input-dir", "b"]):
            done = script("export.sh", *args)
            self.assertEqual(done.returncode, 2, args)
            self.assertIn("error", json.loads(done.stderr))
        done = script("export.sh", "--help")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("--run", done.stdout)

    def test_no_renders(self):
        result, err = self.export(code=1)
        self.assertIsNone(result)
        self.assertIn("No short_*.mp4", err)

    def test_run_exports_only_its_segments_and_names_a_gap(self):
        run, env = make_run(self.tmp, self.out, [segment(1), segment(2)], platform="tiktok")
        make_clip(run.rendered(1))
        make_clip(run.rendered(9))  # a render that the snapped file does not name
        done = script("export.sh", "--run", run.dir, env=env)
        self.assertEqual(done.returncode, 1)
        result = json.loads(done.stdout)
        self.assertEqual((result["shorts_exported"], result["files_written"], result["failed"]), (1, 1, 1))
        self.assertIn("short_02.mp4 was not rendered", result["failures"][0]["reason"])
        self.assertEqual([p.name for p in self.out.iterdir()], ["short_01_tt.mp4"])

    def test_real_gpu(self):
        trial = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=256x256:duration=0.2",
                                "-c:v", "h264_nvenc", "-f", "null", "-"], capture_output=True, timeout=60)
        if trial.returncode:
            self.skipTest("no working NVIDIA encoder on this machine")
        make_clip(self.renders / "short_01.mp4", size="1080x1920", rate=60)
        result, _ = self.export(platform="all")
        self.assertTrue(result["nvenc"])
        self.assertEqual({f["encoder"] for f in result["files"]}, {"h264_nvenc"})
        checked = script("validate.sh", "--output-dir", self.out)
        self.assertEqual(checked.returncode, 0, checked.stdout)


if __name__ == "__main__":
    unittest.main()
