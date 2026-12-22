"""PyAV must stay below 19, which removed an option faster-whisper passes.

faster-whisper 1.2.1 calls av.open(..., metadata_errors="ignore") and sets no
upper limit on av, so Python 3.12 gets PyAV 19 and transcription stops.
Run: python3 -m unittest discover -s tests -v
"""
import importlib.util
import tempfile
import unittest
import wave
from pathlib import Path

from setup_sandbox import allows, from_requirements_txt, requirement, run_setup


def packages(av):
    return {"faster_whisper": "", "cv2": "", "mediapipe": "solutions = None",
            "av": f"__version__ = '{av}'"}


class PyavBound(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def check(self, req):
        self.assertIsNotNone(req, "av is not requested")
        self.assertTrue(allows(req, "18.1.1"), req)
        for version in ("19.0.0", "19.1.0"):
            self.assertFalse(allows(req, version), f"{req} accepts {version}")

    def test_requirements_txt(self):
        self.check(from_requirements_txt("av"))

    def test_setup_own_environment(self):
        done, commands = run_setup(self.tmp, ".shorts-skill")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # Same command as faster-whisper, or pip installs PyAV 19 first.
        command = next(c for c in commands if requirement("faster-whisper", c))
        self.check(requirement("av", command))

    def test_setup_repairs_shared_environment(self):
        done, commands = run_setup(self.tmp, ".video-skill", packages("19.1.0"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.check(requirement("av", sum(commands, [])))

    def test_setup_leaves_healthy_shared_environment_alone(self):
        done, commands = run_setup(self.tmp, ".video-skill", packages("18.1.1"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(commands, [])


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
