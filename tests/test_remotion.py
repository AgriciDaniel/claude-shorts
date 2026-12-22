"""Remotion must be a version that keeps sound in sync and colors right.

4.0.423 put the sound 43 ms late and wrote full range video with an ICC
profile. The render test needs ffmpeg, ffprobe, node and an installed
remotion/node_modules, and takes about 10 seconds.
Run: python3 -m unittest discover -s tests -v
"""
import array
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REMOTION = ROOT / "remotion"
RATE = 48000
GREEN = (32, 192, 64)


def run(*args):
    env = {**os.environ, "SHORTS_NO_BUNDLE_CACHE": "1"}  # else a render writes into remotion/node_modules
    return subprocess.run([*map(str, args)], check=True, capture_output=True, timeout=90, env=env).stdout


def tone_start(path):
    """Seconds until the first loud sample, counted on the file's own clock."""
    raw = run("ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", RATE,
              "-af", "aresample=async=1:first_pts=0", "-f", "s16le", "-")
    samples = array.array("h", raw)
    return next(i for i, s in enumerate(samples) if abs(s) > 1000) / RATE


class RemotionVersion(unittest.TestCase):
    def test_exact_equal_versions(self):
        wanted = json.loads((REMOTION / "package.json").read_text())["dependencies"]
        locked = json.loads((REMOTION / "package-lock.json").read_text())["packages"]
        names = [n for n in wanted if n == "remotion" or n.startswith("@remotion/")]
        versions = {wanted[n] for n in names}
        self.assertEqual(len(versions), 1, versions)
        version = versions.pop()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$", "must be exact, without a range")
        self.assertGreaterEqual([int(n) for n in version.split(".")], [4, 0, 551])
        for name, entry in locked.items():
            if re.search(r"node_modules/(remotion|@remotion/[^/]+)$", name):
                self.assertEqual(entry["version"], version, name)


@unittest.skipUnless((REMOTION / "node_modules").is_dir()
                     and all(map(shutil.which, ("node", "ffmpeg", "ffprobe"))),
                     "needs node, ffmpeg, ffprobe and remotion/node_modules")
class RemotionRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        tmp = Path(tmp.name)
        (tmp / "clips").mkdir()
        cls.source = tmp / "clips/clip_01.mp4"
        run("ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            "color=c=0x%02X%02X%02X:s=1920x1080:r=30:d=2,format=rgb24," % GREEN +
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
            "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv",
            "-f", "lavfi", "-i", f"sine=frequency=1000:sample_rate={RATE}:duration=2",
            "-af", "volume=enable='lt(t,1)':volume=0",
            "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", cls.source)
        for name, data in (("segments", {"segments": [{"id": 1, "start": 0, "end": 2}]}),
                           ("reframe", {"clips": {}}), ("captions", {"captions": []})):
            (tmp / f"{name}.json").write_text(json.dumps(data))
        run("node", REMOTION / "render.mjs", "--segments", tmp / "segments.json",
            "--reframe", tmp / "reframe.json", "--captions", tmp / "captions.json",
            "--clips-dir", tmp / "clips", "--output-dir", tmp / "render")
        cls.short = tmp / "render/short_01.mp4"

    def test_sound_is_in_sync(self):
        self.assertAlmostEqual(tone_start(self.short), tone_start(self.source), delta=0.010)

    def test_color_is_tagged_and_unchanged(self):
        stream = json.loads(run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams",
                                "-of", "json", self.short))["streams"][0]
        self.assertEqual((stream["pix_fmt"], stream.get("color_space")), ("yuv420p", "bt709"))
        # Read it the way platforms read HD video: as BT.709.
        pixel = run("ffmpeg", "-v", "error", "-ss", "1", "-i", self.short, "-frames:v", "1", "-vf",
                    "crop=16:16:540:900,scale=in_color_matrix=bt709:out_range=pc,format=rgb24",
                    "-f", "rawvideo", "-")[:3]
        for got, want in zip(pixel, GREEN):
            self.assertAlmostEqual(got, want, delta=5, msg=tuple(pixel))


if __name__ == "__main__":
    unittest.main()
