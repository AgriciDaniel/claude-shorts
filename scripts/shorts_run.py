#!/usr/bin/env python3
"""One private folder per run, and the only place that decides where a run may write.

Every video gets its own folder with a run.json, so files of an earlier video can
never end up in a new export. Python scripts import this module; shell and Node
scripts call `show`, which does the same checks.

Usage:
    shorts_run.py new --input VIDEO [--output-dir DIR]   make a run folder, print its paths as JSON
    shorts_run.py show RUN_DIR                           check a run folder, print its paths as JSON

The folder is made in SHORTS_TMP if that is set, else in the system's temp folder.
Exit codes: 0 done, 1 refused or failed (JSON with "error" on stderr), 2 usage.
"""
import argparse
import json
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path

FORMAT = 1
RUN_NAME = re.compile(r"run-\d{8}-\d{6}-[a-z0-9_]{8}")
MARK = "run.json"
FILES = {
    "transcript": "transcript.json",
    "transcript_text": "transcript.txt",
    "corrections": "corrections.json",
    "transcript_cleaned": "transcript_cleaned.json",
    "content_type": "content_type.json",
    "approved": "approved_segments.json",
    "snapped": "snapped_segments.json",
    "reframe": "reframe.json",
}
FOLDERS = {"clips": "clips", "render": "render"}
# The only names a run holds. cleanup.py deletes these and nothing else.
KNOWN = re.compile(
    r"(run\.json|" + "|".join(map(re.escape, FILES.values())) + r")(\.part)?"
    r"|clips/clip_\d{2,}\.mp4(\.part\.mp4)?|render/short_\d{2,}\.mp4(\.part\.mp4)?"
)


class RunError(Exception):
    """A refusal, with a message that says what to do next."""


def _private(path):
    """Refuse a folder that is a link, or that another user owns or can write to."""
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        raise RunError(f"{path} is not a plain folder. Start again with: shorts_run.py new")
    if os.name == "posix":
        if info.st_uid != os.getuid():
            raise RunError(f"{path} belongs to another user. Set SHORTS_TMP to a folder of your own")
        if stat.S_IMODE(info.st_mode) & 0o077:
            raise RunError(f"{path} is open to other users. Start again with: shorts_run.py new")


def same_file(one, other):
    """Do both names lead to one file? Also through a link or in another spelling."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False  # one of them is not there


def _stamp(path):
    info = os.stat(path)
    return {"path": str(Path(path).resolve()), "size": info.st_size, "mtime": int(info.st_mtime)}


def new(input_path, output_dir="shorts"):
    source = Path(input_path).expanduser()
    if not source.is_file():
        raise RunError(f"Input file not found: {input_path}")
    base = os.environ.get("SHORTS_TMP") or tempfile.gettempdir()
    try:
        os.makedirs(base, exist_ok=True)
        # mkdtemp picks a free name and makes the folder readable by its owner only.
        folder = Path(tempfile.mkdtemp(prefix=time.strftime("run-%Y%m%d-%H%M%S-"), dir=base)).resolve()
        for name in FOLDERS.values():
            (folder / name).mkdir(mode=0o700)
    except OSError as exc:
        raise RunError(f"Cannot make a run folder in {base} ({exc.strerror}). Set SHORTS_TMP to a folder with free space") from exc
    try:
        _private(folder)
    except RunError as exc:
        for made in (*(folder / name for name in FOLDERS.values()), folder):
            made.rmdir()
        raise RunError(f"{base} is on a disk that cannot make a folder private, such as exFAT or a Windows disk in WSL. "
                       "Set SHORTS_TMP to a folder in your home, or leave it out") from exc
    write_json(folder / MARK, {
        "format": FORMAT,
        "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "input": _stamp(source),
        "output_dir": str(Path(output_dir).expanduser().resolve()),
    })
    return Run(folder)


class Run:
    def __init__(self, folder):
        given = Path(folder)
        if not RUN_NAME.fullmatch(given.name) or not (given / MARK).is_file():
            raise RunError(f"{folder} is not a run folder of this skill. Make one with: shorts_run.py new --input VIDEO")
        _private(given)
        self.dir = given.resolve()
        try:
            self.data = json.loads((self.dir / MARK).read_text("utf-8"))
            self.input = Path(self.data["input"]["path"])
            self.output_dir = Path(self.data["output_dir"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise RunError(f"{self.dir / MARK} cannot be read. Start again with: shorts_run.py new") from exc

    def path(self, name):
        """Path of a known file or folder of this run, by its key in FILES or FOLDERS."""
        return self.inside({**FILES, **FOLDERS}[name])

    def inside(self, relative):
        """The one check for every write: a known name, and no link that leads out of the run folder."""
        relative = str(relative).replace(os.sep, "/")
        target = self.dir / relative
        if relative not in FOLDERS.values() and not KNOWN.fullmatch(relative):
            raise RunError(f"{relative} is not a file of a run")
        if target.is_symlink() or target.parent.resolve() != self.dir.joinpath(relative).parent:
            raise RunError(f"{target} leads out of the run folder")
        if same_file(target, self.input):
            raise RunError(f"{target} is the source video itself. Start again with: shorts_run.py new")
        return target

    def clip(self, number):
        return self.inside(f"clips/clip_{int(number):02d}.mp4")

    def rendered(self, number):
        return self.inside(f"render/short_{int(number):02d}.mp4")

    def check_input(self):
        """Refuse when the video was moved or replaced since the run began."""
        saved = self.data["input"]
        if not self.input.is_file():
            raise RunError(f"The video is gone: {self.input}. Start again with: shorts_run.py new")
        if (now := _stamp(self.input)) != saved:
            raise RunError(f"{now['path']} changed since this run began. Start again with: shorts_run.py new")
        return self.input

    def paths(self):
        found = {"run_dir": str(self.dir), "input": str(self.input), "output_dir": str(self.output_dir)}
        found.update({key: str(self.path(key)) for key in (*FILES, *FOLDERS)})
        return found


def write_json(path, data):
    """Write whole or not at all: a stopped script leaves the old file, not half of a new one."""
    path = Path(path)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(part, path)


def save_result(path, script, data):
    """Write a result with the name of its script first, so that claim_output knows it again."""
    write_json(path, {"made_by": script, **{key: value for key, value in data.items() if key != "made_by"}})


def claim_output(path, script, inputs=()):
    """The file that --output names, or a refusal when it is an input or a file that this script did not write.

    Call it before anything is written. Files of a run folder do not need it.
    """
    path = Path(path).expanduser()
    for used in inputs:
        if same_file(path, used):
            raise RunError(f"--output is {used}, which this script reads. Name another file")
    first_line = b'{\n  "made_by": ' + json.dumps(script).encode()
    for taken in (path, path.with_name(path.name + ".part")):
        if not os.path.lexists(taken):
            continue
        ours = False
        if taken.is_file():
            with taken.open("rb") as handle:
                ours = handle.read(len(first_line)) == first_line
        if not ours:
            raise RunError(f"{taken} is there already and was not written by this script, so it was left alone. "
                           "Name another file with --output, or move that one away")
    return path


def utf8_output():
    """Print any language, also on a system whose terminal is not UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


def fail(message, code=1, **more):
    """Stop with an error as JSON on stderr. The message says what to do next."""
    print(json.dumps({"error": str(message), **more}, ensure_ascii=False), file=sys.stderr)
    raise SystemExit(code)


def main():
    utf8_output()
    parser = argparse.ArgumentParser(description="Make or check the private folder of one run.")
    sub = parser.add_subparsers(dest="verb", required=True)
    make = sub.add_parser("new", help="make a run folder for a video")
    make.add_argument("--input", required=True, help="the source video")
    make.add_argument("--output-dir", default="shorts", help="where the finished shorts go (default: ./shorts)")
    sub.add_parser("show", help="check a run folder and print its paths").add_argument("run_dir")
    args = parser.parse_args()
    try:
        run = new(args.input, args.output_dir) if args.verb == "new" else Run(args.run_dir)
        print(json.dumps(run.paths(), indent=2, ensure_ascii=False))
    except RunError as exc:
        fail(exc)


if __name__ == "__main__":
    main()
