"""Run setup.sh in a throwaway home with stand-ins for Python, pip, npm and the system's programs.

Nothing is downloaded and nothing outside the temporary folder is touched.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The real programs setup.sh and uninstall.sh may call. Whatever else they call is missing in the sandbox.
TOOLS = ("bash", "env", "dirname", "seq", "sed", "mktemp", "mkdir", "rm", "cp", "ls", "find", "head", "sort", "awk", "tr", "cat", "tail")
WORKING = {name: "" for name in ("faster_whisper", "av", "numpy", "cv2", "pip")}

PYTHON = r'''
[ "$1" = -I ] && shift
if [ "$1" = -m ] && [ "$2" = venv ]; then
    [ "$3" = --clear ] && shift
    if [ -e "$0.broken" ]; then mkdir -p "$3/bin"; echo "No module named 'encodings'" >&2; exit 1; fi
    mkdir -p "$3/bin"; cp "$0" "$3/bin/python3"; echo made > "$3/pyvenv.cfg"
    echo "#!$3/bin/python3" > "$3/bin/pip"; exit 0
fi
if [ "$1" = -m ] && [ "$2" = pip ]; then
    printf '%s\t' "$@" >> "{log}"; echo >> "{log}"; exit $(cat "{tmp}/pip-exit")
fi
export PYTHONPATH="{site}"
if [ "$1" = -c ]; then exec "{real}" -S -c "import sys
sys.version_info = (3, {minor}, 0, 'final', 0)
$2"; fi
exec "{real}" -S "$@"
'''


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


class Sandbox:
    """A home, a copy of the project and a PATH that holds only what a test puts there."""

    def __init__(self, tmp, pythons=("3.12",), python3=None, gpu=False, system="Linux x86_64", modules=None):
        self.tmp = Path(tmp).resolve()
        self.home, self.project, self.bin = (self.tmp / n for n in ("home", "my project", "bin"))
        self.log, self.npm_log = self.tmp / "pip.log", self.tmp / "npm.log"
        self.venv = self.home / ".shorts-skill"
        for folder in (self.home, self.bin, self.project / "remotion"):
            folder.mkdir(parents=True)
        self.log.touch()
        self.npm_log.touch()
        self.pip_exit(0)
        for name in ("setup.sh", "requirements.lock", "requirements-gpu.lock"):
            shutil.copy(ROOT / name, self.project)
        for name in ("scripts", "models"):
            shutil.copytree(ROOT / name, self.project / name, ignore=shutil.ignore_patterns("__pycache__"))
        (self.project / "remotion/package-lock.json").write_text("{}")
        for name, source in (WORKING if modules is None else modules).items():
            (self.tmp / "site" / name).mkdir(parents=True)
            (self.tmp / "site" / name / "__init__.py").write_text(source)
        for tool in TOOLS:
            (self.bin / tool).symlink_to(shutil.which(tool))
        for tool in ("ffmpeg", "ffprobe", "jq"):
            script(self.bin / tool, "exit 0\n")
        kernel, machine = system.split()
        script(self.bin / "uname", f'[ "$1" = -s ] && echo {kernel} || echo {machine}\n')
        script(self.bin / "node", "echo v24.1.0\n")
        script(self.bin / "npm", f'echo "$PWD: $*" >> "{self.npm_log}"\nif [ "$1" = ci ]; then mkdir -p node_modules; fi\n')
        for version in pythons:
            self.python(self.bin / f"python{version}", version)
        if python3:
            self.python(self.bin / "python3", python3)
        if gpu:
            script(self.bin / "nvidia-smi", 'echo "NVIDIA GeForce RTX 5070 Ti"\n')

    def python(self, path, version):
        body = PYTHON
        for key, value in {"log": self.log, "tmp": self.tmp, "site": self.tmp / "site", "real": sys.executable,
                           "minor": version.split(".")[1]}.items():
            body = body.replace("{" + key + "}", str(value))
        script(path, body)

    def pip_exit(self, code):
        (self.tmp / "pip-exit").write_text(str(code))

    def old_environment(self, version="3.12"):
        """An environment like setup.sh of 1.x left it."""
        self.python(self.venv / "bin/python3", version)
        (self.venv / "torch.so").write_bytes(bytes(3_000_000))

    def setup(self, *args, **env):
        self.log.write_text("")
        self.npm_log.write_text("")
        done = subprocess.run([str(self.bin / "bash"), str(self.project / "setup.sh"), *args],
                              env={"HOME": str(self.home), "PATH": str(self.bin), "TMPDIR": str(self.tmp), **env},
                              cwd=self.tmp, capture_output=True, text=True, timeout=60)
        done.text = done.stdout + done.stderr
        return done

    def pip_calls(self):
        return [line.split("\t")[:-1] for line in self.log.read_text().splitlines()]

    def requirement_files(self):
        return [Path(call[call.index("-r") + 1]).name for call in self.pip_calls()]


def from_requirements_txt(name, file="requirements.txt"):
    """The line of a requirements file that asks for package `name`, without comment and marker."""
    for line in (ROOT / file).read_text().splitlines():
        line = line.split("#")[0].split(";")[0].strip(" \\")
        if line and re.split(r"[<>=!~]", line)[0].strip() == name:
            return line
    return None


def allows(req, version):
    """Whether a simple requirement such as "av>=11,<19" accepts `version`."""
    def key(v):
        return [int(n) for n in v.split(".")] + [0] * (4 - len(v.split(".")))
    checks = {">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "==": lambda a, b: a == b}
    parts = re.findall(r"(>=|==|<)([0-9.]+)", req)
    return all(checks[op](key(version), key(bound)) for op, bound in parts)
