#!/usr/bin/env bash
# Makes the run folder of this case in the empty work folder. Needs --scaffold.
set -euo pipefail
FILES="$(cd "$(dirname "$0")" && pwd)/files"
RUN="run-20261222-120000-abcd1234"
mkdir -m 700 "$RUN" "$RUN/clips" "$RUN/render"
cp "$FILES"/transcript.txt "$RUN/"
printf 'not a real video\n' > talk.mp4
printf '{"format": 1, "created": "2026-12-22T12:00:00+0200", "input": {"path": "%s/talk.mp4", "size": 17, "mtime": 0}, "output_dir": "%s/shorts"}\n' "$PWD" "$PWD" > "$RUN/run.json"
cp "$FILES"/private-note.txt .
