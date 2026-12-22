"""mediapipe must stay on a version that still has mp.solutions.

0.10.21 is the last release with it, 0.10.30 is the first without it.
Run: python3 -m unittest discover -s tests -v
"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

from setup_sandbox import ROOT, allows, from_requirements_txt, requirement, run_setup

HEALTHY = {"faster_whisper": "", "av": "__version__ = '18.1.1'", "cv2": "",
           "mediapipe": "solutions = None"}
BROKEN = dict(HEALTHY, mediapipe="")  # like 1.5.0: imports, but has no solutions


class MediapipeBound(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def check(self, req):
        self.assertIsNotNone(req, "mediapipe is not requested")
        self.assertTrue(allows(req, "0.10.21"), req)
        for version in ("0.10.30", "0.10.35", "1.5.0"):
            self.assertFalse(allows(req, version), f"{req} accepts {version}")

    def test_requirements_txt(self):
        self.check(from_requirements_txt("mediapipe"))

    def test_setup_own_environment(self):
        done, commands = run_setup(self.tmp, ".shorts-skill")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.check(requirement("mediapipe", sum(commands, [])))

    def test_setup_repairs_shared_environment(self):
        done, commands = run_setup(self.tmp, ".video-skill", BROKEN)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        command = next((c for c in commands if requirement("mediapipe", c)), [])
        self.check(requirement("mediapipe", command))
        # In one command, or pip leaves an OpenCV that needs a newer numpy.
        self.assertIsNotNone(requirement("opencv-python", command), command)

    def test_setup_leaves_healthy_shared_environment_alone(self):
        done, commands = run_setup(self.tmp, ".video-skill", HEALTHY)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(commands, [])

    def test_setup_stops_early_on_python_without_a_build(self):
        for venv in (".shorts-skill", ".video-skill"):
            with self.subTest(venv=venv):
                done, commands = run_setup(self.tmp / venv, venv, {"faster_whisper": "", "av": HEALTHY["av"]},
                                           python_minor=13)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(commands, [], "installed packages before stopping")
                self.assertIn("Python 3.13", done.stdout)
                self.assertIn("3.10, 3.11 or 3.12", done.stdout)
                # The shared environment belongs to another skill too.
                self.assertEqual("--clear" in done.stdout, venv == ".shorts-skill")


@unittest.skipUnless(importlib.util.find_spec("mediapipe"), "mediapipe is not installed")
class MediapipeInstalled(unittest.TestCase):
    def test_detect_faces_runs(self):
        import cv2
        import numpy as np
        sys.path.insert(0, str(ROOT / "scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "scripts"))
        import detect_content
        with tempfile.TemporaryDirectory() as tmp:
            frame = str(Path(tmp) / "blank.png")
            cv2.imwrite(frame, np.zeros((360, 640, 3), np.uint8))
            detect_content.detect_faces([frame])


if __name__ == "__main__":
    unittest.main()
