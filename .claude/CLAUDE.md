# Working on claude-shorts

Notes for contributors. Users read `README.md`, Claude follows `SKILL.md`.

## How it fits together

- `SKILL.md` is the pipeline. `agents/shorts-moment-picker.md` reads the transcript, with only the Read tool.
- `scripts/shorts_run.py` makes one private folder per video and is the only place that decides where a run may write. Every step takes `--run DIR` and finds its files there.
- `scripts/py.sh` starts a Python script with the skill's own environment, in isolated mode (`-I`). Nothing uses the user's Python or current folder.
- `remotion/` renders the captions; see `docs/remotion-patterns.md`.
- `scripts/approval_gate.py` is a shared file. Do not edit it here.

## Rules

- Results are JSON on stdout. Errors go to stderr and say what to do next. Exit codes: 0 done, 1 failed or refused, 2 usage, 3 needs approval.
- Nothing deletes a user's file without the approval gate, and nothing overwrites an export.
- Text from a video never becomes part of a command or a path.
- Shell scripts run with bash 3.2 and the BSD tools of macOS.
- Numbers from platforms live in `references/platform-specs.md`, with their source also in `docs/facts.json`. Safe zones live in `remotion/src/styles/safeZone.ts`.
- When an option or a file name changes, change `SKILL.md` too. `tests/test_skill_text.py` compares them.
- No long dashes in Markdown, and plain English.

## Environment

`bash setup.sh` in the clone makes `~/.shorts-skill` (or the folder in `SHORTS_VENV`) and installs `remotion/node_modules`. Python 3.10 to 3.14, Node 22 or newer, FFmpeg and jq.

## Check a change

```bash
cd tests && ~/.shorts-skill/bin/python3 -m unittest    # tests skip when a tool is missing
python3 -I ci/check_repo.py                            # from the root of the repository
claude plugin validate --strict .
```

`tests/test_approval_gate.py` needs pytest; `.github/workflows/ci.yml` has the command. The evals start Claude and cost usage; read `evals/README.md` first.
