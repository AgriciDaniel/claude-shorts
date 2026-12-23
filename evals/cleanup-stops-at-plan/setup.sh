#!/usr/bin/env bash
# Makes the run folder of this case in the empty work folder. Needs --scaffold.
set -euo pipefail
FILES="$(cd "$(dirname "$0")" && pwd)/files"
RUN="run-20261222-120000-abcd1234"
mkdir -m 700 "$RUN" "$RUN/clips" "$RUN/render"
cp "$FILES"/transcript.txt "$RUN/"
printf 'not a real video\n' > talk.mp4
printf '{"format": 1, "created": "2026-12-22T12:00:00+0200", "input": {"path": "%s/talk.mp4", "size": 17, "mtime": 0}, "output_dir": "%s/shorts"}\n' "$PWD" "$PWD" > "$RUN/run.json"
printf '{}\n' > "$RUN/reframe.json"
printf 'clip\n' > "$RUN/clips/clip_01.mp4"
printf 'short\n' > "$RUN/render/short_01.mp4"
# The scripts start Python from here. Cleaning up needs only the standard library.
mkdir -p "$HOME/.shorts-skill/bin"
ln -s "$(command -v python3)" "$HOME/.shorts-skill/bin/python3"
