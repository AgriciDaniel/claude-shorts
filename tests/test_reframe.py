"""The crop fits the source, stands on a person, and follows the rotation tag.

Run: python3 -m unittest discover -s tests -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_faces import ROOT, film, needs_cv2, needs_ffmpeg, picture

import compute_reframe  # noqa: E402  (test_faces put scripts/ on the path)
import face_detector  # noqa: E402
import shorts_run  # noqa: E402


def seen(x, t=0.0, size=0.02, y=0.4):
    return {"t": t, "x_center": x, "y_center": y, "size": size}


class Crop(unittest.TestCase):
    def test_stays_inside_and_never_shows_a_bar(self):
        sizes = [(1920, 1080), (3840, 2160), (1080, 1920), (1080, 2340), (720, 1280), (607, 1080), (406, 720),
                 (1000, 1000), (101, 999), (2560, 1080)]
        for w, h in sizes:
            for x in (0.0, 0.4, 1.0):
                for crop in (compute_reframe.compute_crop_faces(w, h, [seen(x, y=x)])[0],
                             compute_reframe.compute_crop_screen_static(w, h)):
                    with self.subTest(source=(w, h), x=x, crop=crop):
                        self.assertTrue(0 <= crop["x"] and crop["x"] + crop["w"] <= w)
                        self.assertTrue(0 <= crop["y"] and crop["y"] + crop["h"] <= h)
            # A face crop fills 1080x1920: scaled to 1080 wide it is at least 1920 high.
            crop = compute_reframe.compute_crop_faces(w, h, [seen(.4)])[0]
            self.assertGreaterEqual(crop["h"] * 1080 / crop["w"], 1920 - 1e-6, (w, h, crop))

    def test_landscape_is_as_before(self):
        self.assertEqual(compute_reframe.compute_crop_faces(1920, 1080, [seen(.5)])[0],
                         {"x": 657, "y": 0, "w": 607, "h": 1080})
        self.assertEqual(compute_reframe.compute_crop_screen_static(1920, 1080), {"x": 432, "y": 0, "w": 1056, "h": 1080})

    def test_portrait_screen_recording_keeps_its_full_width(self):
        self.assertEqual(compute_reframe.compute_crop_screen_static(1080, 1920)["w"], 1080)


class OnePerson(unittest.TestCase):
    def crop(self, faces):
        crop, _, places, side = compute_reframe.compute_crop_faces(1920, 1080, faces)
        return crop, places, side

    def test_never_the_gap_between_two(self):
        # The case of the audit: the biggest face switches between 25 and 75 percent.
        faces = [seen(x, t) for t, x in enumerate((.25, .75, .25, .75, .25))]
        crop, places, side = self.crop(faces)
        self.assertEqual((places, side), (2, "left"))
        self.assertTrue(crop["x"] <= 480 <= crop["x"] + crop["w"], crop)

    def test_equally_often_takes_the_bigger_face(self):
        faces = [seen(x, t, size) for t in range(5) for x, size in ((.2, .01), (.8, .02))]
        self.assertEqual(self.crop(faces)[1:], (2, "right"))

    def test_more_often_beats_bigger(self):
        faces = [seen(.2, t) for t in range(4)] + [seen(.8, 9, .2)]
        self.assertEqual(self.crop(faces)[1:], (2, "left"))

    def test_middle_of_three(self):
        faces = [seen(.1, 0), seen(.5, 0), seen(.5, 1), seen(.9, 1)]
        self.assertEqual(self.crop(faces)[1:], (3, "middle"))

    def test_people_close_together_share_the_crop(self):
        crop, places, side = self.crop([seen(.45), seen(.55)])
        self.assertEqual((places, side), (1, "only place"))
        self.assertAlmostEqual(crop["x"] + crop["w"] / 2, 960, delta=2)

    def test_nobody(self):
        crop, places, side = self.crop([])
        self.assertEqual((crop["x"], places, side), (657, 0, "nobody"))


class Rates(unittest.TestCase):
    def fps(self, nominal, average):
        data = {"streams": [{"width": 64, "height": 64, "r_frame_rate": nominal, "avg_frame_rate": average}],
                "format": {"duration": "2.0"}}
        done = subprocess.CompletedProcess([], 0, json.dumps(data).encode(), b"")
        with mock.patch.object(face_detector, "_tool", return_value=done):
            return face_detector.probe("x.mp4")["fps"]

    def test_exact_and_uneven_rates(self):
        self.assertAlmostEqual(self.fps("30000/1001", "2997/100"), 30000 / 1001, places=9)
        self.assertAlmostEqual(self.fps("90000/1", "30/1"), 30)
        self.assertAlmostEqual(self.fps("25/1", "0/0"), 25)
        self.assertAlmostEqual(self.fps("0/0", "0/0"), 30)


@needs_cv2
@needs_ffmpeg
class CommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(ROOT / "scripts/compute_reframe.py"), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=self.tmp,
                              env={**os.environ, "LC_ALL": "C"})

    def folder(self, kind, *options):
        out = self.tmp / "reframe.json"
        done = self.cli("--clips-dir", self.tmp / "clips [1]", "--content-type", kind, "--output", out, *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(out.read_text("utf-8"))["clips"]

    def test_rotated_phone_clip(self):
        clips = self.tmp / "clips [1]"
        clips.mkdir()
        # Upright picture, stored lying down, with the tag that turns it back.
        lying = film(self.tmp / "lying.mp4", picture(1080, 1920, (430, 700, 200)), "-vf", "transpose=clock", rate="30000/1001")
        for number, turn in (("01", "90"), ("02", "-90")):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", turn, "-i", lying, "-c", "copy",
                            clips / f"clip_{number}.mp4"], check=True, timeout=60)
        film(clips / "clip_03.mp4", picture(1280, 720), rate="50")
        found = self.folder("talking-head")
        for name in ("clip_01.mp4", "clip_02.mp4"):
            self.assertEqual(found[name]["source_resolution"], "1080x1920")
            self.assertEqual(found[name]["crop"], {"x": 0, "y": 0, "w": 1080, "h": 1920})
            self.assertAlmostEqual(found[name]["source_fps"], 30000 / 1001, places=6)
        # The right way up: the face is where we drew it.
        self.assertEqual(found["clip_01.mp4"]["faces_seen"], 1)
        self.assertAlmostEqual(found["clip_01.mp4"]["face_positions"][0]["x_center"], 430 / 1080, delta=0.03)
        self.assertEqual((found["clip_03.mp4"]["source_resolution"], found["clip_03.mp4"]["source_fps"]), ("1280x720", 50))
        self.assertEqual(found["clip_03.mp4"]["followed"], "nobody")

    def test_a_still_screen_has_no_pointer_to_follow(self):
        clips = self.tmp / "clips [1]"
        clips.mkdir()
        film(clips / "clip_01.mp4", picture(1280, 720))
        entry = self.folder("screen")["clip_01.mp4"]
        self.assertEqual(entry["strategy"], "framed")
        self.assertNotIn("crop_keyframes", entry)

    def test_the_picture_rests_while_the_pointer_rests(self):
        places = [{"t": t, "x_norm": 0.3 if t < 14 else 0.6} for t in range(17)]
        _, frames = compute_reframe.compute_crop_screen_with_cursor(1920, 1080, places)
        self.assertEqual([f["t"] for f in frames[:3]], [0, 13, 14])
        self.assertEqual(frames[0]["x"], frames[1]["x"])

    def test_two_people_and_moving_cursor(self):
        clips = self.tmp / "clips [1]"
        clips.mkdir()
        film(clips / "clip_01.mp4", picture(1920, 1080, (480, 500, 130), (1440, 500, 160)))
        entry = self.folder("podcast")["clip_01.mp4"]
        self.assertEqual((entry["faces_seen"], entry["followed"], entry["strategy"]), (2, "right", "face-fixed"))
        self.assertTrue(entry["crop"]["x"] < 1300 and entry["crop"]["x"] + entry["crop"]["w"] > 1580, entry["crop"])
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=gray:s=1280x720:r=30:d=4", "-f", "lavfi",
                        "-i", "color=white:s=24x24:r=30:d=4", "-filter_complex", "overlay=x=100+250*t:y=300", "-c:v", "libx264",
                        "-preset", "ultrafast", "-pix_fmt", "yuv420p", clips / "clip_01.mp4"], check=True, timeout=60)
        entry = self.folder("screen")["clip_01.mp4"]
        self.assertEqual(entry["strategy"], "cursor-track")
        self.assertGreater(entry["crop_keyframes"][-1]["x"], entry["crop_keyframes"][0]["x"])

    def test_run_reads_only_its_own_clips(self):
        video = film(self.tmp / "talk é.mp4", picture(640, 360))
        with mock.patch.dict(os.environ, {"SHORTS_TMP": str(self.tmp / "runs")}):
            run = shorts_run.new(video, self.tmp / "out")

        def go():
            return self.cli("--run", run.dir, "--content-type", "screen", "--no-cursor-track")

        def refused(word):
            done = go()
            self.assertEqual(done.returncode, 1)
            self.assertNotIn("Traceback", done.stderr)
            self.assertIn(word, json.loads(done.stderr)["error"])

        refused("snap_boundaries.py")
        run.path("snapped").write_text("{broken", "utf-8")
        refused("snap_boundaries.py")
        shorts_run.write_json(run.path("snapped"), {"segments": [{"id": 2, "start": 0, "end": 1}]})
        run.clip(1).write_bytes(b"left over from somewhere else")
        refused("clip_02.mp4")
        run.clip(2).write_bytes(video.read_bytes())
        done = go()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(list(json.loads(run.path("reframe").read_text("utf-8"))["clips"]), ["clip_02.mp4"])
        video.write_bytes(video.read_bytes() + b"x")
        refused("changed since")

    def test_bad_input_gets_a_message(self):
        clips = self.tmp / "clips"
        for prepare, word in ((lambda: None, "not found"), (clips.mkdir, "No clip_"),
                              (lambda: (clips / "clip_01.mp4").write_text("no video"), "No readable video")):
            prepare()
            done = self.cli("--clips-dir", clips, "--content-type", "podcast", "--output", self.tmp / "r.json")
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertIn(word, json.loads(done.stderr)["error"])
        for wrong in (["--zoom", "0"], ["--run", clips]):
            done = self.cli("--clips-dir", clips, "--content-type", "screen", "--output", self.tmp / "r.json", *wrong)
            self.assertEqual(done.returncode, 2)


if __name__ == "__main__":
    unittest.main()
