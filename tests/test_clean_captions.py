"""Corrections are applied by code: spaces and times survive, nothing is removed by accident.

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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import clean_captions  # noqa: E402
import shorts_run  # noqa: E402


class Clean(unittest.TestCase):
    def words(self, text, remove=(), replace=None, language="en"):
        texts = [" " + w for w in text.split()]
        new = clean_captions.clean(texts, set(remove), replace or {}, language)
        return "".join(t for t in new if t is not None).strip()

    def test_a_sentence_mark_moves_to_the_word_before(self):
        self.assertEqual(self.words("It works, um. Then stop.", [2]), "It works. Then stop.")
        self.assertEqual(self.words("Is it right? Yes.", [2]), "Is it? Yes.")
        self.assertEqual(self.words("It works. Um. Then stop.", [2]), "It works. Then stop.")

    def test_the_next_word_gets_a_capital_when_a_sentence_began(self):
        self.assertEqual(self.words("Um, so we begin.", [0]), "So we begin.")
        self.assertEqual(self.words("Done. Um, iPhone sales grew.", [1]), "Done. iPhone sales grew.")
        self.assertEqual(self.words("said no. But then we left", [1, 2]), "said. Then we left")
        self.assertEqual(self.words("the U.S. um, government", [2]), "the U.S. government")
        self.assertEqual(self.words("we, um, left", [1]), "we, left")

    def test_replacements_keep_the_leading_space_rule_of_the_word(self):
        self.assertEqual(clean_captions.clean([" Free", " habits"], set(), {0: "Three"}, "en"), [" Three", " habits"])
        self.assertEqual(clean_captions.clean(["今日", "は"], set(), {0: "昨日"}, "ja"), ["昨日", "は"])
        self.assertEqual(clean_captions.clean(["今日", "は"], set(), {0: "昨日"}), ["昨日", "は"])

    def test_lost_spaces_are_restored(self):
        self.assertEqual(clean_captions.clean(["We", "sell", "-off", "it"], set(), {}, "en"), [" We", " sell", "-off", " it"])

    def test_only_sounds_count_as_fillers(self):
        texts = [" Um,", " uh", " Hmm.", " ERM", " uhm", " like", " right", " actually", " umbrella", " Uh", "-huh"]
        self.assertEqual([i for i in range(len(texts)) if clean_captions.is_filler(texts, i)], [0, 1, 2, 3, 4])


class CommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.source = self.tmp / "my é transcript.json"
        self.data = {"language": "en", "source": None, "untrusted": True, "segments": [{"start": 0, "end": 5, "text": "x"}],
                     "captions": [{"text": " " + w, "startMs": i * 100, "endMs": i * 100 + 90} for i, w in
                                  enumerate("Um, free habits, uh, saved my like shop. It is good now.".split())]}
        self.source.write_text(json.dumps(self.data), encoding="utf-8")
        self.out = self.tmp / "out.json"

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", str(ROOT / "scripts/clean_captions.py"), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8", timeout=30, cwd=self.tmp)

    def fix(self, corrections, *more):
        path = self.tmp / "corrections.json"
        path.write_text(json.dumps(corrections), encoding="utf-8")
        self.out.unlink(missing_ok=True)
        return self.cli("--transcript", self.source, "--corrections", path, "--output", self.out, *more)

    def test_corrections_change_text_only(self):
        done = self.fix({"remove": {"6": "like"}, "replace": {"1": ["free", "Three"]}})
        self.assertEqual(done.returncode, 0, done.stderr)
        made = json.loads(self.out.read_text("utf-8"))
        self.assertEqual("".join(c["text"] for c in made["captions"]), " Three habits, saved my shop. It is good now.")
        self.assertEqual([c["startMs"] for c in made["captions"]], [100, 200, 400, 500, 700, 800, 900, 1000, 1100])
        self.assertEqual({**made, "captions": 0}, {"made_by": "clean_captions.py", **self.data, "captions": 0})
        said = json.loads(done.stdout)
        self.assertEqual((said["removed_as_listed"], said["removed_fillers"], said["replaced"]), (1, 2, 1))
        self.assertIn({"index": 1, "old": "free", "new": "Three"}, said["changed"])

    def test_other_languages_keep_their_um(self):
        self.source.write_text(json.dumps({**self.data, "language": "de"}), encoding="utf-8")
        self.assertEqual(json.loads(self.fix({}).stdout)["words_after"], 12)

    def test_refuses_bad_corrections_and_names_all_of_them(self):
        done = self.fix({"remove": {"99": "um", "x": "um", "4": "", "6": "shop", "1": "free habits"}, "drop": [], "replace": {
            "50": ["a", "b"], "2": ["habits", "a\nb"], "7": ["shop", "x" * 41], "3": ["uh", " "], "8": "It", "9": ["is good", "was"]}})
        self.assertEqual((done.returncode, self.out.exists()), (1, False))
        self.assertEqual(len(json.loads(done.stderr)["problems"]), 11)
        self.assertIn('"remove" must be', json.loads(self.fix({"remove": [6]}).stderr)["problems"][0])

    def test_a_number_that_was_counted_wrong_changes_nothing(self):
        """Whisper splits "$3,000" and "40%", so a count of the words as people see them drifts."""
        said = "We| grew| 40|%| to| $3|,000| a| month| with| 2|.5| million| visits| a| day.".split("|")
        said = [said[0], *(t if t.startswith((" ", "%", ",", ".")) else " " + t for t in said[1:])]
        self.source.write_text(json.dumps({"language": "en", "captions": [
            {"text": t, "startMs": i * 100, "endMs": i * 100 + 90} for i, t in enumerate(said)]}), encoding="utf-8")
        for wrong in ({"replace": {"6": ["month", "week"]}}, {"remove": {"6": "month"}}):
            done = self.fix(wrong)
            self.assertEqual((done.returncode, self.out.exists()), (1, False))
            self.assertIn('word 6 is ",000", not "month". The nearest: 8', json.loads(done.stderr)["problems"][0])
        done = self.fix({"replace": {"8": ["Month", "week"], "5": ["$3", "$4"]}, "remove": {"2": "40 %", "14": "a day"}}, "--allow-large")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual("".join(c["text"] for c in json.loads(self.out.read_text("utf-8"))["captions"]),
                         "We grew to $4,000 a week with 2.5 million visits.")

    def test_large_removals_need_a_yes(self):
        four, all_words = {"remove": {"1": "free habits, uh, saved"}}, " ".join(c["text"] for c in self.data["captions"])
        done = self.fix(four)
        self.assertEqual((done.returncode, self.out.exists()), (1, False))
        self.assertIn("--allow-large", json.loads(done.stderr)["error"])
        self.assertEqual(self.fix(four, "--allow-large").returncode, 0)
        self.assertEqual(self.fix({"remove": {"0": all_words}}, "--allow-large").returncode, 1)

    @unittest.skipIf(os.name == "nt", "run folders need Unix owners and modes")
    def test_a_run(self):
        video = self.tmp / "v.mp4"
        video.write_bytes(b"x")
        with mock.patch.dict(os.environ, {"SHORTS_TMP": str(self.tmp / "runs")}):
            run = shorts_run.new(video)
        shorts_run.write_json(run.path("transcript"), {**self.data, "source": run.data["input"]})
        done = self.cli("--run", run.dir)
        self.assertEqual(json.loads(done.stdout)["words_after"], 10, "only um and uh go without a corrections file")
        shorts_run.write_json(run.path("corrections"), {"remove": {"6": "like"}})
        self.assertEqual(self.cli("--run", run.dir).returncode, 0)
        os.utime(run.path("corrections"), (1, 1))
        self.assertIn("older", self.cli("--run", run.dir).stderr)
        run.path("corrections").unlink()
        shorts_run.write_json(run.path("transcript"), {**self.data, "source": {"path": "/b.mp4", "size": 2, "mtime": 3}})
        done = self.cli("--run", run.dir)
        self.assertEqual(done.returncode, 1)
        self.assertIn("/b.mp4", done.stderr)

    def test_other_scripts_survive_an_old_console_encoding(self):
        data = {"language": "ja", "captions": [{"text": "\u4eca\u65e5\u306f", "startMs": 0, "endMs": 500}]}
        source, corrections, out = (self.tmp / n for n in ("ja.json", "ja-corrections.json", "ja-out.json"))
        source.write_text(json.dumps(data), encoding="utf-8")
        corrections.write_text(json.dumps({"replace": {"0": ["\u4eca\u65e5\u306f", "\u660e\u65e5\u306f"]}}), encoding="utf-8")
        # Without -I, because isolated Python ignores the variable.
        done = subprocess.run([sys.executable, str(ROOT / "scripts/clean_captions.py"), "--transcript", str(source), "--corrections", str(corrections),
                               "--output", str(out)], capture_output=True, timeout=30,
                              env={**os.environ, "PYTHONIOENCODING": "cp1252"})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.decode("utf-8"))["changed"][0]["new"], "\u660e\u65e5\u306f")


if __name__ == "__main__":
    unittest.main()
