"""Cut points: the length limit, room around words, and a silence scan that cannot stop the work.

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
import snap_boundaries as snap  # noqa: E402

FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")


def words(count=700, step=0.5, spoken=0.4, sentence=10):
    """A word every half second, a sentence every five seconds: "w9." ends at 4.9, 9.9, 14.9 ..."""
    return [{"text": f"w{i}." if i % sentence == sentence - 1 else f"w{i}",
             "start": round(i * step, 3), "end": round(i * step + spoken, 3)} for i in range(count)]


def cut(start, end, spoken=None, silences=(), duration=350.0):
    return snap.snap_segment(spoken or words(), list(silences), {"start": start, "end": end}, duration)


class Limits(unittest.TestCase):
    def test_a_hundred_seconds_stay(self):
        start, end, capped = cut(10, 110)
        self.assertFalse(capped)
        self.assertGreater(end - start, 99)

    def test_over_the_cap_ends_at_a_sentence(self):
        start, end, capped = cut(10, 300)
        self.assertTrue(capped)
        self.assertAlmostEqual(cut(13, 300, words(sentence=26))[1], 181.95, delta=0.06)   # 11 s back, to a sentence
        self.assertLessEqual(end - start, 180)
        self.assertAlmostEqual(end, 189.9)   # it starts at 9.9, and a sentence ends exactly 180 s later

    def test_without_a_sentence_the_cap_ends_at_a_word(self):
        spoken = words(sentence=10 ** 6)
        start, end, capped = cut(10, 300, spoken)
        self.assertTrue(capped and end - start <= 180)
        self.assertTrue(all(not w["start"] < end < w["end"] for w in spoken))

    def test_looking_for_a_sentence_end_never_passes_the_cap(self):
        spoken = words(sentence=371)   # one sentence end only, at 185.4
        start, end, capped = cut(5.0, 184.4, spoken)
        self.assertTrue(capped and end - start <= 180)

    def test_short_choices_stay_short(self):
        spoken = words(sentence=8)     # sentences end at 3.9, 7.9 ...
        start, end, _ = cut(0, 3.8, spoken)
        self.assertLess(end - start, 5)
        self.assertGreaterEqual(end - start, 3)
        start, end, _ = cut(0, 5.0, spoken)
        self.assertGreaterEqual(end - start, 5)

    def test_the_minimum_holds_at_the_end_of_the_video(self):
        start, end, _ = cut(340.6, 346.0, words(692), duration=346.0)
        self.assertGreaterEqual(end - start, 5)
        self.assertLessEqual(end, 346.0)


class Room(unittest.TestCase):
    def test_padding_never_reaches_another_word(self):
        spoken = words()
        for a, b in ((10, 40), (12.2, 33.3), (7.7, 90.1)):
            with self.subTest(a=a, b=b):
                start, end, _ = cut(a, b, spoken)
                self.assertTrue(all(not w["start"] < t < w["end"] for w in spoken for t in (start, end)))

    def test_room_before_the_first_word(self):
        spoken = words()[30:]                       # the first word starts at 15.0
        self.assertAlmostEqual(cut(15, 40, spoken)[0], 14.85)
        self.assertAlmostEqual(cut(20, 40)[0], 19.9)  # the word before ends at 19.9

    def test_silence_moves_a_cut_only_inside_the_gap(self):
        spoken = [{"text": "Before.", "start": 8.0, "end": 9.0}, {"text": "Go", "start": 10.0, "end": 12.0},
                  {"text": "on.", "start": 12.0, "end": 19.0}, {"text": "After.", "start": 20.0, "end": 21.0}]
        start, end, _ = cut(10, 19, spoken, [(7.0, 7.9), (9.2, 9.8), (19.4, 19.9)])
        self.assertTrue(9.2 <= start <= 9.8, start)
        self.assertTrue(19.4 <= end <= 19.9, end)
        start, end, _ = cut(10, 19, spoken, [(7.0, 7.9), (21.5, 22.0)])
        self.assertTrue(start >= 9.0 and end <= 20.0)


@unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
class CommandLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        cls.video = cls.tmp / "Zoë's \"best\" talk.mp4"
        # Sound for 4.9 of every 5 seconds would give no silence; half a second of quiet does.
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=gray:size=64x64:rate=5:duration=60",
                        "-f", "lavfi", "-i", "sine=duration=60", "-af", "volume=0:enable='lt(mod(t,5),0.5)'",
                        str(cls.video)], check=True, timeout=60)

    def setUp(self):
        self.transcript = self.tmp / "t.json"
        self.segments = self.tmp / "s.json"
        self.out = self.tmp / "o.json"
        self.out.unlink(missing_ok=True)
        spoken = [{**w, "word": w["text"]} for w in words(118)]
        self.data = {"segments": [{"start": 0, "end": 59, "text": "", "words": spoken}], "captions": []}
        self.transcript.write_text(json.dumps(self.data))
        self.segments.write_text(json.dumps({"segments": [{"id": 1, "start": 10, "end": 40}]}))

    def cli(self, *more, video=None, run=None):
        args = ["--run", run] if run else ["--segments", self.segments, "--transcript", self.transcript,
                                           "--input-video", video or self.video, "--output", self.out]
        return subprocess.run([sys.executable, "-I", str(ROOT / "scripts/snap_boundaries.py"), *map(str, (*args, *more))],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    def test_silences_have_the_time_of_the_whole_video(self):
        found = snap.detect_silences(self.video, 18.0, 4.0)
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0][0], 20.0, delta=0.1)
        self.assertAlmostEqual(found[0][1], 20.5, delta=0.1)

    def test_old_options_work_and_the_scan_is_reported(self):
        done = self.cli()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["silence_scan"], "ok")
        self.assertIn("duration", json.loads(self.out.read_text())["segments"][0])
        self.assertEqual(json.loads(self.cli("--no-silence").stdout)["silence_scan"], "skipped")

    def test_a_slow_or_failed_scan_leaves_the_word_times(self):
        segments, real = [{"start": 10, "end": 40}], subprocess.run
        for problem in (subprocess.TimeoutExpired("ffmpeg", 1), subprocess.CompletedProcess([], 1, "", "broken sound")):
            with self.subTest(problem=problem):
                effect = {"side_effect": problem} if isinstance(problem, Exception) else {"return_value": problem}
                with mock.patch.object(subprocess, "run", **effect) as run:
                    silences, said = snap.scan_around(self.video, words(118), segments, 60.0)
                self.assertEqual(silences, [])
                self.assertTrue(said.startswith("failed: "), said)
                self.assertIn("-vn", run.call_args.args[0])
        self.assertIs(subprocess.run, real)

    def test_broken_input_is_an_error_without_traceback(self):
        broken = self.tmp / "broken.mp4"
        broken.write_bytes(b"not a video")
        results = [self.cli(video=broken), self.cli(video=self.tmp / "missing.mp4")]
        for text in ("{", "{}", '{"segments": [{"words": [{"word": "a"}]}]}'):
            self.transcript.write_text(text)
            results.append(self.cli())
        for done in results:
            self.assertEqual((done.returncode, done.stdout), (1, ""))
            self.assertIn("error", json.loads(done.stderr))
        self.assertFalse(self.out.exists())

    def test_a_bad_segments_file_goes_no_further(self):
        self.segments.write_text(json.dumps({"segments": [{"id": 1, "start": 40, "end": 10}]}))
        done = self.cli()
        self.assertEqual((done.returncode, self.out.exists()), (1, False))
        self.assertEqual(len(json.loads(done.stderr)["problems"]), 1)

    def test_a_run_refuses_the_transcript_of_another_video(self):
        with mock.patch.dict(os.environ, {"SHORTS_TMP": str(self.tmp / "runs")}):
            run = shorts_run.new(self.video)
        shorts_run.write_json(run.path("approved"), {"segments": [{"id": 1, "start": 10, "end": 40}], "style": "bold",
                                                     "platform": "all", "content_type": "screen"})
        shorts_run.write_json(run.path("transcript"), {**self.data, "source": run.data["input"]})
        self.assertEqual(self.cli(run=run.dir).returncode, 0)
        shorts_run.write_json(run.path("transcript"), {**self.data, "source": {**run.data["input"], "path": "/b.mp4"}})
        run.path("snapped").unlink()
        done = self.cli(run=run.dir)
        self.assertEqual((done.returncode, run.path("snapped").exists()), (1, False))
        self.assertIn("/b.mp4", done.stderr)


if __name__ == "__main__":
    unittest.main()
