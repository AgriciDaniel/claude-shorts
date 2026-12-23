#!/usr/bin/env python3
"""Check rules of this repo that no test covers. Every failure says how to fix it.

Usage: python3 -I ci/check_repo.py [REPO]
Hidden Unicode characters, long dashes in Markdown, one version number, the
unchanged approval gate, the checksum of the face model and the facts ledger.
Reads files only. Files that git does not know yet are checked too, unless
.gitignore names them.
Exit codes: 0 all good, 1 something to fix, 2 usage or no files to check.
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_facts  # noqa: E402

# Characters nobody sees, which can hide text from a reader or change its order.
# They are written as escapes, so that this file passes its own check.
HIDDEN = re.compile("[\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\U000e0000-\U000e0fff]")
DASH = re.compile("[\u2013\u2014]")
VERSION = r"(\d+\.\d+\.\d+(?:-[\w.]+)?)"
# The gate is an exact copy that several repos share. A new version changes this line and the file together.
GATE_VERSION, GATE_SHA256 = "1.0.7", "66cbf6193292a131ebe844e9b18c8902786eaefb1ac9168f53beb5c971c58f02"


def text_files(root):
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            capture_output=True, check=True, timeout=60).stdout.decode("utf-8")
    texts = {}
    for name in sorted(set(filter(None, listed.split("\0")))):
        try:
            texts[name] = (root / name).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue  # deleted, a link to nowhere, or a picture, font or model
    return texts


def hidden_unicode(root, texts):
    allow_file = "ci/unicode_allow.txt"
    allowed = set(texts.get(allow_file, "").splitlines())
    for name, text in texts.items():
        for number, line in enumerate(text.split("\n"), 1):
            for code in sorted({f"U+{ord(char):04X}" for char in HIDDEN.findall(line)}):
                if f"{name} {code}" not in allowed:
                    yield (f"{name}:{number} has the hidden character {code}. Delete it. If a test needs it, write it "
                           f"as an escape, or add the line \"{name} {code}\" to {allow_file}")


def dashes(root, texts):
    for name, text in texts.items():
        if name.lower().endswith(".md"):
            for number, line in enumerate(text.split("\n"), 1):
                if DASH.search(line):
                    yield f"{name}:{number} has a long dash. Use a comma, a period, a colon or a plain hyphen"


def versions(root, texts):
    found = {}
    for name in (".claude-plugin/plugin.json", "remotion/package.json"):
        try:
            found[name] = str(json.loads(texts[name])["version"])
        except (KeyError, TypeError, ValueError):
            yield f"{name} has no version that can be read. Add \"version\": \"X.Y.Z\""
    # A part for changes that are not released yet may stand above the newest version.
    top = re.search(rf"^##\s+\[?v?{VERSION}", texts.get("CHANGELOG.md", ""), re.M)
    if top:
        found["CHANGELOG.md"] = top.group(1)
    else:
        yield "CHANGELOG.md has no version heading. Add one like \"## 2.0.0\""
    if len(set(found.values())) > 1:
        listed = ", ".join(f"{name} says {version}" for name, version in found.items())
        yield f"The versions differ: {listed}. Set the same number in all three"


def approval_gate(root, texts):
    path = root / "scripts/approval_gate.py"
    if not path.is_file():
        yield f"scripts/approval_gate.py is missing. Put version {GATE_VERSION} back"
    elif hashlib.sha256(path.read_bytes()).hexdigest() != GATE_SHA256:
        yield (f"scripts/approval_gate.py is not the unchanged version {GATE_VERSION}. Undo the edit. For a planned "
               "update, review the new file and change GATE_VERSION and GATE_SHA256 in ci/check_repo.py")


def models(root, texts):
    folder = root / "models"
    if "models/SHA256SUMS" not in texts:
        yield "models/SHA256SUMS is missing. Put it back, it holds the checksum of the face detection model"
        return
    listed = {}
    for line in texts["models/SHA256SUMS"].splitlines():
        checksum, _, name = line.partition(" ")
        listed[name.strip().lstrip("*")] = checksum
    for path in sorted(folder.glob("*.onnx")):
        if path.name not in listed:
            yield f"models/{path.name} is not in models/SHA256SUMS. In models/, run: sha256sum *.onnx > SHA256SUMS"
    for name, checksum in listed.items():
        path = folder / name
        if not path.is_file():
            yield f"models/{name} is missing. Get it from the source in models/README.md, or remove its line in SHA256SUMS"
        elif hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            yield (f"models/{name} does not match models/SHA256SUMS. Get the file again from the source in "
                   "models/README.md. Change the checksum only for a planned update")


def facts(root, texts):
    name = "docs/facts.json"
    if name not in texts:
        yield f"{name} is missing. Put it back, it holds the sources of the numbers this skill uses"
        return
    try:
        wrong = check_facts.problems(json.loads(texts[name]), root)
    except ValueError as e:
        wrong = [f"it is not valid JSON ({e})"]
    yield from (f"{name}: {line}. Correct the entry" for line in wrong)


CHECKS = (hidden_unicode, dashes, versions, approval_gate, models, facts)


def main():
    args = sys.argv[1:]
    if len(args) > 1 or any(arg.startswith("-") for arg in args):
        print(__doc__, file=sys.stdout if args in (["-h"], ["--help"]) else sys.stderr)
        return 0 if args in (["-h"], ["--help"]) else 2
    root = Path(args[0]) if args else Path(__file__).resolve().parent.parent
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        texts = text_files(root)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"ERROR: git cannot list the files of {root} ({e}). Give the folder of a clone", file=sys.stderr)
        return 2
    if not texts:
        print(f"ERROR: {root} has no text files to check. Give the folder of a clone", file=sys.stderr)
        return 2
    count = 0
    for check in CHECKS:
        for line in check(root, texts):
            print(f"FAIL {check.__name__}: {line}")
            count += 1
    print(f"Read {len(texts)} text files, {count} problems.")
    return 1 if count else 0


if __name__ == "__main__":
    sys.exit(main())
