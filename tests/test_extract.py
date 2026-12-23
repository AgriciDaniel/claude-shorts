"""Clips start on the exact frame, have picture and sound, and a failed one is said to have failed.

Run: python3 -m unittest discover -s tests -v
"""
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
import shorts_run  # noqa: E402
from check_segments import probe_video  # noqa: E402


def ff(*args):
    return subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, capture_output=True, timeout=60).stdout


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg is not installed")
class Extract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        cls.video = cls.tmp / "Zoë's \"best\" talk.mp4"
        # The brightness of each frame is its number, and a key frame comes only every 4 seconds.
        ff("-f", "lavfi", "-i", "color=black:size=64x64:rate=10:duration=20,format=yuv420p,geq=lum='16+N':cb=128:cr=128",
           "-f", "lavfi", "-i", "sine=duration=20", "-c:v", "libx264", "-g", "40", "-crf", "1", cls.video)

    def setUp(self):
        self.segments = self.tmp / "s.json"
        self.clips = self.tmp / "my clips"
        shutil.rmtree(self.clips, ignore_errors=True)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(ROOT / "scripts/extract_clips.py"), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", timeout=90)

    def explicit(self, video, *segments):
        self.segments.write_text(json.dumps({"segments": list(segments)}))
        return self.cli("--segments", self.segments, "--input-video", video, "--clips-dir", self.clips)

    def first_frame(self, clip):
        gray = ff("-i", clip, "-frames:v", "1", "-vf", "format=yuv420p,extractplanes=y", "-f", "rawvideo", "-")
        return gray[len(gray) // 2] - 16

    def test_a_copy_starts_on_the_exact_frame(self):
        with mock.patch.dict(os.environ, {"SHORTS_TMP": str(self.tmp / "runs")}):
            run = shorts_run.new(self.video)
        shorts_run.write_json(run.path("snapped"), {"segments": [{"id": 1, "start": 7.35, "end": 13.35}, {"id": 12, "start": 1, "end": 5}],
                                                    "style": "bold", "platform": "all", "content_type": "screen"})
        done = self.cli("--run", run.dir)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([c["method"] for c in json.loads(done.stdout)["clips"]], ["copy", "copy"])
        self.assertAlmostEqual(self.first_frame(run.clip(1)), 74, delta=1)
        self.assertAlmostEqual(probe_video(run.clip(1))["duration"], 6, delta=0.3)
        self.assertEqual(sorted(p.name for p in run.path("clips").iterdir()), ["clip_01.mp4", "clip_12.mp4"])

    def test_what_mp4_cannot_hold_is_encoded(self):
        odd = self.tmp / "odd.mkv"
        ff("-i", self.video, "-c:v", "copy", "-c:a", "pcm_s16le", odd)
        done = self.explicit(odd, {"id": 1, "start": 7.35, "end": 13.35})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["clips"][0]["method"], "encoded")
        clip = self.clips / "clip_01.mp4"
        self.assertEqual({k: probe_video(clip)[k] for k in ("video", "audio")}, {"video": "h264", "audio": "aac"})
        self.assertAlmostEqual(self.first_frame(clip), 74, delta=2)

    def level(self, clip, second):
        """The brightness number of the picture that is seen at this second."""
        gray = ff("-i", clip, "-vf", f"trim=start={second},format=yuv420p,extractplanes=y", "-frames:v", "1", "-f", "rawvideo", "-")
        return gray[len(gray) // 2] - 16

    def test_a_picture_that_stands_still_keeps_its_length(self):
        """Screen recorders write a frame only when something moves. Here nothing does from second 6 to 16."""
        still = self.tmp / "still.mp4"
        ff("-i", self.video, "-vf", "select='lt(t,6)+gt(t,16)'", "-fps_mode", "vfr", "-c:v", "libx264", "-g", "40", "-crf", "1",
           "-c:a", "copy", still)
        done = self.explicit(still, {"id": 1, "start": 4, "end": 12}, {"id": 2, "start": 8, "end": 14}, {"id": 3, "start": 9, "end": 18})
        self.assertEqual(done.returncode, 0, done.stderr)
        for number, length, at in ((1, 8, {0.5: 45, 7: 59}), (2, 6, {0: 59, 5: 59}), (3, 9, {0: 59, 6: 59, 8: 170})):
            clip = self.clips / f"clip_{number:02d}.mp4"
            media = probe_video(clip)
            self.assertAlmostEqual(media["duration"], length, delta=0.2)
            self.assertAlmostEqual(media["video_sec"], length, delta=0.2)
            for second, frame in at.items():
                with self.subTest(clip=number, second=second):
                    self.assertAlmostEqual(self.level(clip, second), frame, delta=2)

    def test_a_cut_that_starts_in_a_still_part_shows_the_right_picture(self):
        """A copy has the right length there, but the picture runs ahead of the sound when it is rendered."""
        for name, moving, segment, seen in (
                ("mostly still", "lt(mod(t,6),1)", (9.3, 12.9), {0: 69, 2: 69, 3.2: 125}),
                ("one still part, so the average rate is nearly full", "lt(t,7)+gt(t,8.5)", (7.5, 14), {0: 69, 0.8: 69, 2: 95, 5: 125})):
            with self.subTest(name):
                shutil.rmtree(self.clips, ignore_errors=True)
                still = self.tmp / "still.mp4"
                ff("-i", self.video, "-vf", f"select='{moving}'", "-fps_mode", "vfr", "-c:v", "libx264", "-g", "40", "-crf", "1",
                   "-c:a", "copy", still)
                done = self.explicit(still, {"id": 1, "start": segment[0], "end": segment[1]})
                clip = json.loads(done.stdout)["clips"][0]
                self.assertEqual(clip["method"], "encoded")
                self.assertIn("stands still", clip["reason"])
                for second, frame in seen.items():
                    self.assertAlmostEqual(self.level(clip["clip"], second), frame, delta=2, msg=f"second {second}")

    def test_odd_sizes_can_be_encoded(self):
        # Only encoders that the skill needs too: the ffmpeg of Homebrew has no libvorbis.
        odd = self.tmp / "odd.mkv"
        ff("-t", "6", "-i", self.video, "-vf", "scale=65:37", "-c:v", "libx264", "-pix_fmt", "yuv444p", "-c:a", "aac", odd)
        done = self.explicit(odd, {"id": 1, "start": 1, "end": 5})
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_failed_clip_is_an_error_and_leaves_no_old_one(self):
        """The picture ends after 5 seconds here, so the second clip has none."""
        short = self.tmp / "short.mp4"
        ff("-t", "5", "-i", self.video, "-i", self.video, "-map", "0:v", "-map", "1:a", "-c", "copy", short)
        with mock.patch.dict(os.environ, {"SHORTS_TMP": str(self.tmp / "runs")}):
            run = shorts_run.new(short)
        run.clip(2).write_bytes(b"old")
        shorts_run.write_json(run.path("snapped"), {"segments": [{"id": 1, "start": 0, "end": 4}, {"id": 2, "start": 12, "end": 18}],
                                                    "style": "bold", "platform": "all", "content_type": "screen"})
        done = self.cli("--run", run.dir)
        held = self.explicit(short, {"id": 1, "start": 2, "end": 9})
        self.assertIn("the picture of the video ends at 5", json.loads(held.stdout)["clips"][0]["note"])
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        error = json.loads(done.stderr.strip().splitlines()[-1])
        self.assertEqual(([c["id"] for c in error["clips"]], [f["id"] for f in error["failed"]]), ([1], [2]))
        self.assertEqual([p.name for p in run.path("clips").iterdir()], ["clip_01.mp4"])

    def test_the_source_and_other_files_are_never_a_target(self):
        """The source is clip_01.mp4 in the target folder, or a file of the person has that name."""
        self.clips.mkdir()
        source, linked = self.clips / "clip_02.mp4", self.tmp / "linked.mp4"
        shutil.copy(self.video, source)
        os.link(source, linked)
        before = source.read_bytes()
        for video in (source, linked):
            done = self.explicit(video, {"id": 1, "start": 0, "end": 5}, {"id": 2, "start": 5, "end": 10})
            self.assertEqual(done.returncode, 1)
            self.assertIn("source video", json.loads(done.stderr)["error"])
            self.assertEqual([p.name for p in self.clips.iterdir()], ["clip_02.mp4"], "nothing is cut before the check")
            self.assertEqual(source.read_bytes(), before)
        for name in ("clip_02.mp4", "clip_02.mp4.part.mp4"):
            shutil.rmtree(self.clips)
            self.clips.mkdir()
            (self.clips / name).write_bytes(b"mine")
            done = self.explicit(self.video, {"id": 1, "start": 0, "end": 5}, {"id": 2, "start": 5, "end": 10})
            self.assertIn("is there already", done.stderr)
            self.assertEqual({p.name: p.read_bytes() for p in self.clips.iterdir()}, {name: b"mine"})

    def test_no_sound_is_refused(self):
        mute = self.tmp / "mute.mp4"
        ff("-i", self.video, "-an", "-c", "copy", mute)
        done = self.explicit(mute, {"id": 1, "start": 0, "end": 5})
        self.assertEqual(done.returncode, 1)
        self.assertIn("no sound", json.loads(done.stderr)["error"])


if __name__ == "__main__":
    unittest.main()
