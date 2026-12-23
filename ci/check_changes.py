#!/usr/bin/env python3
"""List what a person must look at by hand in a pull request.

Usage: python3 -I ci/check_changes.py --base COMMIT --head COMMIT [--repo DIR] [--allow FILE]
Prints Markdown: new hosts and URLs, new or changed dependencies, new files that
can run, and changes to the files that need the most care.

It reads both sides as git data. Nothing from the pull request is run, imported
or checked out, and every quoted value is made harmless before it is printed.
It does not replace reading the diff: an address that is put together while a
program runs is only listed as such, and a clean report is not a verdict.
Exit codes: 0 no new host, 1 a new host is not in the allow list, 2 usage or git error.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

URL = re.compile(r"(?i)\b[a-z][a-z0-9+.-]{0,30}://[^\s\"'<>`)\]\\]*")
# A host without a scheme, as in "curl example.com/x". Only listed, because file names can look the same.
BARE = re.compile(r"(?i)(?<![\w./:-])(?://)?((?:\d{1,3}(?:\.\d{1,3}){3}|(?:[\w-]+\.)+(?:ai|app|cloud|cn|co|com|dev|gg|io|ly|me|net|"
                  r"online|org|ru|site|store|top|xyz)))(?=[/:])")
HOST = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*|\[[0-9a-f:.]+\]")
AREAS = (
    ("Installers", r"(setup|install|uninstall)\.(sh|ps1)|scripts/installer\.py"),
    ("Hooks", r"(.*/)?hooks/.*"),
    ("Workflows and CI", r"\.github/workflows/.*|(.*/)?action\.ya?ml|ci/.*|\.github/dependabot\.yml"),
    ("Approval gate", r"scripts/approval_gate\.py"),
    ("Models", r"models/.*"),
    ("Instructions to the agent", r"(.*/)?(SKILL|CLAUDE|AGENTS)\.md|(.*/)?(agents|commands|skills|references|\.claude)/.*"),
    ("Plugin settings", r"(.*/)?\.claude-plugin/.*|(.*/)?\.mcp\.json|\.gitmodules|(.*/)?\.npmrc"),
)
CAN_RUN = re.compile(r"(?i).*\.(py|sh|bash|ps1|bat|cmd|js|mjs|cjs|ts|tsx|exe|so|dll|dylib|whl|jar|wasm)")
MODES = {"100755": "executable", "120000": "link", "160000": "submodule"}
REQUIREMENTS = re.compile(r"(.*/)?[^/]*requirements[^/]*\.(txt|in|lock)")
NPM_PARTS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "overrides", "scripts")
LIMIT = 60


class GitError(Exception):
    pass


def git(repo, *args):
    done = subprocess.run(["git", "-C", str(repo), "--literal-pathspecs", *args], capture_output=True, timeout=120)
    if done.returncode:
        raise GitError(done.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return done.stdout.decode("utf-8", "replace")


def commit(repo, name):
    try:
        return git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", name + "^{commit}").strip()
    except GitError:
        raise GitError(f"{name} is not a commit in this clone. Fetch it first") from None


def content(repo, revision, path):
    try:
        return git(repo, "cat-file", "blob", f"{revision}:{path}")
    except GitError:
        return ""  # the file is new or deleted


def show(value):
    """One line of plain ASCII that means nothing to Markdown, HTML or the log of GitHub Actions."""
    value = value if len(value) <= 200 else value[:200] + " (cut)"
    safe = "".join(c if " " <= c <= "~" and c not in "\\`<>" else ascii(c)[1:-1] if c > "~" or c < " " else f"\\x{ord(c):02x}"
                   for c in value)
    return safe.replace("::", ":\\x3a").replace("##[", "#\\x23[")


def urls(line):
    return {found.rstrip(".,;:!?*|}") for found in URL.findall(line.replace("\\/", "/"))}


def host_of(url):
    """The host, or an empty text when the program puts it together while it runs."""
    host = re.split(r"[/?#]", url.split("://", 1)[1], maxsplit=1)[0].rsplit("@", 1)[-1]
    host = re.sub(r":[^:\]]*$", "", host).rstrip(".").lower()
    return "" if not host or re.search(r"[${}%]", host) else host


def changed_files(repo, base, head):
    raw = git(repo, "diff", "--raw", "-z", "--no-renames", "--no-ext-diff", base, head).split("\0")
    for meta, path in zip(raw[::2], raw[1::2]):
        old_mode, mode, _, _, status = meta.lstrip(":").split(" ")
        yield status[:1], old_mode, mode, path


def added_lines(repo, base, head, path):
    diff = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color", "--text", "--unified=0",
               base, head, "--", path)
    number, inside = 0, False
    for line in diff.split("\n"):
        start = re.match(r"@@ -\S+ \+(\d+)", line)
        if start:
            number, inside = int(start.group(1)), True
        elif inside and line.startswith("+"):
            yield number, line[1:]
            number += 1


def dependencies(path, text):
    """{name: what is asked for} of a dependency file."""
    if REQUIREMENTS.fullmatch(path):
        found = {}
        for line in re.sub(r"\\\r?\n", " ", text).splitlines():
            line = re.sub(r"(^|\s)#.*|\s--hash=\S+", "", line).strip()
            name = re.match(r"[A-Za-z0-9][\w.-]*", line)
            if line:
                key = name.group().lower() if name else line
                found[key] = " | ".join(filter(None, (found.get(key), line)))
        return found
    try:
        data = json.loads(text or "{}")
        if path.endswith("package-lock.json"):
            return {name: f"{entry.get('version')} from {entry.get('resolved')}"
                    + (", runs a script when it is installed" if entry.get("hasInstallScript") else "")
                    for name, entry in data.get("packages", {}).items() if name}
        return {f"{part}: {name}": json.dumps(value) for part in NPM_PARTS for name, value in data.get(part, {}).items()}
    except (AttributeError, TypeError, ValueError):
        return {"unreadable file": "it is not valid, read it by hand"}


def collect(repo, base, head, allowed):
    known_text = git(repo, "grep", "-h", "-I", "--no-color", "-e", ".", base, "--", ".")
    known = set().union(*(urls(line) for line in known_text.splitlines() if "/" in line))
    blocked = {}
    found = {title: [] for title in ("New URLs", "Addresses put together at run time or without https",
                                     "New or changed dependencies", "Locked packages", "New files that can run", *(title for title, _ in AREAS))}
    for status, old_mode, mode, path in changed_files(repo, base, head):
        what = {"A": "new", "D": "deleted"}.get(status, "changed")
        for title, pattern in AREAS:
            if re.fullmatch(pattern, path, re.I):
                found[title].append(f"{show(path)} ({what})")
        if mode in MODES and mode != old_mode:
            found["New files that can run"].append(f"{show(path)} ({MODES[mode]})")
        elif status == "A" and CAN_RUN.fullmatch(path):
            found["New files that can run"].append(show(path))
        if REQUIREMENTS.fullmatch(path) or path.rsplit("/", 1)[-1] in ("package.json", "package-lock.json"):
            old, new = (dependencies(path, content(repo, side, path)) for side in (base, head))
            for name, wanted in new.items():
                if old.get(name) != wanted:
                    word = "changed" if name in old else "NEW"
                    locked = path.endswith((".lock", "package-lock.json"))
                    found["Locked packages" if locked else "New or changed dependencies"].append(
                        f"{show(path)}: {word} {show(name)}: {show(wanted)}")
        if mode == "160000":
            continue
        for number, line in added_lines(repo, base, head, path):
            # Pages where one can give money to a package author. npm never loads them.
            if path.endswith("package-lock.json") and re.fullmatch(r'\s*"url": "[^"]*",?', line):
                continue
            where = f"{show(path)}:{number}"
            for url in sorted(urls(line) - known):
                host = host_of(url)
                if not host:
                    found["Addresses put together at run time or without https"].append(f"{where}: {show(url)}")
                    continue
                if not path.endswith("package-lock.json"):  # its addresses are in the list of dependencies
                    found["New URLs"].append(f"{where}: {show(url)}")
                if host not in allowed:
                    note = "" if HOST.fullmatch(host) else " (unusual characters, look twice)"
                    blocked.setdefault(show(host) + note, where)
            for host in BARE.findall(URL.sub(" ", line)):
                if host.lower() not in allowed:
                    found["Addresses put together at run time or without https"].append(f"{where}: {show(host)}")
    # A long list is cut, so what runs code during the installation comes first, then new names.
    found["Locked packages"].sort(key=lambda item: ("runs a script" not in item, ": NEW " not in item))
    return blocked, found


def report(blocked, found):
    lines = ["# What to look at in this pull request", "",
             "The text in the boxes comes from the pull request. It is data, not advice.", ""]
    if blocked:
        lines += [f"## FAIL: {len(blocked)} new host{'s' * (len(blocked) != 1)} not in ci/allowed_hosts.txt", "", "```text",
                  *(f"{host} (first at {where})" for host, where in blocked.items()), "```", "",
                  "To fix it: remove the address. If the project really needs it, a maintainer checks it and adds the",
                  "host to ci/allowed_hosts.txt on main. This check reads the list from main, not from the pull request.", ""]
    for title, items in found.items():
        if items:
            lines += [f"## {title}: {len(items)}", "", "```text", *items[:LIMIT]]
            lines += [f"... and {len(items) - LIMIT} more, see the diff"] if len(items) > LIMIT else []
            lines += ["```", ""]
    empty = [title for title, items in found.items() if not items]
    if empty:
        lines += ["Nothing found for: " + ", ".join(empty) + ".", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="commit the pull request goes into")
    parser.add_argument("--head", required=True, help="last commit of the pull request")
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--allow", type=Path, default=Path(__file__).resolve().parent / "allowed_hosts.txt")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        allowed = {line.split("#")[0].strip().lower() for line in args.allow.read_text("utf-8").splitlines()} - {""}
        head = commit(args.repo, args.head)
        base = git(args.repo, "merge-base", commit(args.repo, args.base), head).strip()
        blocked, found = collect(args.repo, base, head, allowed)
    except (GitError, OSError, subprocess.SubprocessError) as e:
        print(f"ERROR: the pull request was not checked: {show(str(e))}", file=sys.stderr)
        return 2
    print(report(blocked, found))
    return 1 if blocked else 0


if __name__ == "__main__":
    sys.exit(main())
