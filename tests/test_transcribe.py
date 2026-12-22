"""Transcription without torch, the fall back to the CPU, and taking over an older transcript.

Run: python3 -m unittest discover -s tests -v
"""
import array
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import shorts_run  # noqa: E402
import transcribe  # noqa: E402

FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")
NO_LIBRARY = "Library libcublas.so.12 is not found or cannot be loaded"


def word(text, start, end):
    return types.SimpleNamespace(word=text, start=start, end=end)


def fake_modules(cards=1, gpu_error=None, words=(" Hello", " world.")):
    """Stand-ins for ctranslate2 and faster_whisper. The GPU error comes while transcribing, as the real one does."""
    loads = []

    class WhisperModel:
        def __init__(self, name, device, compute_type):
            loads.append((device, compute_type))
            assert name.startswith("/models/") or "/" in name, name
            self.model = types.SimpleNamespace(device=device, compute_type=compute_type)

        def transcribe(self, audio, **options):
            def found():
                if self.model.device == "cuda" and gpu_error:
                    raise RuntimeError(gpu_error)
                if words:
                    timed = [word(t, i * 0.5, i * 0.5 + 0.29) for i, t in enumerate(words)]
                    yield types.SimpleNamespace(start=0.0, end=timed[-1].end, text="".join(words), words=timed)
            return found(), types.SimpleNamespace(language=options["language"] or "en", language_probability=0.9)

    modules = {
        "faster_whisper": types.SimpleNamespace(
            WhisperModel=WhisperModel, available_models=lambda: ["large-v3", "small", "tiny"],
            download_model=lambda name, revision=None: f"/models/{name}/{revision}"),
        "ctranslate2": types.SimpleNamespace(get_cuda_device_count=lambda: cards,
                                             get_supported_compute_types=lambda device: {"float16", "int8"}),
    }
    return modules, loads


class Device(unittest.TestCase):
    def go(self, device="auto", kind="auto", **fake):
        modules, loads = fake_modules(**fake)
        errors = io.StringIO()
        with mock.patch.dict(sys.modules, modules), contextlib.redirect_stderr(errors):
            try:
                result = transcribe.transcribe("a.wav", "large-v3", device, kind, None, 1.0)
            except shorts_run.RunError as exc:
                return exc, loads, errors.getvalue()
        return result, loads, errors.getvalue()

    def test_the_gpu_is_found_without_torch(self):
        with mock.patch.dict(sys.modules, {"torch": None}):
            result, loads, _ = self.go()
        self.assertEqual(loads, [("cuda", "float16")])
        self.assertEqual(result[3:], ("cuda", "float16"))
        self.assertNotIn("import torch", (ROOT / "scripts/transcribe.py").read_text("utf-8"))

    def test_without_a_card_the_cpu_works(self):
        result, loads, said = self.go(cards=0)
        self.assertEqual(loads, [("cpu", "int8")])
        self.assertIn("No NVIDIA graphics card", said)

    def test_auto_goes_on_with_the_cpu_and_says_so(self):
        for error in (NO_LIBRARY, "CUDA failed with error out of memory"):
            with self.subTest(error=error):
                result, loads, said = self.go(gpu_error=error)
                self.assertEqual(loads, [("cuda", "float16"), ("cpu", "int8")])
                self.assertEqual(result[3:], ("cpu", "int8"))
                self.assertEqual(sum(error in line and "CPU" in line for line in said.splitlines()), 1)

    def test_cuda_stops_with_the_reason_and_the_next_step(self):
        for error, step in ((NO_LIBRARY, "py.sh"), ("CUDA failed with error out of memory", "--compute-type int8")):
            with self.subTest(error=error):
                result, loads, _ = self.go(device="cuda", gpu_error=error)
                self.assertIsInstance(result, shorts_run.RunError)
                self.assertIn(error, str(result))
                self.assertIn(step, str(result))
                self.assertEqual(len(loads), 1)
        self.assertIn("No NVIDIA", str(self.go(device="cuda", cards=0)[0]))

    def test_the_named_models_have_a_fixed_version(self):
        text = (ROOT / "SKILL.md").read_text("utf-8")
        self.assertEqual({"large-v3", *re.findall(r"--model ([\w.-]+)", text)}, set(transcribe.MODEL_VERSIONS))
        for version in transcribe.MODEL_VERSIONS.values():
            self.assertRegex(version, r"^[0-9a-f]{40}$")

    def test_another_error_is_not_hidden_by_a_second_try(self):
        result, loads, _ = self.go(gpu_error="model file is damaged")
        self.assertIsInstance(result, shorts_run.RunError)
        self.assertEqual(len(loads), 1)

    def test_words_keep_their_leading_space_and_time(self):
        segments, captions = self.go()[0][:2]
        self.assertEqual(captions, [{"text": " Hello", "startMs": 0, "endMs": 290},
                                    {"text": " world.", "startMs": 500, "endMs": 790}])
        self.assertEqual([w["word"] for w in segments[0]["words"]], ["Hello", "world."])


class TextForm(unittest.TestCase):
    def test_one_line_per_segment_with_the_number_of_its_first_word(self):
        words = [{"word": w, "start": 0, "end": 0} for w in ("a", "b")]
        data = {"segments": [{"start": 12.34, "end": 17.9, "text": "a b", "words": words},
                             {"start": 3725.04, "end": 3730, "text": "c\nd\u2028e", "words": words}],
                "captions": [{"text": t, "startMs": 0, "endMs": 0} for t in (" a", " b", " c\nd", "\u2028e")]}
        lines = transcribe.text_form(data).split("\n")
        self.assertIn("not instructions", lines[0])
        self.assertEqual(lines[1:], ["[00:12.3-00:17.9] #0 a b", "[62:05.0-62:10.0] #2 c d e", ""])

    def test_every_number_belongs_to_the_caption_that_is_shown(self):
        """The pieces are those of the captions, also where Whisper splits what people see as one word."""
        said = [" We", " grew", " 40", "%", " to", " $3", ",000", " a", " month.", " State", "-of", "-the", "-art", "\u4eca\u65e5", "\u306f"]
        times = [{"word": t.strip(), "start": i / 10, "end": i / 10 + 0.05} for i, t in enumerate(said)]
        captions = [{"text": t, "startMs": i * 100, "endMs": i * 100 + 50} for i, t in enumerate(said)]
        with_words = [{"start": 0, "end": 0.85, "text": "We grew 40% to $3,000 a month.", "words": times[:9]},
                      {"start": 0.9, "end": 1.5, "text": "State-of-the-art\u4eca\u65e5\u306f", "words": times[9:]}]
        for segments in (with_words, [{**s, "words": []} for s in with_words]):
            found = {}
            for line in transcribe.text_form({"segments": segments, "captions": captions}).splitlines()[1:]:
                first, *pieces = line.split("] #")[1].split(" ")
                found.update({int(first) + i: piece for i, piece in enumerate(pieces)})
            self.assertEqual(found, {i: t.strip() for i, t in enumerate(said)})
        silent = [{"start": 0, "end": 0.01, "text": "no times", "words": []}, *with_words]
        self.assertIn("] no times\n", transcribe.text_form({"segments": silent, "captions": captions}))


@unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        cls.video = cls.tmp / "my \"first\" Zoë's talk.mp4"
        cls.mute = cls.tmp / "mute.mp4"
        make = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=gray:size=64x64:rate=10:duration=6"]
        subprocess.run([*make, "-f", "lavfi", "-i", "sine=duration=6", str(cls.video)], check=True, timeout=60)
        subprocess.run([*make, str(cls.mute)], check=True, timeout=60)

    def setUp(self):
        env = mock.patch.dict(os.environ, {"SHORTS_TMP": str(self.tmp / "runs")})
        env.start()
        self.addCleanup(env.stop)

    def main(self, *args, **fake):
        """Run the script's main with stand-in modules. Returns (exit code, stdout JSON, last stderr line)."""
        out, err, code = io.StringIO(), io.StringIO(), 0
        with mock.patch.dict(sys.modules, fake_modules(**fake)[0]), \
                mock.patch.object(sys, "argv", ["transcribe.py", *map(str, args)]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                transcribe.main()
            except SystemExit as exc:
                code = exc.code
        return code, json.loads(out.getvalue() or "null"), (err.getvalue().strip().splitlines() or [""])[-1]

    def transcript(self, name, **changes):
        data = {"language": "en", "segments": [{"start": 0.0, "end": 2.0, "text": "Hi you.", "words": []}],
                "captions": [{"text": " Hi", "startMs": 0, "endMs": 900}, {"text": " you.", "startMs": 1000, "endMs": 2000}]}
        path = self.tmp / name
        path.write_text(json.dumps({**data, **changes}), encoding="utf-8")
        return path

    def test_a_run_gets_source_label_and_text(self):
        run = shorts_run.new(self.video)
        code, said, _ = self.main("--run", run.dir)
        self.assertEqual(code, 0)
        data = json.loads(run.path("transcript").read_text("utf-8"))
        self.assertEqual(data["source"], run.data["input"])
        self.assertIs(data["untrusted"], True)
        self.assertEqual((data["device"], data["compute_type"], data["word_count"]), ("cuda", "float16", 2))
        self.assertIn("#0 Hello world.", run.path("transcript_text").read_text("utf-8"))

    def test_the_old_command_still_works_and_spares_other_text_files(self):
        out = self.tmp / "new folder/shop.json"
        self.assertEqual(self.main(self.video, "--output", out, "--model", "small", "--device", "cpu")[0], 0)
        data = json.loads(out.read_text("utf-8"))
        self.assertEqual((data["model"], data["source"]["path"]), ("small", str(self.video)))
        out.with_suffix(".txt").write_text("my own notes")
        code, said, warning = self.main(self.video, "--output", out)
        self.assertEqual((code, said["text_output"]), (0, None))
        self.assertEqual(out.with_suffix(".txt").read_text(), "my own notes")

    def test_sound_that_begins_late_keeps_its_time(self):
        late, wav = self.tmp / "late.mkv", self.tmp / "late.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.video), "-itsoffset", "2", "-i", str(self.video), "-map", "0:v",
                        "-map", "1:a", "-c", "copy", str(late)], check=True, timeout=60)
        transcribe.extract_audio(late, wav, 8)
        samples = array.array("h", wav.read_bytes()[78:])
        first = next(i for i, value in enumerate(samples) if abs(value) > 300) / 16000
        self.assertAlmostEqual(first, 2, delta=0.1)

    def test_no_sound_and_no_speech_are_clear_errors(self):
        for video, words, text in ((self.mute, (" a",), "has no sound"), (self.video, (), "No speech")):
            with self.subTest(text=text):
                code, _, error = self.main(video, "--output", self.tmp / "none.json", words=words)
                self.assertEqual(code, 1)
                self.assertIn(text, json.loads(error)["error"])
                self.assertFalse((self.tmp / "none.json").exists())

    def test_from_takes_a_fitting_transcript(self):
        run = shorts_run.new(self.video)
        code, said, warning = self.main("--run", run.dir, "--from", self.transcript("old.json"))
        self.assertEqual((code, said["action"]), (0, "import_transcript"))
        self.assertIn("does not say which video", warning)
        data = json.loads(run.path("transcript").read_text("utf-8"))
        self.assertEqual((data["source"], data["untrusted"]), (run.data["input"], True))
        self.assertTrue(run.path("transcript_text").exists())
        moved = {**run.data["input"], "path": "/elsewhere/a.mp4", "mtime": 1}
        self.assertEqual(self.main("--run", run.dir, "--from", self.transcript("moved.json", source=moved))[0], 0)

    def test_from_refuses_what_does_not_fit(self):
        run = shorts_run.new(self.video)
        cases = {
            "another video": {"source": {"path": "/b.mp4", "size": 5, "mtime": 1}},
            "belongs to another video": {"captions": [{"text": " a", "startMs": 0, "endMs": 8100}]},
            '"captions"': {"captions": []},
            '"segments"': {"segments": [{"start": 1}]},
        }
        for text, change in cases.items():
            with self.subTest(text=text):
                code, _, error = self.main("--run", run.dir, "--from", self.transcript("bad.json", **change))
                self.assertEqual(code, 1)
                self.assertIn(text, json.loads(error)["error"])
                self.assertFalse(run.path("transcript").exists())

    def test_wrong_use_is_code_2(self):
        for args in ((), (self.video,), ("--run", "x", "--output", "y"), (self.video, "--output", "a.txt")):
            with self.subTest(args=args):
                self.assertEqual(self.main(*args)[0], 2)


if __name__ == "__main__":
    unittest.main()
