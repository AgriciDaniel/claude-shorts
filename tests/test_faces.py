"""Faces are found with the model we ship, and the content type follows from them.

No photos of people here: the face is a drawing that YuNet accepts as one.
Run: python3 -m unittest discover -s tests -v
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
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import detect_content  # noqa: E402
import face_detector  # noqa: E402
import shorts_run  # noqa: E402

try:
    import cv2
    import numpy
except ImportError:
    cv2 = None
needs_cv2 = unittest.skipUnless(cv2, "OpenCV is not installed")
needs_ffmpeg = unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")


def draw_face(img, cx, cy, r):
    """A cartoon face around (cx, cy), about 2 * r high."""
    def oval(x, y, a, b, color):
        cv2.ellipse(img, (int(cx + x * r), int(cy + y * r)), (int(a * r), int(b * r)), 0, 0, 360, color, -1, cv2.LINE_AA)
    oval(0, -.25, .85, 1.05, (30, 40, 60))
    oval(0, 0, .72, 1, (150, 180, 225))
    for side in (-.3, .3):
        oval(side, -.15, .15, .08, (245, 245, 245))
        oval(side, -.15, .07, .08, (40, 30, 20))
        oval(side, -.33, .18, .05, (40, 50, 70))
    oval(0, .15, .1, .2, (120, 150, 200))
    oval(0, .5, .28, .09, (90, 90, 190))


def picture(width, height, *faces):
    img = numpy.full((height, width, 3), 110, numpy.uint8)
    for face in faces:
        draw_face(img, *face)
    return img


def film(path, img, *extra, seconds=2, rate="30"):
    """A short video that shows one picture."""
    still = Path(path).with_suffix(".png")
    cv2.imwrite(str(still), img)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", rate, "-t", str(seconds), "-i", still,
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", *extra, path],
                   check=True, timeout=60, stdin=subprocess.DEVNULL)
    still.unlink()
    return Path(path)


def box(size_pct, x=0.5):
    side = (size_pct / 100) ** 0.5
    return {"x": x - side / 2, "y": 0.2, "w": side, "h": side, "score": 0.9}


class Model(unittest.TestCase):
    def test_checksums_agree(self):
        found = hashlib.sha256(face_detector.MODEL.read_bytes()).hexdigest()
        self.assertEqual(found, face_detector.MODEL_SHA256)
        self.assertEqual((ROOT / "models/SHA256SUMS").read_text().split(), [found, face_detector.MODEL.name])

    def test_changed_or_missing_model_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / "model.onnx"
            for content in (None, face_detector.MODEL.read_bytes()[:-1]):
                if content is not None:
                    other.write_bytes(content)
                with self.assertRaisesRegex(face_detector.DetectorError, "Install the skill again"):
                    face_detector.FaceFinder(other)

    def test_no_script_uses_mediapipe(self):
        for name in ("detect_content.py", "compute_reframe.py", "face_detector.py"):
            self.assertNotIn("import mediapipe", (ROOT / "scripts" / name).read_text("utf-8"))


@needs_cv2
class Finder(unittest.TestCase):
    def setUp(self):
        self.finder = face_detector.FaceFinder()

    def test_blank_frame_has_no_face(self):
        self.assertEqual(self.finder.find(numpy.zeros((360, 640, 3), numpy.uint8)), [])

    def test_biggest_first_and_each_once(self):
        faces = self.finder.find(picture(1280, 720, (300, 300, 60), (900, 300, 120)))
        self.assertEqual(len(faces), 2, faces)
        self.assertAlmostEqual(faces[0]["x"] + faces[0]["w"] / 2, 900 / 1280, delta=0.02)
        self.assertAlmostEqual(faces[1]["x"] + faces[1]["w"] / 2, 300 / 1280, delta=0.02)

    def test_small_webcam_face_in_4k(self):
        faces = self.finder.find(picture(3840, 2160, (3500, 1900, 60)))
        self.assertEqual(len(faces), 1, faces)
        self.assertAlmostEqual(faces[0]["x"] + faces[0]["w"] / 2, 3500 / 3840, delta=0.01)

    def test_face_that_fills_the_frame(self):
        faces = self.finder.find(picture(1080, 1920, (540, 900, 550)))
        self.assertEqual(len(faces), 1, faces)


class Classify(unittest.TestCase):
    def kind(self, *frames):
        return detect_content.classify(detect_content.face_statistics(list(frames)))[0]

    def test_types(self):
        self.assertEqual(self.kind(*[[box(6.5)]] * 10), "talking-head")
        self.assertEqual(self.kind(*[[box(1.2, .2), box(1.2, .8)]] * 10), "podcast")
        self.assertEqual(self.kind(*[[]] * 10), "screen")
        self.assertEqual(self.kind(*[[box(6, .9)]] * 10), "screen")

    def test_two_speakers_in_a_corner_are_not_a_podcast(self):
        self.assertEqual(self.kind(*[[box(.05, .87), box(.05, .94)]] * 10), "screen")

    def test_confidence_stays_in_range(self):
        frames = [[box(1, .2), box(1, .8), box(1)]] + [[]] * 5
        kind, confidence = detect_content.classify(detect_content.face_statistics(frames))
        self.assertTrue(0 <= confidence <= 1, (kind, confidence))


@needs_cv2
@needs_ffmpeg
class CommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(ROOT / "scripts/detect_content.py"), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=self.tmp,
                              env={**os.environ, "TMPDIR": str(self.tmp / "temp"), "LC_ALL": "C"})

    def refused(self, done, code=1):
        self.assertEqual(done.returncode, code, done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(done.stdout, "")
        return json.loads(done.stderr.splitlines()[-1])["error"]

    def test_run_and_old_options_agree(self):
        video = film(self.tmp / 'my "talk" é.mp4', picture(1280, 720, (640, 330, 180)))
        with mock.patch.dict(os.environ, {"SHORTS_TMP": str(self.tmp / "runs")}):
            run = shorts_run.new(video, self.tmp / "out")
        (self.tmp / "temp").mkdir()
        done = self.cli("--run", run.dir)
        self.assertEqual(done.returncode, 0, done.stderr)
        found = json.loads(run.path("content_type").read_text("utf-8"))
        self.assertEqual(found, {"made_by": "detect_content.py", **json.loads(done.stdout)})
        self.assertEqual(found["content_type"], "talking-head", found)
        old = self.cli(video, "--output", self.tmp / "new folder/type.json")
        self.assertEqual(old.returncode, 0, old.stderr)
        self.assertEqual(json.loads(old.stdout)["face_stats"], found["face_stats"])
        self.assertEqual(list((self.tmp / "temp").iterdir()), [], "temp files left behind")

    def test_bad_input_gets_a_message(self):
        broken = self.tmp / "broken.mp4"
        broken.write_text("not a video")
        self.assertIn("No readable video", self.refused(self.cli(broken, "--output", self.tmp / "a.json")))
        self.assertIn("not found", self.refused(self.cli(self.tmp / "none.mp4", "--output", self.tmp / "a.json")))
        self.assertIn("not a run folder", self.refused(self.cli("--run", self.tmp)))
        self.assertEqual(self.cli(broken).returncode, 2)


if __name__ == "__main__":
    unittest.main()
