"""Run setup.sh in a throwaway home with stand-ins for pip, npm and packages.

Nothing is downloaded and nothing outside the temporary folder is touched.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


def run_setup(tmp, venv, modules=None, python_minor=12):
    """Run setup.sh with an existing environment named `venv` in the home folder.

    `modules` maps a package name to the source of its __init__.py.
    Returns the finished process and the pip install commands as argument lists.
    """
    tmp = Path(tmp)
    home, project, tools, site = (tmp / n for n in ("home", "project", "tools", "site"))
    log = tmp / "pip.log"
    tmp.mkdir(exist_ok=True)
    log.touch()
    (project / "remotion").mkdir(parents=True)
    (project / "remotion/package.json").write_text("{}")
    shutil.copy(ROOT / "setup.sh", project)
    for name, source in (modules or {}).items():
        (site / name).mkdir(parents=True)
        (site / name / "__init__.py").write_text(source)
    script(tools / "npm", "exit 0\n")
    # A Python that reports the wanted version and sees only the fake packages.
    script(home / venv / "bin/python3",
           '[ "$1" = "-c" ] || exit 1\n'
           f'PYTHONPATH="{site}" exec "{sys.executable}" -S -c "import sys\n'
           f"sys.version_info = (3, {python_minor}, 0, 'final', 0)\n"
           '$2"\n')
    script(home / venv / "bin/pip", f'printf "%s\\t" "$@" >> "{log}"\necho >> "{log}"\n')
    env = dict(os.environ, HOME=str(home), PATH=f"{tools}{os.pathsep}{os.environ['PATH']}")
    done = subprocess.run(["bash", str(project / "setup.sh")], env=env,
                          capture_output=True, text=True, timeout=30)
    commands = [line.split("\t")[:-1] for line in log.read_text().splitlines()]
    return done, commands


def requirement(name, args):
    """The argument in `args` that asks for package `name`, or None."""
    return next((a for a in args if re.split(r"[<>=!~]", a)[0] == name), None)


def from_requirements_txt(name):
    return requirement(name, (ROOT / "requirements.txt").read_text().split())


def allows(req, version):
    """Whether a simple requirement such as "av>=11,<19" accepts `version`."""
    def key(v):
        return [int(n) for n in v.split(".")] + [0] * (4 - len(v.split(".")))
    checks = {">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "==": lambda a, b: a == b}
    parts = re.findall(r"(>=|==|<)([0-9.]+)", req)
    return all(checks[op](key(version), key(bound)) for op, bound in parts)
