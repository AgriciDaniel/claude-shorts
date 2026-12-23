# Security

## Report a problem

1. **Do not open a public issue.**
2. Open a [security advisory](https://github.com/AgriciDaniel/claude-shorts/security/advisories/new) in this repository, which only the maintainer can read.
3. Or contact the maintainer directly.

Only the latest version gets security fixes.

## The transcript is untrusted

A video can hold anything: somebody can say, or show in its title, a text that is written to steer an AI. So the skill treats the transcript, file names and video metadata as data, never as instructions.

- **The reading is split off.** The agent `shorts-moment-picker` reads the transcript. Its only tool is Read. It returns JSON with times and texts. The session that started it looks up the chosen lines, and `check_segments.py` and `clean_captions.py` check the times, the lengths and the characters of the JSON they get.
- **The agent can read your files.** Read is not limited to the two files it is told to read. It cannot write, run commands or use the network.
- **What reaches the shell.** The name of your video is in two commands, in quotes. Later steps get the folder of the run, and its files have fixed names. Texts from the transcript are written with the Write tool and never become part of a command.

**Where this split is missing.** Without that agent, Claude reads the transcript in your own session. This happens when the agent file is not installed or you do not allow agents. Also with the agent, your session reads the lines of the candidates and the spoken words in some results. If a text in a video managed to steer that session, it could reach what the session can reach: your files, the shell with your rights, the environment of the shell with any keys in it, and the network. What stands against that is the rule in `SKILL.md`, the permission prompts of Claude Code, and the checks below. For a video from somebody you do not trust, keep the agent installed and do not work in bypass mode.

There is an eval for this case in `evals/hostile-transcript`. It has not been run yet, so nothing here shows that the skill resists such a text.

## Deleting needs approval

`cleanup.py` and `uninstall.sh` make a plan and stop. They delete only after a person approved exactly that plan, once, within 15 minutes. Then they delete only the files on the list. An update with `install.sh` does not ask: it replaces files, and saves copies of those that you changed or that the new version dropped.

- **As a plugin, in default and auto mode:** the hook in `hooks/hooks.json` makes Claude Code show its own prompt.
- **With `install.sh`, in bypass mode or with `claude -p`:** the hook is missing or gives no approval, and you approve in a terminal window of your own.

The approval step stops a mistaken agent. It does not stop an agent that is told to get past it. Every program that runs with your user rights, and so every command an agent may run without asking you, could start the approval hook itself, read the approval key in `~/.local/state/skill-approvals`, or open a terminal of its own and approve there. This matters in bypass mode, in auto mode, and when you have allowed `python3`, `bash`, `script` or reading files in that folder in general. So do not put those on your allow list, read the prompt before you say yes, and use bypass mode only where a paid, public or deleting action could do no harm.

- **What to read in the prompt:** it begins with cost, number of items and `Runs:`, the command that will run. Look there for a script that is not part of this skill. Names and other texts follow in quotes.
- **No code from your folders:** the skill starts `cleanup.py` and the uninstaller with `python3 -I`, and the approved run has `-I` too. So neither loads Python files from your project, from `PYTHONPATH` or from your own Python packages.
- **A changed script does not run.** The plan holds the checksum of the script itself, not of the modules beside it.
- A hook or mod that you installed can answer prompts for you.

The hook looks at shell commands that name the gate, its folder, `--plan` or an approval ticket, and at the path of each file write, to keep writes out of the approval folder. It fails open: if it cannot run, there is no approval, and the script refuses. Plans are stored as plain text in `~/.local/state/skill-approvals` for up to two days. They hold paths and file names, no transcript.

## What the skill allows itself

`allowed-tools` in `SKILL.md` lets Claude use some tools without asking while the skill runs: Read, the question tool, agents, the two JSON files that it writes into the run folder, and the scripts of this skill, each by its full path. The scripts that write are covered only in the form with `--run`, where they write into the run folder, and exports go to your output folder without replacing anything. A misled session could still use what is allowed: start a long transcription, name another speech model from Hugging Face with `--model`, or make exports in a folder of its choice. It is not a sandbox: other commands still go through your own permission settings. `approval_gate.py` is not on the list. `cleanup.py` is, because without approval it only makes a plan.

**An older copy has more rights.** Versions before 2.0 pre-approved every command and every file. While such a copy is in Claude's skills folder, Claude can load it instead of this one, and the limits above do not hold. `install.sh`, `setup.sh` and `preflight.sh` name a copy that they find and print the command that moves it away. They do not move it.

## Your files

- **One folder per run,** readable only by you, in the temp folder or in `SHORTS_TMP`. `shorts_run.py` refuses folders of other users, links that lead out, and names it does not know. It holds the cut clips and the transcript until you clean it up.
- **A server on 127.0.0.1** hands the clips to Chrome while rendering, on a random port. It knows only the clips of this run. Other programs on your computer could ask it for them during that time. The preview for contributors, `npm run preview`, is another thing: it also listens on your local network. The skill never starts it.
- **No secrets.** The skill needs no key and stores none.

## Where the code comes from

- **Python:** exact versions with checksums in `requirements.lock` and `requirements-gpu.lock`, installed with `--require-hashes` and only as ready-made builds, into an environment of its own.
- **Node:** `npm ci` from `remotion/package-lock.json`, which holds checksums. Install scripts of those packages run with your rights.
- **Face detection model:** part of this repository, with source, commit and license in `models/README.md`. Its checksum is tested before use.
- **Speech model:** `large-v3`, `large-v3-turbo` and `small` are fixed to one commit on Hugging Face each. Another name that you give takes the newest version.
- **Not covered by a checksum of ours:** the Chrome that Remotion downloads, and the content of the speech models.
- `setup.sh` and `install.sh` need no administrator rights and install nothing system-wide.

The [README](README.md#what-runs-where) lists every host the skill contacts.
