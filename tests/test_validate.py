"""validate.sh must accept a good export whose video stream carries side data.

ffprobe's csv writer ends the line with a comma when a stream has side data,
such as the ICC profile that Remotion 4.0.423 writes or a rotation tag. The
validator then read "1080," instead of "1080" and rejected the file.

Needs ffmpeg, ffprobe and bc. Run: python3 -m unittest discover -s tests -v
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ("ffmpeg", "ffprobe", "bc")


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, timeout=60)


@unittest.skipUnless(all(map(shutil.which, TOOLS)), "needs ffmpeg, ffprobe and bc")
class ValidateSideData(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / "out"
        self.out.mkdir()

    def clip(self, path, size="1080x1920", codec="libx264"):
        ffmpeg("-f", "lavfi", "-i", f"testsrc=size={size}:rate=10:duration=4",
               "-f", "lavfi", "-i", "sine=frequency=1000:duration=4",
               "-c:v", codec, "-pix_fmt", "yuv420p", "-c:a", "aac", path)

    def validate(self):
        run = subprocess.run(["bash", str(ROOT / "scripts/validate.sh"), "--output-dir", str(self.out)],
                             capture_output=True, text=True, timeout=60)
        # The script prints sizes under 1 MB as ".3", which json rejects.
        # That is a separate known problem, so read around it here.
        text = run.stdout.replace('"size_mb":.', '"size_mb":0.')
        return json.loads(text)

    def test_plain_file_passes(self):
        self.clip(self.out / "short_01_yt.mp4")
        self.assertTrue(self.validate()["pass"])

    def test_file_with_side_data_passes(self):
        plain = self.tmp / "plain.mp4"
        self.clip(plain)
        target = self.out / "short_01_yt.mp4"
        ffmpeg("-display_rotation", "180", "-i", plain, "-c", "copy", target)
        side_data = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_streams", str(target)],
            capture_output=True, text=True, timeout=60).stdout
        self.assertIn("[SIDE_DATA]", side_data, "fixture lost its side data")
        result = self.validate()
        self.assertTrue(result["pass"], result["files"])

    def test_wrong_size_and_codec_still_fail(self):
        self.clip(self.out / "short_01_yt.mp4", size="720x1280", codec="mpeg4")
        result = self.validate()
        self.assertFalse(result["pass"])
        self.assertEqual(result["files"][0]["issues"], [
            "Resolution is 720x1280, expected 1080x1920",
            "Video codec is mpeg4, expected h264",
        ])


if __name__ == "__main__":
    unittest.main()
