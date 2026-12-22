#!/usr/bin/env python3
"""Copy the skill into Claude's folder, take it out again, and the checks that setup.sh shares.

People run install.sh, uninstall.sh and setup.sh; those call this file.

Usage:
    installer.py install [--config-dir DIR]           copy the skill, install its npm packages and Chrome
    installer.py uninstall [--config-dir DIR]         remove the installed files, after a person approved
    installer.py packages REMOTION_DIR [--if-needed]  npm ci and Chrome for one remotion folder
    installer.py check                                can this Python run the scripts, is the face model whole
    installer.py swap-env NEW_ENV ENV                 put a finished environment in place, keep the old one

DIR is Claude's configuration folder: CLAUDE_CONFIG_DIR, else ~/.claude.
Prints plain text, except the approval plan, which is JSON. Python 3.9 or newer, no packages.
Exit codes: 0 done, 1 failed or refused, 2 usage, 3 needs a person's approval.
"""
import sys

sys.dont_write_bytecode = True  # no __pycache__ in a folder whose files we count
import argparse  # noqa: E402
import hashlib  # noqa: E402
import importlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
from pathlib import Path, PurePosixPath  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves this out
ROOT = Path(__file__).resolve().parent.parent
MANIFEST = "install-manifest.json"
AGENT = "shorts-moment-picker.md"
MODEL_SUMS = "models/SHA256SUMS"
# Made by npm and Remotion inside the installed copy, never by a person.
GENERATED = ("remotion/node_modules", "remotion/.remotion")
# Versions before 2.0 left no manifest. For each file they installed: the start of
# the git blob id of every version it had, up to commit 3bdbbcb. Nothing to add
# here for a new release, the manifest does that job now.
KNOWN = {
    "SKILL.md": "0bd7db7cf3b9 39e6391cb285 4ecca50f8146 52d052646f2a c473e1114d5b f42c3fa88c34",
    "references/caption-styles.md": "0dcb7613a3a9 5b4ac4c736fa",
    "references/platform-specs.md": "2689da9c58fe 8c677daee264 9d3f77efca5a",
    "references/remotion-patterns.md": "b2f6740e6a4a cf17c02cd602 e20f07c21070",
    "references/scoring-rubric.md": "b2ce819b588b",
    "remotion/package-lock.json": "0fd6429ade8f 1f1cfe3b0fcd",
    "remotion/package.json": "9b0727e29d0a ad8de71dd7f3",
    "remotion/public/fonts/Bangers-Regular.ttf": "df7d5dc4aa9f",
    "remotion/public/fonts/Inter-Bold.ttf": "9c2f47d4aba1",
    "remotion/public/fonts/Montserrat-Bold.ttf": "313eb4f3b89f",
    "remotion/public/fonts/OFL.txt": "9244d4c14aec",
    "remotion/remotion.config.ts": "e8d4dba9121f",
    "remotion/render.mjs": "307d0cb23678 62aeb8aaf479 c42b917b2176 cf38129aff30 f4ee30f8f944",
    "remotion/src/Root.tsx": "b00169278c22 f92774525dc1",
    "remotion/src/ShortVideo.tsx": "da965a8ba9b4",
    "remotion/src/components/BoldCaptions.tsx": "c8e36909e5de",
    "remotion/src/components/BounceCaptions.tsx": "05a1563554a8",
    "remotion/src/components/Captions.tsx": "10608ddc6f09 5b14fcb0b732",
    "remotion/src/components/CleanCaptions.tsx": "a354b6d6773a",
    "remotion/src/components/HookOverlay.tsx": "4880fda6c7d6",
    "remotion/src/components/HormoziCaptions.tsx": "16de87394944",
    "remotion/src/components/MrBeastCaptions.tsx": "6f97d8933289",
    "remotion/src/components/ProgressBar.tsx": "e7b20ee1fcda",
    "remotion/src/components/VideoFrame.tsx": "769eaca6db4b",
    "remotion/src/hooks/useCaptionPages.ts": "7fb3cd6b3d1f",
    "remotion/src/index.ts": "e78af8ba34df",
    "remotion/src/styles/fonts.ts": "00036b98234a b934cb3667eb",
    "remotion/src/styles/theme.ts": "3e2b403dd32f 9bd87b5bceb7",
    "remotion/src/types.ts": "447f32ce425c a2f594aaaef8",
    "remotion/tsconfig.json": "cecaa8007b2b",
    "scripts/compute_reframe.py": "1c938de87c5d 43d3221ed943",
    "scripts/detect_content.py": "85a750bc4876 b6c75085f979",
    "scripts/detect_gpu.sh": "e0751a0e629a",
    "scripts/export.sh": "0eb7e80a9545 244fc0ef98b6 f5ffc3ac6e1a",
    "scripts/preflight.sh": "981a688bf9df",
    "scripts/snap_boundaries.py": "595294b4ff34 e8c1c85994c9",
    "scripts/transcribe.py": "26aa706db672",
    "scripts/validate.sh": "3c9187327e69 d11cfa8e3e07",
}


class InstallError(Exception):
    """A refusal or failure, with a message that says what to do next."""


def human(size):
    for unit in ("bytes", "KB", "MB"):
        if size < 1000:
            return f"{size:.0f} {unit}"
        size /= 1000
    return f"{size:.1f} GB"


def disk_size(path):
    """Bytes below a path. Links are counted as links, not followed."""
    path = Path(path)
    if path.is_symlink() or not path.is_dir():
        return path.lstat().st_size
    total = 0
    for folder, _, names in os.walk(path):
        for name in names:
            try:
                total += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                pass
    return total


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def is_ours(path, rel, manifest):
    """True when the file is exactly as some version of this skill installed it."""
    if path.is_symlink() or not path.is_file():
        return False
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() in (manifest.get("files", {}).get(rel), manifest.get("previous", {}).get(rel)):
        return True
    blob = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
    return blob[:12] in KNOWN.get(rel, "").split()


# ---------------------------------------------------------------- the installed folder


def config_dir(given):
    return Path(os.path.abspath(os.path.expanduser(given or os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude")))


def read_manifest(skill):
    """The manifest, or None for a version before 2.0. Its names decide what gets deleted, so they are checked."""
    path = skill / MANIFEST
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text("utf-8"))
        if manifest["skill"] != "claude-shorts" or manifest["format"] != 1:
            raise ValueError("not a manifest of this skill")
        for rel in (*manifest["files"], *manifest.get("previous", {})):
            pure = PurePosixPath(rel)
            if pure.is_absolute() or ".." in pure.parts or not pure.parts:
                raise ValueError(f"unexpected name {rel}")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise InstallError(f"{path} cannot be used ({exc}). Nothing was changed. Move the folder {skill} away, then install again.") from exc
    return manifest


def write_manifest(skill, manifest):
    replace_file(json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8") + b"\n", skill / MANIFEST, 0o644)


def looks_like_us(skill):
    """How versions before 2.0 are recognized."""
    try:
        head = (skill / "SKILL.md").read_text("utf-8", errors="replace")[:4000]
    except OSError:
        return False
    return bool(re.search(r"^name:\s*[\"']?shorts[\"']?\s*$", head, re.M)) and all(
        (skill / name).is_file() for name in ("scripts/snap_boundaries.py", "remotion/render.mjs"))


def open_skill(skill):
    """The manifest of an installed copy ({} before 2.0), or None when nothing is there. Refuses what is not ours."""
    if skill.is_symlink():
        raise InstallError(f"{skill} is a link to {os.path.realpath(skill)}. Nothing was changed.\n"
                           "Work in the folder it points to, or remove the link, then run this again.")
    if not skill.exists() or (skill.is_dir() and not any(p.is_symlink() or not p.is_dir() for p in skill.rglob("*"))):
        return None  # empty folders count as nothing
    if (skill / ".git").exists():
        raise InstallError(f"{skill} is a git checkout. Nothing was changed.\n"
                           "To update it: git pull in that folder, then bash setup.sh there. To remove it: delete the folder yourself.")
    manifest = read_manifest(skill) if skill.is_dir() else None
    if manifest is None and not looks_like_us(skill):
        raise InstallError(f"{skill} exists and is not this skill. Nothing was changed.\nMove or rename it, then run this again.")
    return manifest or {}


def check_folders(skill, names):
    """Refuse when a folder inside the skill is a link, because writes there would land somewhere else."""
    for parent in sorted({p for rel in names for p in PurePosixPath(rel).parents if p.parts}):
        path = skill / parent
        if path.is_symlink() or (path.exists() and not path.is_dir()):
            raise InstallError(f"{path} is not a plain folder. Nothing was changed. Move it away, then run this again.")
    for rel in names:
        if (skill / rel).is_dir() and not (skill / rel).is_symlink():
            raise InstallError(f"{skill / rel} is a folder, but a file belongs there. Nothing was changed. Move it away, then run this again.")


def remove_empty(skill, names):
    """Remove the folders that held these files, if nothing is left in them."""
    for parent in sorted({p for rel in names for p in PurePosixPath(rel).parents if p.parts}, reverse=True):
        try:
            (skill / parent).rmdir()
        except OSError:
            pass


# ---------------------------------------------------------------- install


def shipped(source):
    """The files that belong into an installed copy: name to path."""
    found = [source / name for name in ("SKILL.md", "LICENSE", "setup.sh", "uninstall.sh")]
    found += source.glob("requirements*")
    for pattern in ("scripts/*.sh", "scripts/*.py", "references/*.md", "models/*", "remotion/**/*"):
        found += source.glob(pattern)
    files = {}
    for path in found:
        rel = path.relative_to(source)
        if path.is_file() and not any(p.startswith(".") or p == "node_modules" for p in rel.parts):
            files[rel.as_posix()] = path
    missing = {"SKILL.md", "uninstall.sh", "scripts/approval_gate.py", "scripts/installer.py",
               "scripts/snap_boundaries.py", "remotion/render.mjs", "remotion/package-lock.json"} - set(files)
    if missing:
        raise InstallError(f"This copy of claude-shorts is incomplete, {', '.join(sorted(missing))} is missing. Clone the repository again.")
    return dict(sorted(files.items()))


def replace_file(data, target, mode):
    """Whole or not at all: a stopped install never leaves half a file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, part = tempfile.mkstemp(prefix=".shorts-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(part, mode)
        os.replace(part, target)
    except BaseException:
        os.unlink(part)
        raise


def back_up(config, skill, names, whole, agent):
    """Copy what will be replaced to a folder outside skills/, where Claude would load it as a skill."""
    base = config / "shorts-backups"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=base))
    if whole:
        shutil.copytree(skill, folder / "shorts", symlinks=True,
                        ignore=shutil.ignore_patterns("node_modules", ".remotion", "__pycache__"))
    pairs = [] if whole else [(skill / rel, folder / "shorts" / rel) for rel in names]
    if agent:
        pairs.append((agent, folder / "agents" / agent.name))
    for path, copy in pairs:
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, copy, follow_symlinks=path.exists())
    return folder


def install(source, config):
    skill = config / "skills" / "shorts"
    files = shipped(source)
    if problem := model_problem(source):
        raise InstallError(problem)
    manifest = open_skill(skill)
    if skill.exists() and skill.resolve() == source:
        raise InstallError("This is the installed copy. Run install.sh from a clone of the repository.")
    fresh, legacy = manifest is None, manifest == {}
    manifest = manifest or {}

    before = {**manifest.get("previous", {}), **manifest.get("files", {})} or (KNOWN if legacy else {})
    dropped = [rel for rel in before if rel not in files and os.path.lexists(skill / rel)]
    check_folders(skill, [*files, *dropped])
    hashes = {rel: sha256(path) for rel, path in files.items()}
    edited = [rel for rel in (*files, *dropped) if os.path.lexists(skill / rel) and not is_ours(skill / rel, rel, manifest)
              and not ((skill / rel).is_file() and sha256(skill / rel) == hashes.get(rel))]

    agent_source, agent = source / "agents" / AGENT, config / "agents" / AGENT
    agent_hash = sha256(agent_source) if agent_source.is_file() else None
    agent_there = os.path.lexists(agent)
    if agent.is_dir():
        raise InstallError(f"{agent} is a folder, but a file belongs there. Nothing was changed. Move it away, then run this again.")
    agent_ours = agent_there and agent.is_file() and sha256(agent) in (manifest.get("agent"), manifest.get("previous_agent"), agent_hash)
    # Dropped files are saved even when they look like ours: the manifest that says so is a plain file.
    drop_agent = agent_ours and not agent_hash
    save_agent = agent if drop_agent or (agent_hash and agent_there and not agent_ours) else None
    save = sorted({*edited, *dropped})
    backup = back_up(config, skill, save, legacy, save_agent) if save or legacy or save_agent else None

    new = {"skill": "claude-shorts", "format": 1, "version": version(source),
           "installed": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "files": hashes, "agent": agent_hash}
    try:
        # First with the old hashes too, so that a stopped install is understood by the next one.
        write_manifest(skill, {**new, "previous": before, "previous_agent": manifest.get("agent")})
        for rel, path in files.items():
            program = path.suffix in (".sh", ".py")
            replace_file(path.read_bytes(), skill / rel, 0o755 if program else 0o644)
        for rel in dropped:
            (skill / rel).unlink()
        remove_empty(skill, dropped)
        if agent_hash:
            replace_file(agent_source.read_bytes(), agent, 0o644)
        elif drop_agent:
            agent.unlink()
        write_manifest(skill, new)
    except OSError as exc:
        saved = f" Your own versions are in {backup}." if backup else ""
        raise InstallError(f"Copying stopped: {exc}.{saved} Fix that, then run install.sh again.") from exc

    print(f"{'Installed' if fresh else 'Updated'}: {skill} ({len(files)} files)")
    if agent_hash:
        print(f"Agent:     {agent}")
    else:
        print(f"Note: agents/{AGENT} is not in this copy, so it was not installed.")
    if dropped:
        print(f"Removed, this version no longer has them: {', '.join(dropped)}. Copies are in {backup}")
    if legacy:
        print(f"The old version was saved whole in {backup}")
    elif edited:
        print(f"You had changed {', '.join(edited)}. Your versions are in {backup}")
    if save_agent:
        print(f"An agent file with the same name was there. It is saved in {backup}")
    for line in old_copies(config):
        print("", line, "Or, if you put nothing of your own in it, delete that folder.", sep="\n")
    packages(skill / "remotion")


def version_1(config):
    """The folder of version 1.0.0, which had another name, or None. It is only ever named, never touched."""
    old = config / "skills" / "claude-shorts"
    try:
        head = (old / "SKILL.md").read_text("utf-8", errors="replace")[:4000]
    except OSError:
        return None
    ours = re.search(r"^name:\s*claude-shorts\s*$", head, re.M) and (old / "scripts/snap_boundaries.py").is_file()
    return old if ours else None


def old_copies(config):
    """One line for each older copy that Claude still loads. Those versions could use every command without asking."""
    found = [("Version 1.0.0", version_1(config), "claude-shorts-1.0.0")]
    skill = config / "skills" / "shorts"
    if looks_like_us(skill) and re.search(r"^\s*-\s*Bash\s*$", (skill / "SKILL.md").read_text("utf-8", errors="replace")[:4000], re.M):
        found.append(("A version from before 2.0", skill, "claude-shorts-before-2.0"))
    return [f"{what} of this skill is still in {old} and nothing in it was changed. Claude loads it too, and that old copy lets "
            "Claude run any command and change any file without asking you. Move it away yourself, in a terminal, then restart "
            f"Claude Code:  mv {shlex.quote(str(old))} {shlex.quote(str(Path.home() / away))}"
            for what, old, away in found if old]


def version(source):
    try:
        return json.loads((source / ".claude-plugin/plugin.json").read_text("utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return "unknown"


def packages(folder, if_needed=False):
    """npm ci, then Chrome, both from inside the remotion folder: Remotion saves Chrome below the current folder."""
    folder = Path(folder).resolve()
    ready = folder / "node_modules" / ".shorts-ready"
    lock = sha256(folder / "package-lock.json")
    if if_needed and ready.is_file() and ready.read_text("utf-8") == lock:
        print("Remotion packages are there.", flush=True)
    else:
        print("Installing the Remotion packages (npm ci)...", flush=True)
        done = subprocess.run(["npm", "ci", "--no-audit", "--no-fund", "--loglevel=error"], cwd=folder, stdin=subprocess.DEVNULL)
        if done.returncode or not ready.parent.is_dir():
            raise InstallError("Remotion packages were not installed, so /shorts cannot render yet. Fix the npm error above, then run this again.")
        ready.write_text(lock, "utf-8")
    print("Getting the Chrome that Remotion renders with (about 100 MB, if it is not there yet)...", flush=True)
    # Quiet, because Remotion prints a long warning about zod here that does not concern the user.
    done = subprocess.run(["npm", "exec", "--no", "--", "remotion", "browser", "ensure"], cwd=folder, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode:
        print(done.stdout.decode("utf-8", "replace")[-2000:], file=sys.stderr)
        print("WARNING: Chrome was not downloaded. The first render tries again; it needs the internet then.", file=sys.stderr)


# ---------------------------------------------------------------- uninstall


def removal(skill, config, manifest):
    """What an uninstall deletes and what it keeps. Reads only."""
    names = {**KNOWN} if not manifest else {**manifest.get("previous", {}), **manifest["files"]}
    delete, edited = {}, []
    for rel in sorted(names):
        path = skill / rel
        if not os.path.lexists(path):
            continue
        plain = not any((skill / p).is_symlink() for p in PurePosixPath(rel).parents if p.parts)
        if plain and is_ours(path, rel, manifest):
            delete[rel] = sha256(path)
        else:
            edited.append(rel)
    generated = [] if (skill / "remotion").is_symlink() else [g for g in GENERATED if os.path.lexists(skill / g)]
    cache = skill / "scripts/__pycache__"
    if cache.is_dir() and not cache.is_symlink() and not (skill / "scripts").is_symlink():
        generated.append("scripts/__pycache__")
    added = []
    for folder, inner, found in os.walk(skill):
        base = Path(folder).relative_to(skill)
        inner[:] = [d for d in inner if (base / d).as_posix() not in generated]
        links = [d for d in inner if (Path(folder) / d).is_symlink()]
        added += [(base / n).as_posix() for n in (*found, *links)]
    known = {*delete, *edited, *generated, MANIFEST}
    agent = config / "agents" / AGENT
    agent_state = None
    if manifest.get("agent") and os.path.lexists(agent):
        same = agent.is_file() and not agent.is_symlink() and sha256(agent) in (manifest["agent"], manifest.get("previous_agent"))
        agent_state = "delete" if same else "edited"
    return {"files": delete, "generated": generated, "edited": edited,
            "added": sorted(set(added) - known), "agent": agent, "agent_state": agent_state}


def short_list(names, room=130):
    text = ", ".join(names)
    return text if len(text) <= room else text[:room].rsplit(", ", 1)[0] + ", ..."


def describe(skill, plan):
    """Detail lines for the person, at most 20, because a permission prompt shows no more."""
    groups = {}
    for rel in plan["files"]:
        top, _, rest = rel.partition("/")
        groups.setdefault(top + "/" if rest else "", []).append(rest or top)
    lines = [f"DELETE {name or 'main folder:'} {len(files)} files: {short_list(files)}" for name, files in sorted(groups.items())]
    for rel in plan["generated"]:
        size = "" if rel.endswith("__pycache__") else f" ({human(disk_size(skill / rel))}, made by npm)"
        lines.append(f"DELETE {rel}/{size}")
    if plan["agent_state"] == "delete":
        lines.append(f"DELETE agent file {plan['agent']}")
    if plan["edited"] or plan["agent_state"] == "edited":
        kept = plan["edited"] + ([str(plan["agent"])] if plan["agent_state"] == "edited" else [])
        lines.append(f"KEEP, changed by you ({len(kept)}): {short_list(kept)}")
    if plan["added"]:
        lines.append(f"KEEP, added by you ({len(plan['added'])}): {short_list(plan['added'])}")
    return lines


def uninstall(config, plan_id):
    skill = config / "skills" / "shorts"
    manifest = open_skill(skill)
    if manifest is None:
        print(f"The shorts skill is not installed in {skill}. Nothing was deleted.")
        return left_over(config)
    plan = removal(skill, config, manifest)
    keeps = plan["edited"] + plan["added"]
    count = len(plan["files"]) + len(plan["generated"]) + (plan["agent_state"] == "delete")
    if not keeps and manifest:
        count += 1  # the manifest goes too
    if not count:
        print(f"Nothing of this skill is left in {skill}. These files are yours: {', '.join(keeps)}")
        return left_over(config)

    if not plan_id:  # the plan itself has room for 20 lines, so the full list goes here
        print("Would be deleted:", *(f"  {rel}" for rel in [*plan["files"], *(g + "/" for g in plan["generated"])]),
              *([f"  {plan['agent']}"] if plan["agent_state"] == "delete" else []), *([] if keeps else [f"  {MANIFEST}"]),
              *(["Would stay:"] if keeps else []), *(f"  {rel}" for rel in keeps), sep="\n", file=sys.stderr)

    import approval_gate
    approval_gate.gate_or_exit(
        plan_id, app="claude-shorts", action="uninstall the shorts skill", target=str(skill), items=count,
        max_cost_usd="0", details=describe(skill, plan),
        params={"skill": str(skill), "files": plan["files"], "generated": plan["generated"],
                "agent": str(plan["agent"]) if plan["agent_state"] == "delete" else None, "keep": keeps})

    if not manifest:  # so that a stopped uninstall can be run again
        manifest = {"skill": "claude-shorts", "format": 1, "version": "before 2.0", "files": plan["files"], "agent": None}
        write_manifest(skill, manifest)
    try:
        for rel in plan["generated"]:
            delete_generated(skill / rel)
        for rel in plan["files"]:
            (skill / rel).unlink()
        if plan["agent_state"] == "delete":
            plan["agent"].unlink()
        remove_empty(skill, [*plan["files"], "scripts/__pycache__/x"])
        if keeps:
            # What stays is still known as ours, so a later install does not refuse the folder.
            changed = {rel: old for rel, old in {**manifest.get("previous", {}), **manifest["files"]}.items() if rel in plan["edited"]}
            write_manifest(skill, {**manifest, "files": changed, "previous": {}, "uninstalled": True,
                                   "agent": manifest.get("agent") if plan["agent_state"] == "edited" else None})
        else:
            (skill / MANIFEST).unlink()
            if not any(skill.iterdir()):
                skill.rmdir()
    except OSError as exc:
        raise InstallError(f"The uninstall stopped: {exc}. Fix that, then run uninstall.sh again.") from exc

    print(f"Uninstalled: {skill} ({count} items deleted)")
    if plan["edited"]:
        print(f"Kept, because you changed them: {', '.join(plan['edited'])}")
        if "SKILL.md" in plan["edited"]:
            print("Claude lists /shorts as long as that SKILL.md is there. Move it away if you do not want that.")
    if plan["agent_state"] == "edited":
        print(f"Kept, because you changed it: {plan['agent']}")
    if plan["added"]:
        print(f"Kept, because you added them: {', '.join(plan['added'])}")
    left_over(config)
    print("Restart Claude Code to finish.")


def delete_generated(path):
    if path.is_symlink():
        path.unlink()
    elif path.name == "__pycache__":
        for item in path.glob("*.pyc"):
            item.unlink()
    else:
        shutil.rmtree(path)


def left_over(config):
    """Name what an uninstall does not touch, with its size, so that nobody wonders where the space went."""
    home = Path.home()
    env = Path(os.environ.get("SHORTS_VENV") or home / ".shorts-skill")
    cache = os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or home / ".cache/huggingface") / "hub"
    found = [(env, "Python environment")]
    found += [(p, "older Python environment") for p in sorted(env.parent.glob(env.name + ".*")) if ENV_COPY.search(p.name)]
    found += [(config / "shorts-backups", "backups of your changed files")]
    found += [(old, "version 1.0.0 of this skill, which Claude still loads and which lets it run any command") for old in [version_1(config)] if old]
    found += [(p, "speech model, also used by other faster-whisper programs")
              for p in sorted(Path(cache).glob("models--*faster-whisper*"))]
    found = [(path, what) for path, what in found if path.exists()]
    if found:
        print("Still on this computer. Delete it yourself if you do not need it:")
        for path, what in found:
            print(f"  {human(disk_size(path.resolve())):>9}  {path}  ({what})")


# ---------------------------------------------------------------- for setup.sh and preflight.sh

# Names that swap-env and setup.sh give: .old-20261222-181500, .new-Ab3dE9
ENV_COPY = re.compile(r"\.(old-\d{8}-\d{6}|new-\w{6})$")


def model_problem(root):
    """Compare the face model with its checksum file. macOS has no sha256sum, so this is done here."""
    try:
        lines = [line.split() for line in (root / MODEL_SUMS).read_text("utf-8").splitlines() if line.strip()]
        for digest, name in lines:
            if sha256(root / "models" / name.lstrip("*")) != digest:
                return f"The face model {root / 'models' / name} is damaged. Clone the repository again, then run install.sh."
    except (OSError, ValueError):
        lines = []
    if not lines:
        return f"The face model or {root / MODEL_SUMS} is missing. Clone the repository again, then run install.sh."
    return None


def check():
    """Problems that stop the Python scripts, one per line."""
    problems = []
    for module in ("faster_whisper", "av", "numpy", "cv2"):
        try:
            importlib.import_module(module)
        except Exception as exc:  # a broken package can raise anything
            problems.append(f"The Python package {module} does not work in {sys.prefix} ({type(exc).__name__}: {exc}).")
    if problem := model_problem(ROOT):
        problems.append(problem)
    for line in problems:
        print(" ".join(line.split()))
    return 1 if problems else 0


def swap_env(new, env):
    """Put a finished environment in place. The old one is renamed, never deleted."""
    new, env = Path(new), Path(env)
    # Python itself finds its environment by place, but the scripts pip wrote name the old path.
    for path in [new / "pyvenv.cfg", *(new / "bin").iterdir()]:
        if path.is_file() and not path.is_symlink() and path.stat().st_size < 100_000:
            data = path.read_bytes()
            if os.fsencode(new) in data:
                path.write_bytes(data.replace(os.fsencode(new), os.fsencode(env)))
    old = None
    if env.exists():
        old = env.with_name(env.name + time.strftime(".old-%Y%m%d-%H%M%S"))
        env.rename(old)
    try:
        new.rename(env)
    except OSError:
        if old:
            old.rename(env)
        raise
    if old:
        print(f"[Python] Your old environment was kept: {old} ({human(disk_size(old))}).\n"
              "         Nothing uses it any more. You may delete it once /shorts works.")


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description="Install or uninstall the shorts skill.")
    sub = parser.add_subparsers(dest="verb", required=True)
    into = sub.add_parser("install", help="copy the skill into Claude's folder")
    out = sub.add_parser("uninstall", help="remove the installed skill, after a person approved")
    for command in (into, out):
        command.add_argument("--config-dir", help="Claude's configuration folder (default: CLAUDE_CONFIG_DIR or ~/.claude)")
    out.add_argument("--plan", metavar="ID", help="approved plan id; without it only a plan is made")
    node = sub.add_parser("packages", help="npm ci and Chrome for one remotion folder")
    node.add_argument("folder")
    node.add_argument("--if-needed", action="store_true", help="skip npm ci when the packages match the lock file")
    sub.add_parser("check", help="test the packages of this Python and the face model")
    sub.add_parser("old-copies", help="name older copies of the skill that Claude still loads")
    swap = sub.add_parser("swap-env", help="put a finished environment in place and keep the old one")
    swap.add_argument("new")
    swap.add_argument("env")
    args = parser.parse_args()
    try:
        if args.verb == "install":
            install(ROOT, config_dir(args.config_dir))
        elif args.verb == "uninstall":
            uninstall(config_dir(args.config_dir), args.plan)
        elif args.verb == "packages":
            packages(args.folder, args.if_needed)
        elif args.verb == "old-copies":
            for line in old_copies(config_dir(None)):
                print(line)
        elif args.verb == "swap-env":
            swap_env(args.new, args.env)
        else:
            return check()
    except InstallError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"ERROR: {exc}. Check that this folder is yours and has free space, then run this again.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Run this again to finish.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
