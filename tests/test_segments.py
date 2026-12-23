"""A segments file with mistakes never reaches the cutting steps.

Run: python3 -m unittest discover -s tests -v
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_segments  # noqa: E402


def plan(*segments, **more):
    return {"style": "bold", "platform": "tiktok", "content_type": "screen", **more,
            "segments": [{"id": i, "start": 10, "end": 40, "hook_line1": "Hi \"you\" é", **s} for i, s in enumerate(segments, 1)]}


class Check(unittest.TestCase):
    def problems(self, data, duration=300, **more):
        return [p["problem"] for p in check_segments.check(data, duration, **more)[0]]

    def test_a_good_file_passes(self):
        self.assertEqual(check_segments.check(plan({}, {"start": 50, "end": 53}), 300), ([], []))

    def test_each_mistake_is_named(self):
        for text, segment in {
            "whole number": {"id": "1"}, "from 1 to 99": {"id": 100}, "must be numbers": {"start": "10"},
            "0 or later": {"start": -1}, "not after its start": {"end": 9}, "video is 300.0 s": {"start": 290, "end": 320},
            "at least 3 s": {"end": 12}, "limit is 180 s": {"end": 200}, "80 or fewer": {"hook_line1": "x" * 81},
            "one plain line": {"hook_line2": "a\nb"}, "must be text": {"hook_line2": 5},
        }.items():
            with self.subTest(text=text):
                found = self.problems(plan(segment))
                self.assertEqual(len(found), 1, found)
                self.assertIn(text, found[0])
        self.assertIn("used twice", self.problems(plan({}, {"id": 1}))[0])
        self.assertEqual(len(self.problems(plan({}, style="loud", platform="x", content_type=None))), 3)
        self.assertEqual(len(self.problems({"segments": []})), 4)

    def test_true_and_nan_are_not_numbers(self):
        self.assertEqual(len(self.problems(plan({"start": True}, {"end": float("nan")}))), 2)

    def test_the_old_form_may_leave_out_choices_and_be_too_long(self):
        data = {"segments": [{"id": 1, "start": 0, "end": 200}]}
        self.assertEqual(self.problems(data, complete=False), [])
        self.assertEqual(len(check_segments.check(data, 300, complete=False)[1]), 1)
        self.assertEqual(len(self.problems(data)), 4)

    def test_warnings(self):
        long = {"end": 71}
        self.assertIn("YouTube", check_segments.check(plan(long, platform="all"), 300)[1][0]["problem"])
        self.assertEqual(check_segments.check(plan(long, platform="tiktok"), 300)[1], [])
        found = check_segments.check(plan({}, {"start": 100, "end": 130}, {"start": 35, "end": 60}), 300)
        self.assertEqual((found[0], [w["id"] for w in found[1]]), ([], [3]))


class CommandLine(unittest.TestCase):
    def cli(self, text, *args):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "my é segments.json")
            path.write_text(text, encoding="utf-8")
            return subprocess.run([sys.executable, "-I", str(ROOT / "scripts/check_segments.py"), "--segments", str(path), *args],
                                  capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_all_problems_come_at_once(self):
        done = self.cli(json.dumps(plan({"end": 11}, {"id": 0, "hook_line1": "x" * 99})), "--duration", "300")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertEqual([p["id"] for p in json.loads(done.stderr)["problems"]], [1, 0, 0])

    def test_good_file_and_broken_json(self):
        done = self.cli(json.dumps(plan({})), "--duration", "300")
        self.assertEqual((done.returncode, json.loads(done.stdout)["segments"]), (0, 1))
        done = self.cli('{"segments": [')
        self.assertEqual(done.returncode, 1)
        self.assertIn("not valid JSON", json.loads(done.stderr)["error"])


if __name__ == "__main__":
    unittest.main()
