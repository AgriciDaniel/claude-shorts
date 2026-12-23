"""PyAV must stay below 19, which removed an option that faster-whisper passes.

faster-whisper 1.2.1 calls av.open(..., metadata_errors="ignore") and sets no
upper limit on av, so pip would pick PyAV 19 and transcription stops.
Run: python3 -m unittest discover -s tests -v
"""
import importlib.util
import tempfile
import unittest
import wave
from pathlib import Path

from setup_sandbox import allows, from_requirements_txt


class PyavBound(unittest.TestCase):
    def test_requirements_txt(self):
        req = from_requirements_txt("av")
        self.assertIsNotNone(req, "av is not requested")
        self.assertTrue(allows(req, "18.1.1"), req)
        for version in ("19.0.0", "19.1.0"):
            self.assertFalse(allows(req, version), f"{req} accepts {version}")

    def test_lock_file(self):
        self.assertTrue(allows("av<19", from_requirements_txt("av", "requirements.lock").split("==")[1]))


@unittest.skipUnless(importlib.util.find_spec("faster_whisper"), "faster-whisper is not installed")
class PyavInstalled(unittest.TestCase):
    def test_faster_whisper_reads_audio(self):
        from faster_whisper.audio import decode_audio
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "silence.wav")
            with wave.open(path, "wb") as f:
                f.setparams((1, 2, 16000, 0, "NONE", ""))
                f.writeframes(bytes(32000))
            self.assertEqual(len(decode_audio(path)), 16000)


if __name__ == "__main__":
    unittest.main()
