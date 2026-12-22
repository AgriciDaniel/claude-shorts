# Changelog

## v2.0.0 (2026-12-22)

New installs work again, on Python 3.10 to 3.14, and the skill no longer needs mediapipe or PyTorch. Captions keep their word spaces, sound and picture stay in step with the source, and cleaning up deletes nothing before you approved the list.

Thanks to @blazardsky (#12, #13), @dan-dance (#14) and @Mandrilsquad1441 (#15). Their reports and proposals showed us the problems. We wrote the fixes ourselves.

### Update from 1.x

1. Get the new version, then run `bash install.sh` and `bash ~/.claude/skills/shorts/setup.sh`. The old skill folder is saved in `~/.claude/shorts-backups`, and the old Python environment is kept as `~/.shorts-skill.old-DATE`. Delete both when the new version works for you.
2. Move older copies away. A version before 2.0 lets Claude run any command without asking you, as long as its folder is there. That is `~/.claude/skills/claude-shorts` if you once installed version 1.0.0, and `~/.claude/skills/shorts` if you now use the plugin. `install.sh`, `setup.sh` and the first step of `/shorts` name such a folder and show the command. They do not touch it.
3. Restart Claude Code.

**To go back to 1.1.0** (commit `a369fad`): run `bash ~/.claude/skills/shorts/uninstall.sh`, then in your clone `git checkout a369fad && bash install.sh`, and `npm ci` in `~/.claude/skills/shorts/remotion`. If you have a `~/.shorts-skill.old-DATE`, delete `~/.shorts-skill` and give the old one that name again.
Without that old environment, or a `~/.video-skill` that still works, there is no way back: a new setup of 1.1.0 fails, for the reasons under "Fixed".

### Changed: what you may have to do

- **Every video gets its own private run folder.** The shared folder `/tmp/claude-shorts` is no longer used. `SHORTS_TMP` still works and now names the folder in which run folders are made.
- **Cleaning up needs your approval.** The skill shows which files it would delete. After `install.sh`, you approve with one command in a terminal window of your own; as a plugin, Claude Code asks you. Only files that the run made are deleted. `uninstall.sh` asks too, and keeps files you added or changed.
- **The skill no longer uses `~/.video-skill`.** It has its own environment, `~/.shorts-skill`, or the folder in `SHORTS_VENV`. Your `~/.video-skill` is not touched.
- **Node.js 22 or newer.** Older versions get a warning, because they no longer get security updates.
- **`jq` is needed, `bc` and `rsync` are not.** Setup stops when ffmpeg, ffprobe or jq is missing and prints the command that installs them.
- **`uninstall.ps1` is gone.** The skill needs bash, so on Windows it runs inside WSL.
- **`export.sh` no longer skips a short that exists.** It makes a new file and keeps the older one under a name with its date. `--force` is accepted and changes nothing.
- **Scripts of your own** that call ours: scripts print JSON results to stdout and errors to stderr, and exit 1 when any file failed, 2 for wrong options. `validate.sh` used to exit 0. `reframe.json` says `face-fixed` where it said `face-track`. Without `--run`, `render.mjs` needs `--output-dir`, and no script replaces a file it did not write: move old results away first.
- **An old `/tmp/claude-shorts` stays.** It can hold transcripts and clips. Delete it when you need nothing from it.
- **An update removes files that the new version no longer has.** It saves copies of them in `~/.claude/shorts-backups` first.

### Fixed

- Content detection and reframing stopped with `module 'mediapipe' has no attribute 'solutions'`. Faces are now found by YuNet through OpenCV. The model ships with the skill, so nothing is downloaded or reported while you work (#12, #14)
- Transcription stopped with `open() got an unexpected keyword argument 'metadata_errors'` (#12, #13)
- Later steps ran with the system's Python instead of the skill's own (#14)
- `setup.sh` ignored `requirements.txt`. It now installs exact versions with checksums from a lock file (#15)
- Export and validation use only options that the macOS tools have, and work where numbers have a decimal comma (#12, #13, #15)
- The final check rejected good exports with `Resolution is 1080,x1920,, expected 1080x1920` (#12)
- Captions lost the spaces between words when Claude had corrected the transcript. Claude now lists the words to change, each with its number and its old text, and a script applies them. When the two do not fit, it changes nothing
- Screen recordings in which the picture stands still for a while can be cut. Captions fit when the sound begins later than the picture
- Segments longer than 90 seconds were cut or rejected. Shorts can be up to 180 seconds
- Phone videos with a rotation tag were cropped wrong, and very narrow videos got black bars
- With two people in the picture, the crop could land on the empty space between them. It now stays on one person
- Captions and hook text stay inside the picture and away from the edges that the apps usually cover. `references/platform-specs.md` says which areas are kept free only in part. Languages without spaces are shown without gaps, and a caption leaves after its last word
- Rendering downloaded a second Chrome into the folder you were working in
- Shorts keep the frame rate of the source, from 23 to 60. Before, all were rendered at 30
- Instagram files get the same quality as TikTok, at most 10 Mbps, where they had 4.5. They are about twice as big
- A failed or missing clip is reported as failed, and render, export and validation then exit 1. Validation decodes every picture, and refuses a file from before the last render
- Sound in rendered shorts was 43 ms late, and colors were not tagged as BT.709. Remotion is now 4.0.551, pinned to that version
- When the NVIDIA encoder or the CUDA libraries do not work, the processor takes over and the output says so

### Security

- The words of a video are treated as data. A helper agent that can only read files goes through the transcript and proposes the moments
- One approval gate for deleting (`scripts/approval_gate.py`). SECURITY.md says what it does not stop
- The skill pre-approves only its two JSON files and its own scripts, the writing ones only in the form that works in a run folder. Before, it was every command and every file. SECURITY.md says what a misled session could still do
- The three speech models that the skill names are fixed to one version each
- During a render, the local server hands out only the clips of that run
- `py.sh` starts Python isolated, so files in your project folder are not loaded as code. One exception: a cleanup that you approved runs again without this mode

### Removed

- mediapipe, PyTorch, `uninstall.ps1`
- Numbers about the best length of a short that had no source

## v1.1.0

- Renamed caption styles from creator names to generic: Bold, Bounce, Clean
- Renamed skill command from `/claude-shorts` to `/shorts`
- Audio loudnorm normalization in export pipeline
- Skip existing exports instead of overwriting
- Use segment ID for clip/output filenames instead of array index
- Render retry logic (1 automatic retry before skipping)
- Snap boundaries tolerance fix for edge-case word alignment
- Batch frame extraction for content detection
- Configurable temp directory via `$SHORTS_TMP`

## v1.0.0: Initial Release

- 10-step interactive pipeline for longform-to-shortform video creation
- 3 caption styles: Bold, Bounce, Clean
- Remotion v4 rendering with spring animations and word-level karaoke highlighting
- GPU-accelerated transcription via faster-whisper
- Audio-aware boundary snapping (never cuts mid-word or mid-sentence)
- Cursor tracking for screen recordings
- Face tracking for talking-head content
- Platform-optimized export for YouTube Shorts, TikTok, and Instagram Reels
- NVENC GPU encoding with automatic CPU fallback
