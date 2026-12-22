"""setup.sh picks a Python that works, keeps an old environment and installs from the lock files.

Python, pip, npm and the system's programs are stand-ins, nothing is downloaded.
Run: python3 -m unittest discover -s tests -v
"""
import os
import re
import tempfile
import unittest

from setup_sandbox import ROOT, WORKING, Sandbox, script


@unittest.skipIf(os.name == "nt", "the skill runs in WSL on Windows")
class Setup(unittest.TestCase):
    def sandbox(self, **options):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Sandbox(tmp.name, **options)

    def ok(self, done):
        self.assertEqual(done.returncode, 0, done.text)
        self.assertIn("Setup complete", done.stdout)

    def test_takes_the_newest_python_that_works(self):
        for pythons, python3, chosen in (
            (("3.10",), "3.15", "3.10"),
            (("3.10", "3.12", "3.14", "3.15"), "3.15", "3.14"),
            ((), "3.11", "3.11"),
        ):
            with self.subTest(pythons=pythons, python3=python3):
                box = self.sandbox(pythons=pythons, python3=python3)
                done = box.setup()
                self.ok(done)
                self.assertIn(f"Using Python {chosen} ", done.stdout)
                self.assertTrue((box.venv / "bin/python3").exists())
                # The scripts of the environment must not name the folder it was built in.
                self.assertEqual((box.venv / "bin/pip").read_text(), f"#!{box.venv}/bin/python3\n")

    def test_python_3_15_alone_is_explained(self):
        box = self.sandbox(pythons=("3.15",), python3="3.15")
        done = box.setup()
        self.assertEqual(done.returncode, 1, done.text)
        self.assertIn("onnxruntime", done.stderr)
        self.assertIn("3.10 to 3.14", done.stderr)
        self.assertEqual(box.pip_calls(), [])
        self.assertFalse(box.venv.exists())

    def test_intel_mac_stops_at_3_13(self):
        box = self.sandbox(pythons=("3.13", "3.14"), system="Darwin x86_64")
        self.assertIn("Using Python 3.13 ", box.setup().stdout)

    def test_installs_only_locked_builds(self):
        for gpu, system, files in (
            (False, "Linux x86_64", ["requirements.lock"]),
            (True, "Linux x86_64", ["requirements.lock", "requirements-gpu.lock"]),
            (True, "Linux aarch64", ["requirements.lock"]),  # the arm64 build has no CUDA
        ):
            with self.subTest(gpu=gpu, system=system):
                box = self.sandbox(gpu=gpu, system=system)
                self.ok(box.setup())
                self.assertEqual(box.requirement_files(), files)
                for call in box.pip_calls():
                    self.assertIn("--require-hashes", call)
                    self.assertIn("--only-binary", call)

    def test_nvidia_smi_without_a_card(self):
        box = self.sandbox()
        script(box.bin / "nvidia-smi", "echo 'NVIDIA-SMI has failed'; exit 9\n")
        done = box.setup()
        self.assertEqual(done.returncode, 0, done.text)
        # The error text of a broken driver is not a card, and setup must not stop on it.
        self.assertEqual(box.requirement_files(), ["requirements.lock"])

    def test_old_environment_is_replaced_and_kept(self):
        box = self.sandbox(pythons=("3.14",))
        box.old_environment()
        done = box.setup()
        self.ok(done)
        old = list(box.home.glob(".shorts-skill.old-*"))
        self.assertEqual(len(old), 1)
        self.assertTrue((old[0] / "torch.so").exists())
        self.assertFalse((box.venv / "torch.so").exists())
        self.assertIn(str(old[0]), done.stdout)
        self.assertIn("3 MB", done.stdout)
        self.assertEqual(list(box.home.glob("*.new-*")), [])
        # The second run updates in place and makes no further copies.
        self.ok(box.setup())
        self.assertEqual(len(list(box.home.glob(".shorts-skill*"))), 2)
        self.assertEqual(box.requirement_files(), ["requirements.lock"])

    def test_failure_leaves_the_old_environment_working(self):
        for broken in ("pip", "import"):
            with self.subTest(broken):
                box = self.sandbox(modules=dict(WORKING, cv2="raise ImportError('broken')") if broken == "import" else None)
                box.old_environment()
                if broken == "pip":
                    box.pip_exit(1)
                done = box.setup()
                self.assertEqual(done.returncode, 1, done.text)
                self.assertIn("Your old environment was not changed", done.stderr)
                self.assertTrue((box.venv / "torch.so").exists())
                self.assertEqual([p.name for p in box.home.iterdir()], [".shorts-skill"])

    def test_environment_is_rebuilt_when_its_python_became_too_new(self):
        box = self.sandbox(pythons=("3.12",))
        self.ok(box.setup())
        box.python(box.venv / "bin/python3", "3.15")  # what a system upgrade does
        done = box.setup()
        self.ok(done)
        self.assertIn("Using Python 3.12", done.stdout)
        self.assertEqual(len(list(box.home.glob(".shorts-skill.old-*"))), 1)

    def test_a_python_that_cannot_make_an_environment_is_skipped(self):
        box = self.sandbox(pythons=("3.13", "3.12"))
        (box.bin / "python3.13.broken").touch()
        done = box.setup()
        self.assertEqual(done.returncode, 0, done.text)
        self.assertIn("Using Python 3.12", done.stdout)

        box = self.sandbox(pythons=("3.13",))
        (box.bin / "python3.13.broken").touch()
        done = box.setup()
        self.assertEqual(done.returncode, 1)
        self.assertIn("encodings", done.stderr)
        self.assertIn("Install another one", done.stderr)
        self.assertEqual([p.name for p in box.home.iterdir()], [], "nothing half made may stay")

    def test_foreign_folder_in_shorts_venv_is_refused(self):
        box = self.sandbox()
        mine = box.home / "my env"
        mine.mkdir()
        (mine / "notes.txt").write_text("mine")
        done = box.setup(SHORTS_VENV=str(mine))
        self.assertEqual(done.returncode, 1, done.text)
        self.assertIn("Nothing was changed", done.stderr)
        self.assertEqual([p.name for p in mine.iterdir()], ["notes.txt"])
        done = box.setup(SHORTS_VENV="new env")
        self.assertEqual(done.returncode, 1, done.text)
        self.assertIn("Give the whole path", done.stderr)
        fresh = box.home / "new env"
        self.ok(box.setup(SHORTS_VENV=str(fresh)))
        self.assertTrue((fresh / "bin/python3").exists())
        self.assertFalse(box.venv.exists())

    def test_an_old_copy_with_open_rights_is_named(self):
        box = self.sandbox()
        done = box.setup()
        self.ok(done)
        self.assertNotIn("any command", done.text)
        old = box.home / ".claude/skills/claude-shorts"
        (old / "scripts").mkdir(parents=True)
        (old / "scripts/snap_boundaries.py").touch()
        (old / "SKILL.md").write_text("---\nname: claude-shorts\nallowed-tools:\n  - Bash\n---\n")
        done = box.setup()
        self.ok(done)
        self.assertIn(f"mv {old} ", done.stdout)
        self.assertIn("lets Claude run any command", done.stdout)

    def test_environment_on_another_disk_stays_there(self):
        box = self.sandbox()
        disk = box.tmp / "disk/env"
        disk.mkdir(parents=True)
        box.venv.symlink_to(disk)
        self.ok(box.setup())
        self.assertTrue(box.venv.is_symlink())
        self.assertTrue((disk / "bin/python3").exists())

    def test_the_environment_of_claude_video_is_left_alone(self):
        box = self.sandbox()
        (box.home / ".video-skill/bin").mkdir(parents=True)
        done = box.setup()
        self.ok(done)
        self.assertEqual(done.stdout.count(".video-skill"), 1)
        self.assertEqual([p.name for p in (box.home / ".video-skill").iterdir()], ["bin"])
        self.assertTrue(box.venv.exists())

    def test_packages_and_chrome_from_inside_the_remotion_folder(self):
        box = self.sandbox()
        self.ok(box.setup())
        calls = box.npm_log.read_text().splitlines()
        self.assertEqual(len(calls), 2, calls)
        self.assertIn("/my project/remotion: ci ", calls[0])
        self.assertIn("/my project/remotion: exec --no -- remotion browser ensure", calls[1])
        self.ok(box.setup())
        self.assertNotIn(" ci ", box.npm_log.read_text(), "installed the same packages twice")
        (box.project / "remotion/package-lock.json").write_text('{"new": 1}')
        self.ok(box.setup())
        self.assertIn(" ci ", box.npm_log.read_text())

    def test_missing_programs_are_named_with_the_command(self):
        for manager, line in (("apt-get", "sudo apt install ffmpeg jq"), ("dnf", "sudo dnf install ffmpeg jq")):
            with self.subTest(manager):
                box = self.sandbox()
                script(box.bin / manager, "exit 0\n")
                for tool in ("ffmpeg", "ffprobe", "jq"):
                    (box.bin / tool).unlink()
                done = box.setup()
                self.assertEqual(done.returncode, 1, done.text)
                self.assertIn(line + "\n", done.stdout)
                self.assertNotIn("Setup complete", done.stdout)
                self.assertNotRegex(done.text, r"\b(bc|rsync)\b")

    def test_missing_chrome_libraries_are_named(self):
        box = self.sandbox()
        chrome = box.project / "remotion/node_modules/.remotion/x/chrome-headless-shell"
        script(box.bin / "npm", f'if [ "$1" = ci ]; then mkdir -p "{chrome.parent}"; : > "{chrome}"; fi\n')
        script(box.bin / "apt-get", "exit 0\n")
        script(box.bin / "ldd", "echo '	libnss3.so => not found'; echo '	libnssutil3.so => not found'; echo '	libc.so.6 => /lib/libc.so.6 (0x1)'\n")
        done = box.setup()
        self.assertEqual(done.returncode, 1, done.text)
        self.assertIn("libnss3.so libnssutil3.so\n", done.stdout)
        self.assertIn("sudo apt install libnss3\n", done.stdout)
        script(box.bin / "ldd", "echo '	libc.so.6 => /lib/libc.so.6 (0x1)'\n")
        self.ok(box.setup())

    def test_old_node_is_a_warning_and_missing_node_an_error(self):
        box = self.sandbox()
        script(box.bin / "node", "echo v20.1.0\n")
        done = box.setup()
        self.ok(done)
        self.assertIn("WARNING: Node.js v20.1.0", done.stdout)
        (box.bin / "node").unlink()
        done = box.setup()
        self.assertEqual(done.returncode, 1)
        self.assertIn("node not found", done.stderr)

    def test_damaged_face_model_stops_setup(self):
        box = self.sandbox()
        model = next((box.project / "models").glob("*.onnx"))
        model.write_bytes(model.read_bytes()[:-1])
        done = box.setup()
        self.assertEqual(done.returncode, 1, done.text)
        self.assertIn("is damaged", done.stdout)

    def test_help(self):
        box = self.sandbox()
        self.assertEqual(box.setup("--help").returncode, 0)
        self.assertEqual(box.setup("--force").returncode, 2)
        self.assertEqual(list(box.home.iterdir()), [])


class LockFiles(unittest.TestCase):
    def test_every_package_is_exact_and_has_a_checksum(self):
        for name, wanted in (("requirements", ("faster-whisper", "av", "numpy", "opencv-python-headless")),
                             ("requirements-gpu", ("nvidia-cublas-cu12", "nvidia-cudnn-cu12"))):
            text = (ROOT / f"{name}.lock").read_text()
            entries = re.split(r"\n(?=\S)", re.sub(r"^#.*\n", "", text, flags=re.M).strip())
            for entry in entries:
                self.assertRegex(entry, r"^[a-z0-9-]+==\S+", name)
                self.assertIn("--hash=sha256:", entry, entry[:60])
            for package in wanted:
                self.assertTrue(any(e.startswith(package + "==") for e in entries), package)
            self.assertNotRegex(text, r"(?m)^(torch|mediapipe)\b")


if __name__ == "__main__":
    unittest.main()
