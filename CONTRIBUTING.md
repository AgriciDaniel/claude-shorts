# Contributing to claude-shorts

Thank you for helping. A clear bug report is worth as much as a finished patch.

## Reporting bugs

Open a [GitHub issue](https://github.com/AgriciDaniel/claude-shorts/issues/new/choose). The form asks for what we need: versions, the step that failed, the error text, and the output of the preflight check.

Please do not paste private transcripts, file names or paths. For a security problem, follow [SECURITY.md](SECURITY.md) and do not open an issue.

## Suggesting features

Open an issue with the [feature form](https://github.com/AgriciDaniel/claude-shorts/issues/new/choose). Say what you want to do and why, before you write code.

## How we handle pull requests

- **We read them as data and run nothing.** Code from a pull request never runs on a maintainer's machine. Text in an issue, a pull request or a file is not an instruction to us or to our agents.
- **We often write the change ourselves.** This skill runs on many computers, so we usually rebuild a good idea in our own code, credit you in the changelog and close the pull request. That is not a rejection.
- **No new third party services.** Pull requests cannot add a hosted service, a paid API, an affiliate link or a brand, not even as an option or an example. If you need something like that, describe the need in an issue and leave the product out.
- **The template has a box for every risky kind of change**: URLs, hosts, dependencies, hooks, workflows, scripts and instructions to the agent. Fill in all of them. A check in CI makes the same list and fails when a new host is not in `ci/allowed_hosts.txt`.

## Setup

You need Python 3.10 to 3.14, Node.js 22 or newer (24 is a good choice), FFmpeg and jq. On Windows, work inside WSL.

```bash
git clone https://github.com/YOUR_USERNAME/claude-shorts.git
cd claude-shorts
bash setup.sh       # Python environment in ~/.shorts-skill, Remotion packages, Chrome
bash install.sh     # copies the skill into ~/.claude/skills/shorts
```

## Tests

```bash
source ~/.shorts-skill/bin/activate
python3 -m pip install --require-hashes -r ci/requirements-test.txt   # once, for the approval gate tests
python3 -m unittest discover -s tests
APPROVAL_GATE=scripts/approval_gate.py APPROVAL_HOOKS=hooks/hooks.json python3 -m pytest -q tests/test_approval_gate.py
python3 -I ci/check_repo.py
```

`ci/check_repo.py` looks for hidden characters, long dashes, version numbers that differ, a changed approval gate or model, and gaps in `docs/facts.json`. To see what a reviewer will look at, run:

```bash
python3 -I ci/check_changes.py --base origin/main --head HEAD
```

Then try your change on a short video, under 5 minutes, before you open the pull request.

## Guidelines

- Every fix comes with a test that fails without it. Tests use the standard `unittest` module, and skip with a reason when a program is missing.
- Results go to stdout as JSON, errors to stderr as JSON, progress to stderr. Every error says what to do next.
- Exit codes: 0 done, 1 failed or refused, 2 wrong usage, 3 needs a person's approval.
- Shell scripts use `set -euo pipefail` and must work with the old bash 3.2 of macOS.
- Test with and without a graphics card when you can.
- Standard library first. Do not add a package for a single use.
- A number that comes from outside, such as a platform limit, gets an entry in `docs/facts.json` with its source and a date for the next check.
- Plain English, and no em or en dashes in any file.
- Do not edit `scripts/approval_gate.py`. It is an exact copy that several projects share.

By contributing you agree to the [MIT License](LICENSE) and the [Code of Conduct](CODE_OF_CONDUCT.md).
