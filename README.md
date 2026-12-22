# claude-shorts

![claude-shorts header](claude-shorts-header.jpeg)

Turn a long video into short vertical clips with animated captions, for YouTube Shorts, TikTok and Instagram Reels. It is a skill for [Claude Code](https://code.claude.com/docs/en/overview): Claude finds the good moments, you choose, and your own computer cuts, captions and exports them.

You need a video in which somebody speaks. The skill picks moments by what is said.

## What happens

1. **Check** the video, the tools and the free space
2. **Transcribe** the speech on your computer, with a time for every word
3. **Guess the kind of video:** one person, a conversation or a screen recording
4. **Find moments:** Claude reads the transcript and scores the candidates
5. **Show them** in a table with time, length, score, hook and reason
6. **You choose** the segments, change times, and pick caption style and platform
7. **Snap the cuts** to the edges of words, sentences and pauses
8. **Cut and reframe** to 9:16
9. **Render** the captions, a hook text and a progress bar
10. **Export** for each platform, and check every file
11. **Clean up** the temporary files, if you say yes

Nothing is cut or rendered before you have chosen.

## Example

```
You: /shorts /home/ana/Videos/my-talk.mp4
Claude: [transcribes, reads, scores]

| # | Time          | Length | Score | Hook                          |
|---|---------------|--------|-------|-------------------------------|
| 1 | 04:22 - 05:01 | 39 s   | 86    | "Nobody talks about this"     |
| 2 | 12:45 - 13:28 | 43 s   | 82    | "The exact list I use"        |
| 3 | 08:11 - 08:52 | 41 s   | 79    | "I tested this for 6 months"  |

Which segments? Which caption style? Which platform?

You: 1 and 3, bounce, youtube
Claude: [cuts, renders, exports, checks]
shorts/short_01_yt.mp4, shorts/short_03_yt.mp4
```

You can also say it in your own words, such as "make three shorts from this podcast".

## What it can do

- **Choose by content.** Five scores: hook, coherence, emotion, value and payoff. The weights are our own judgement, see [the rubric](references/scoring-rubric.md). They do not predict views.
- **Clean cuts.** A cut goes to the edge of a word, and to the end of a sentence if one is near. Segments can be up to 180 seconds long; the default is 15 to 55.
- **Three caption styles** that mark or color the words as they are spoken: [bold, bounce and clean](references/caption-styles.md).
- **People:** a face detector sets one fixed crop per clip. With two people far apart it stays on one of them and tells you which. **It does not follow who is speaking.**
- **Screen recordings:** a wider crop that pans after the mouse pointer. By default it shows 55 percent of the width; you can show more.
- **Text away from the edges** that the apps usually cover, and the frame rate of your video, up to 60. Numbers and sources: [platform-specs.md](references/platform-specs.md).
- **A check of every file:** every picture can be decoded, size, sound, length, frame rate and the limits of the platform.
- **Older files stay.** An export never overwrites; the older file gets a new name.

**What an NVIDIA card does:** it speeds up the transcription and the final encoding. If it cannot be used, the processor does both and the skill says so. Without a card everything works, but slower.

## Install

You need Linux or macOS (on Windows: WSL), and:

- [Claude Code](https://code.claude.com/docs/en/overview)
- Python 3.10 to 3.14
- Node.js 22 or newer; 24 is a good choice
- FFmpeg (with ffprobe) and jq

```bash
git clone https://github.com/AgriciDaniel/claude-shorts.git
cd claude-shorts
bash install.sh
bash ~/.claude/skills/shorts/setup.sh
```

Then restart Claude Code and type `/shorts`.

| Script | What it does |
|---|---|
| `install.sh` | Copies the skill to `~/.claude/skills/shorts` and its reading agent to `~/.claude/agents`, then downloads the Remotion packages and Chrome into that copy. With `CLAUDE_CONFIG_DIR` set, it uses that folder |
| `setup.sh` | Makes the Python environment `~/.shorts-skill`, and names every program that is missing with the command that installs it. It installs nothing system-wide |

| Download | Size | When |
|---|---|---|
| Python packages | about 180 MB | setup |
| CUDA libraries, only with an NVIDIA card on Linux x86_64 | about 1.4 GB | setup |
| Chrome for rendering | 108 MB | install |
| Remotion packages | together with Chrome about 0.6 GB on disk | install |
| Speech model `large-v3` | about 3.1 GB | first transcription |

**macOS:** version 14 or newer, on Apple silicon and on Intel. Intel Macs work up to Python 3.13. The processor does the work. We have not run the skill on a Mac, see "Tested with".

**Windows:** install [WSL 2](https://learn.microsoft.com/en-us/windows/wsl/install) and run the commands inside it. Chrome needs a few libraries there; `setup.sh` names them.

**Japanese, Thai, Arabic and similar text** in captions uses the fonts of your computer. If it shows as boxes, install the Noto fonts for that script, for example Noto Sans CJK.

### Update

```bash
cd claude-shorts
git pull
bash install.sh
bash ~/.claude/skills/shorts/setup.sh
```

An update removes files that the new version no longer has. These, and installed files that you changed, are saved in `~/.claude/shorts-backups` first; files that you added stay where they are. **Remove older copies first or right after:** a version before 2.0 lets Claude run any command without asking you, as long as its folder is there. `install.sh` replaces `~/.claude/skills/shorts`. The folder `~/.claude/skills/claude-shorts` of version 1.0.0, and `~/.claude/skills/shorts` when you now use the plugin, stay active until you move them away; `setup.sh` and the first step of `/shorts` print the command. Coming from a version before 2.0, the old Python environment is kept as `~/.shorts-skill.old-DATE`; delete it when `/shorts` works. The environment `~/.video-skill` is no longer used.

### Uninstall

```bash
bash ~/.claude/skills/shorts/uninstall.sh
```

It shows what it will delete and asks you to type the folder's path. Files that you added or changed stay. It ends with a list of what else is still there and how big: the Python environment, the backups and the speech model. The folder `~/.local/state/skill-approvals` stays too, because other skills may use it.

## What runs where

Everything that touches your video runs on your computer. The video, the sound and the shorts are not uploaded.

**Claude reads the transcript.** So the text of what is said goes to Anthropic, under the terms of your Claude plan, like everything you type in Claude Code. Do not use the skill for a video whose words may not leave your computer.

| Host | What for | When |
|---|---|---|
| `github.com` | this repository | clone, update |
| `pypi.org`, `files.pythonhosted.org` | Python packages | setup |
| `registry.npmjs.org` | Remotion packages | install, setup |
| `remotion.media`, or `storage.googleapis.com` on Intel Macs and older Linux | Chrome for rendering | install, setup, else the first render |
| `huggingface.co` and its download servers under `hf.co` | speech model | first transcription |
| `127.0.0.1` | hands your clips to Chrome on the same computer | while rendering |

Downloads do not hold your video or its text. The skill needs no account and no key.

**Temporary files** go into a private folder per video, in your system's temp folder. Set `SHORTS_TMP` before you start Claude Code to use another place. Three things use the system's temp folder in any case, and remove their part at the end: the sound during transcription, the still pictures for following the pointer, and Remotion while rendering. `TMPDIR` moves these. A folder `/tmp/claude-shorts` from a version before 2.0 is not removed; delete it when you need nothing from it.

## Cost and license

The code here is free under the [MIT license](LICENSE). There is no charge per video; Claude's reading counts against your plan.

**Remotion has its own license.** It renders the pictures, and it is not MIT. Its [pricing page](https://www.remotion.dev/docs/license/pricing), read on 2026-12-22, says:

- Free License: "For individuals and companies of up to 3 people."
- Company License: "Required if you do not qualify for the Free License." $25 per month per seat for "low volume manual video creations", or $0.01 per render with a minimum of $100 per month for "batch rendering and automated video products".

So a company of four or more people needs a license from Remotion, also when it renders on its own computers. The [license text](https://github.com/remotion-dev/remotion/blob/main/LICENSE.md) also makes it free for non-profit organizations. Those pages decide, not this one.

The caption fonts are under the [SIL Open Font License](remotion/public/fonts/OFL.txt), the face detection model is under the [MIT license](models/LICENSE).

## Deleting needs your yes

Two things here delete files that you may still want: the cleanup of a run and the uninstaller. Both first make a list and stop. They go on only after a person approved exactly that list. The scripts remove their own half-finished files without asking.

| Rule | Kept by |
|---|---|
| A finished run and the installed skill are deleted only with approval | `scripts/cleanup.py` and `scripts/installer.py`, through `scripts/approval_gate.py` |
| A run writes only into its own folder, and cleanup deletes only files the skill makes | `scripts/shorts_run.py` |
| A segments file with wrong times or texts stops the work | `scripts/check_segments.py` |
| An export overwrites nothing | `scripts/export.sh` |
| No script replaces the source video, or without `--run` a file that it did not write | `scripts/shorts_run.py`, `scripts/extract_clips.py`, `remotion/render.mjs` |

- **Installed with `install.sh`:** Claude gives you one command to run in a terminal window of your own. If you do not run it, the files simply stay.
- **Loaded as a plugin** (this repository is also a valid plugin folder): a hook, `hooks/hooks.json`, makes Claude Code ask you directly. The hook looks at shell commands that name the approval script, its folder, `--plan` or an approval ticket, and at the path of each file write, to keep writes out of the approval folder. In bypass mode and with `claude -p` it gives no approval, and you use the terminal command.

Plans and approvals are in `~/.local/state/skill-approvals`, in plain text, for up to two days. Limits and the rest of the security model: [SECURITY.md](SECURITY.md).

The approval stops a mistaken agent, not one that is told to get past it. [SECURITY.md](SECURITY.md) says how, and what not to put on your allow list.

## Tested with

For version 2.0.0, on 2026-12-22:

- **Tested by us:** Linux (Fedora 45) with an NVIDIA RTX 5070 Ti and Node.js 24. From installation to finished files with Python 3.12, installation and transcription also with 3.14, unit tests with 3.10 to 3.14.
- **Unit tests only:** the CI of this repository is set up for Ubuntu and macOS. It had not run yet when this was written; its [results](https://github.com/AgriciDaniel/claude-shorts/actions) show the state now.
- **Not tested by us:** the whole skill on macOS or in WSL, other NVIDIA cards, AMD and Intel graphics.

If it works or fails for you on another system, an [issue](https://github.com/AgriciDaniel/claude-shorts/issues) with the details helps.

## What is in the folder

```
claude-shorts/
├── SKILL.md              what Claude follows
├── agents/               the agent that reads the transcript, with only the Read tool
├── references/           scoring, caption styles, platform limits
├── scripts/              check, transcribe, cut, reframe, export, validate, clean up
├── remotion/             captions and rendering
├── models/               face detection model with its checksum
├── hooks/                the approval prompt for plugin installs
├── evals/                test cases that run Claude
├── tests/, ci/           tests and checks that do not
├── docs/                 notes for contributors, list of sources
└── install.sh, setup.sh, uninstall.sh
```

It is built on [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Remotion](https://remotion.dev/), [OpenCV](https://opencv.org/) with the YuNet face detector, and [FFmpeg](https://ffmpeg.org/).

## Support

- **Issues**: [GitHub Issues](https://github.com/AgriciDaniel/claude-shorts/issues)
- **Contributing**: [CONTRIBUTING.md](CONTRIBUTING.md)

---

## Author

Built by [Agrici Daniel](https://agricidaniel.com/about) - AI Workflow Architect.

- [Blog](https://agricidaniel.com/blog) - Deep dives on AI marketing automation
- [AI Marketing Hub](https://www.skool.com/ai-marketing-hub) - Free community, 2,800+ members
- [YouTube](https://www.youtube.com/@AgriciDaniel) - Tutorials and demos
- [All open-source tools](https://github.com/AgriciDaniel)
