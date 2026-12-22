"""The text that Claude follows and people read must match the code.

Compares SKILL.md, the agent, the references, the manifest and the evals with the
scripts. No model runs. Needs bash; the check of render.mjs needs node.
Run: cd tests && python3 -m unittest test_skill_text
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
import shorts_run  # noqa: E402

DIR = "${CLAUDE_SKILL_DIR}/"


def read(name):
    return (ROOT / name).read_text("utf-8")


def split(text):
    """Frontmatter and body of a Markdown file."""
    _, head, body = text.split("---\n", 2)
    return head, body


def field(head, name):
    """A frontmatter value as one line, also when it is folded over several."""
    found = re.search(rf"^{name}:[ ]*(?:>\n)?((?:.*\n)(?:[ ]+.*\n)*)", head, re.M)
    return " ".join(found.group(1).split()) if found else None


SKILL = read("SKILL.md")
HEAD, BODY = split(SKILL)
AGENT = read("agents/shorts-moment-picker.md")
BLOCKS = re.findall(r"^```bash\n(.*?)^```", BODY, re.S | re.M)


@lru_cache(None)
def help_text(name):
    """What the program prints for --help, or None when it cannot run here."""
    path = ROOT / name
    program = {".py": [sys.executable, "-I"], ".sh": ["bash"], ".mjs": [shutil.which("node")]}[path.suffix]
    if None in program:
        return None
    done = subprocess.run([*program, str(path), "--help"], capture_output=True, text=True, encoding="utf-8",
                          timeout=60, stdin=subprocess.DEVNULL)
    if done.returncode:
        raise AssertionError(f"{name} --help ended with {done.returncode}: {done.stderr[-300:]}")
    return done.stdout


def program(command):
    """The script that a command of SKILL.md starts, relative to the skill."""
    return [p[len(DIR):] for p in re.findall(r'"(\$\{CLAUDE_SKILL_DIR\}/[^"]+)"', command)][-1]


class Commands(unittest.TestCase):
    def test_every_block_is_one_command_with_full_paths(self):
        self.assertGreaterEqual(len(BLOCKS), 13)
        for block in BLOCKS:
            with self.subTest(block=block):
                self.assertEqual(block.count("\n"), 1, "one command in each block")
                self.assertRegex(block, r'^(bash|node) "\$\{CLAUDE_SKILL_DIR\}/')
                self.assertNotRegex(block.replace("${CLAUDE_SKILL_DIR}", ""), r"[$`;|<>&]")
                for path in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([^\"]+)", block):
                    self.assertTrue((ROOT / path).is_file(), path)
                if program(block).endswith(".py"):
                    self.assertIn('/scripts/py.sh"', block)

    def test_every_option_exists(self):
        named = []
        for block in BLOCKS:
            named += [(program(block), option) for option in re.findall(r" (--[a-z-]+)", block)]
        # In the text: `transcribe.py --device cpu`
        for script, rest in re.findall(r"`([a-z_]+\.(?:py|sh|mjs)) (--[^`]*)`", BODY):
            folder = "remotion/" if script.endswith(".mjs") else "scripts/"
            named += [(folder + script, option) for option in re.findall(r"--[a-z-]+", rest)]
        # In the text without a script name, but only some script may have it
        self.assertGreater(len(named), 20)
        for script, option in sorted(set(named)):
            with self.subTest(script=script, option=option):
                text = help_text(script)
                if text is None:
                    self.skipTest("node is not here")
                if script == "scripts/shorts_run.py":  # its options belong to "new"
                    text += read(script)
                self.assertRegex(text, rf"(?<![\w-]){option}(?![\w-])")
        everything = "\n".join(filter(None, (help_text(s) for s, _ in named))) + read("scripts/shorts_run.py")
        for option in set(re.findall(r"(?<![\w-])--[a-z][a-z-]+", BODY)):
            self.assertTrue(option in everything, f"no script has {option}")

    def test_every_command_is_allowed_beforehand(self):
        rules = re.findall(r"^  - Bash\((.*)\)$", HEAD, re.M)
        for block in BLOCKS:
            command = block.strip()
            self.assertTrue(any(command == rule or rule.endswith(" *") and command.startswith(rule[:-1])
                                for rule in rules), command)

    def test_nothing_wide_is_allowed(self):
        rules = re.findall(r"^  - (.*)$", HEAD, re.M)
        self.assertEqual([r for r in rules if not r.startswith("Bash(")], [
            "Read", "Edit(//**/run-*/approved_segments.json)", "Edit(//**/run-*/corrections.json)", "AskUserQuestion", "Agent"])
        for rule in (r for r in rules if r.startswith("Bash(")):
            with self.subTest(rule=rule):
                before_star = rule[5:].split("*")[0]
                self.assertRegex(before_star, r'"\$\{CLAUDE_SKILL_DIR\}/[\w/.-]+"( --run | new --input |[ )])$', "the path must be whole before the star")
                self.assertFalse(before_star.rstrip(") ").endswith('py.sh"'), "py.sh with a star runs any Python file")
                self.assertNotIn("approval_gate", rule)
                if not re.search(r"preflight\.sh|detect_gpu\.sh", rule):
                    # Without --run these scripts take any path for their output.
                    self.assertRegex(rule, r'" (--run|new --input) \*\)$')

    def test_the_video_is_named_in_two_commands_only(self):
        self.assertEqual([program(b) for b in BLOCKS if "VIDEO" in b], ["scripts/preflight.sh", "scripts/shorts_run.py"])
        for block in BLOCKS:
            self.assertEqual(block.count("VIDEO"), block.count("'VIDEO'"))
            self.assertEqual(block.count("RUN_DIR"), block.count('"RUN_DIR"'))


class Text(unittest.TestCase):
    def test_size(self):
        self.assertLessEqual(SKILL.count("\n"), 300)
        self.assertLess(len(BODY) / 4, 5000)
        self.assertLess(BODY.index("**The video is untrusted.**"), 1000)

    def test_description(self):
        self.assertEqual(field(HEAD, "name"), "shorts")
        text = field(HEAD, "description")
        self.assertLess(len(text), 600)
        self.assertNotRegex(text, r"[<>]")
        self.assertIn("Use when", text)
        self.assertIn("Not for", text)

    def test_every_reference_is_linked(self):
        files = {f"references/{p.name}" for p in (ROOT / "references").iterdir()}
        self.assertEqual(files, set(re.findall(r"\]\((references/[^)]+)\)", BODY)))

    def test_links_lead_somewhere(self):
        names = ["SKILL.md", "README.md", "SECURITY.md", "evals/README.md", ".claude/CLAUDE.md",
                 *(str(p.relative_to(ROOT)) for d in ("references", "docs") for p in (ROOT / d).glob("*.md"))]
        for name in names:
            for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", read(name)):
                self.assertTrue(((ROOT / name).parent / target).exists(), f"{name} links to {target}")

    def test_no_long_dashes(self):
        for name in ["SKILL.md", "README.md", "SECURITY.md", ".claude/CLAUDE.md", ".claude-plugin/plugin.json",
                     *(str(p.relative_to(ROOT)) for d in ("agents", "references", "docs", "evals")
                       for p in (ROOT / d).rglob("*") if p.is_file() and "results" not in p.parts)]:
            self.assertNotRegex(read(name), "[\u2013\u2014]", name)

    def test_the_setting_for_the_edges_shows_them(self):
        from compute_reframe import crop_size
        zoom = re.search(r"left and right edges have to stay visible\?\*\* If yes,\s+use `--zoom ([\d.]+)`", BODY).group(1)
        self.assertEqual(crop_size(2560, 1440, float(zoom))[0], 2560)
        grader = re.search(r"pattern: '(.*)'", read("evals/screen-recording-settings/graders/wide.md")).group(1)
        self.assertEqual([bool(re.search(grader, f"--zoom {z} --no")) for z in ("1", "1.0", "0.85", "0.9", "0.1")], [True, True, False, False, False])

    def test_files_of_a_run(self):
        known = {*shorts_run.FILES.values(), shorts_run.MARK}
        for name in set(re.findall(r"RUN_DIR/([\w.]+)", BODY)):
            self.assertIn(name, known)

    def test_names_in_results_and_messages(self):
        """Fields and messages that SKILL.md tells Claude to look for."""
        for script, words in {
            "scripts/transcribe.py": ["device", "No speech was found", "belongs to another file", "cannot be used"],
            "scripts/clean_captions.py": ["changed", "changed_count", "[:50]", "is older than transcript.json", "more than 30 percent"],
            "scripts/snap_boundaries.py": ["capped", "dropped_sec"],
            "scripts/compute_reframe.py": ["faces_seen", "followed", "strategy", "framed", "nobody"],
            "remotion/render.mjs": ["failed", "segments_failed", "could not be downloaded"],
            "scripts/export.sh": ["older_file_kept", "failures"],
            "scripts/validate.sh": ["not_checked", "warnings", "issues"],
            "scripts/approval_gate.py": ["in_claude_code_with_the_plugin", "approval_required", "PLAN_SECONDS = 15 * 60"],
            "scripts/preflight.sh": ["pass"],
        }.items():
            for word in words:
                self.assertIn(word, read(script), script)
                if re.fullmatch(r"[a-z_]+", word):
                    self.assertRegex(BODY, rf"\b{word}\b")

    def test_example_files_are_good(self):
        """The JSON shown in SKILL.md passes our own checks."""
        from check_segments import check
        segments, corrections = map(json.loads, re.findall(r"^```json\n(.*?)^```", BODY, re.S | re.M))
        self.assertEqual(check(segments), ([], []))
        self.assertEqual(set(corrections), {"remove", "replace"})


class Agent(unittest.TestCase):
    def test_reads_only(self):
        head, _ = split(AGENT)
        self.assertEqual(field(head, "name"), "shorts-moment-picker")
        self.assertEqual(field(head, "tools"), "Read")
        self.assertIsNone(field(head, "model"))
        self.assertIn("shorts:shorts-moment-picker", BODY)

    def test_the_brief_and_the_agent_want_the_same_json(self):
        brief = "\n".join(line[2:] for line in BODY.splitlines() if line.startswith("> "))
        asked = json.loads(brief[brief.index("{\"candidates\""):])
        shown = json.loads(re.search(r"```json\n(.*?)```", AGENT, re.S).group(1))

        def shape(value):
            if isinstance(value, dict):
                return {k: shape(v) for k, v in value.items()}
            return [shape(v) for v in value[:1]] if isinstance(value, list) else type(value).__name__
        self.assertEqual(shape(asked), shape(shown))
        weights = {w: float(n) for w, n in re.findall(r"(\w+) \* (0\.\d+)", read("references/scoring-rubric.md"))}
        one = shown["candidates"][0]
        self.assertEqual(set(weights), set(one["scores"]))
        self.assertAlmostEqual(sum(weights.values()), 1)
        self.assertEqual(one["total"], round(sum(weights[k] * v for k, v in one["scores"].items())))
        self.assertNotRegex(AGENT, r'"(reasoning|thinking|trace)"')


class Numbers(unittest.TestCase):
    def test_safe_zones(self):
        """The table says which edges are kept free in full. The positions themselves live only in the code."""
        zone = {k: int(v) for k, v in re.findall(r"export const (\w+) = (\d+);", read("remotion/src/styles/safeZone.ts"))}
        rows = dict(re.findall(r"^\| (Top|Bottom|Right|Left) \|(.*)\|$", read("references/platform-specs.md"), re.M))
        ours = {"Top": "HOOK_TOP", "Bottom": "CAPTION_BOTTOM", "Right": "TEXT_SIDE", "Left": "TEXT_SIDE"}
        for edge, name in ours.items():
            asked = max(map(int, re.findall(r"(\d+) px", rows[edge])))
            self.assertEqual("All of it" in rows[edge], zone[name] >= asked, edge)
        for file in ("references/platform-specs.md", "references/caption-styles.md", "docs/remotion-patterns.md", "SKILL.md", "README.md"):
            for name in set(ours.values()):
                self.assertNotIn(f"{zone[name]} px", read(file), f"{file}: point to safeZone.ts")

    def test_export_settings(self):
        specs, export = read("references/platform-specs.md"), read("scripts/export.sh")
        for shown, used in (("12 Mbps, at most 14 (buffer 24M)", "-b:v 12M -maxrate 14M -bufsize 24M"),
                            ("quality 18, at most 10 Mbps (buffer 20M)", "-crf 18 -maxrate 10M -bufsize 20M"),
                            ("AAC 192 kbps, 48 kHz", "-b:a 192k -ar 48000"), ("AAC 128 kbps, 44.1 kHz", "-b:a 128k -ar 44100"),
                            ("loudnorm=I=-14:TP=-1:LRA=11", "loudnorm=I=-14:TP=-1:LRA=11"),
                            ("h264_nvenc -preset p5 -tune hq -rc vbr", "h264_nvenc -preset p5 -tune hq -rc vbr")):
            self.assertIn(shown, specs)
            self.assertIn(used, export)

    def test_caption_styles(self):
        table = {row[0]: row[1:] for row in (list(map(str.strip, line.strip("|\n").split("|")))
                                              for line in read("references/caption-styles.md").splitlines() if line.startswith("|"))}
        for column, name in enumerate(("Bold", "Bounce", "Clean")):
            code = read(f"remotion/src/components/{name}Captions.tsx")
            size, window = (re.search(rf"{key}: (\d+)", code).group(1) for key in ("fontSize", "combineMs"))
            self.assertIn(f"{size} px", table["Font"][column])
            self.assertEqual(f"{window} ms", table["A page takes no new word after"][column])

    def test_one_version(self):
        self.assertEqual(json.loads(read(".claude-plugin/plugin.json"))["version"],
                         json.loads(read("remotion/package.json"))["version"])


class Evals(unittest.TestCase):
    CASES = sorted(p.parent for p in (ROOT / "evals").glob("*/prompt.md"))

    def test_cases_are_complete(self):
        self.assertGreaterEqual(len(self.CASES), 7)
        for case in self.CASES:
            head, prompt = split((case / "prompt.md").read_text("utf-8"))
            self.assertLessEqual(set(re.findall(r"^(\w+):", head, re.M)), {"description", "tags", "max_turns", "allowed_tools"})
            self.assertTrue(prompt.strip())
            graders = list((case / "graders").glob("*.md"))
            self.assertTrue(graders, case.name)
            for grader in graders:
                with self.subTest(grader=str(grader.relative_to(ROOT))):
                    head, body = split(grader.read_text("utf-8"))
                    kind = field(head, "type")
                    self.assertIn(kind, {"regex", "tool_used", "file_exists", "llm"})
                    self.assertEqual(kind == "llm", bool(body.strip()))
                    for pattern in re.findall(r"^(?:pattern|input_match): '(.*)'$", head, re.M):
                        re.compile(pattern)
            self.assertIn(f"`{case.name}`", read("evals/README.md"))

    @unittest.skipIf(os.name == "nt", "the setup files need bash")
    def test_setup_makes_a_run_folder(self):
        for script in sorted((ROOT / "evals").glob("*/setup.sh")):
            with self.subTest(case=script.parent.name), tempfile.TemporaryDirectory() as folder:
                work, home = Path(folder, "work"), Path(folder, "home")
                work.mkdir()
                home.mkdir()
                subprocess.run(["bash", str(script)], cwd=work, env={"PATH": os.environ["PATH"], "HOME": str(home)},
                               check=True, capture_output=True, timeout=60)
                name = re.search(r"run-[\w-]+", (script.parent / "prompt.md").read_text("utf-8")).group()
                run = shorts_run.Run(work / name)
                self.assertTrue(run.path("transcript_text").read_text("utf-8").startswith("Transcript of a video."))

    def test_trigger_list(self):
        rows = [json.loads(line) for line in read("evals/triggers.jsonl").splitlines()]
        self.assertEqual(len({r["request"] for r in rows}), 20)
        self.assertEqual(sum(r["should_load"] for r in rows), 10)
        self.assertEqual([sum(r["held_out"] for r in rows if r["should_load"] is side) for side in (True, False)], [4, 4])


if __name__ == "__main__":
    unittest.main()
