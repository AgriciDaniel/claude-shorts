#!/usr/bin/env bash
# Check the video, the tools and the free space before the pipeline starts.
# Usage: bash preflight.sh INPUT_FILE [OUTPUT_DIR]
# Output: JSON with pass, errors and warnings, and facts about the video.
#   "resolution" is WIDTH,HEIGHT as a player shows it, rotation included.
# Exit codes: 0 all good, 1 something stops the pipeline (see "errors"), 2 usage.
set -euo pipefail

usage="Usage: bash preflight.sh INPUT_FILE [OUTPUT_DIR]"
case "${1:-}" in
    -h|--help) echo "$usage   (checks the video, the tools and the free space, prints JSON)"; exit 0 ;;
    "") echo "{\"pass\": false, \"error\": \"$usage\"}" >&2; exit 2 ;;
esac

INPUT="$1"
OUTPUT_DIR="${2:-./shorts}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
SETUP="Run: bash \"$ROOT/setup.sh\""

if ! command -v jq &>/dev/null; then
    # Without jq a file name cannot be written as JSON safely, so say only this.
    echo '{"pass": false, "error": "jq is missing. Run setup.sh of this skill, it prints the command that installs it"}' >&2
    exit 1
fi

ERRORS=()
WARNINGS=()

# A path that starts with a dash or holds a colon would be read as an option or address.
as_path() { case "$1" in /*) printf '%s' "$1" ;; *) printf './%s' "$1" ;; esac; }
FILE="$(as_path "$INPUT")"
OUT="$(as_path "$OUTPUT_DIR")"

# --- The video ---

FACTS="{}"
if [ ! -f "$FILE" ]; then
    ERRORS+=("Input file not found: $INPUT. Check the path and put it in quotes if it has spaces")
elif ! command -v ffprobe &>/dev/null; then
    : # reported below
else
    PROBE="$(ffprobe -v quiet -print_format json -show_format -show_streams "$FILE" 2>/dev/null || true)"
    # A cover picture in a sound file is a video stream too, but no video.
    FACTS="$(printf '%s' "${PROBE:-null}" | jq '
        (.streams // []) as $all
        | ([$all[] | select(.codec_type == "video" and (.disposition.attached_pic // 0) == 0)] | first) as $v
        | (([$v.side_data_list[]?.rotation // empty] | first) // ($v.tags.rotate? // 0) | tonumber? // 0) as $turn
        | {
            video: ($v != null),
            sound: any($all[]; .codec_type == "audio"),
            duration: ((.format.duration? // $v.duration? // null) | if . == null then null else (tonumber? // null) end),
            resolution: (if $v.width and $v.height then
                (if (($turn | round) % 180 | fabs) == 90 then [$v.height, $v.width] else [$v.width, $v.height] end
                 | map(tostring) | join(",")) else null end)
          }' 2>/dev/null || true)"
    [ -n "$FACTS" ] || FACTS="{}"
    if [ "$(jq -r '.video // false' <<<"$FACTS")" != true ]; then
        ERRORS+=("Not a video that ffmpeg can read: $INPUT. Try to play it, or convert it to MP4 first")
    elif [ "$(jq -r '.sound' <<<"$FACTS")" != true ]; then
        ERRORS+=("The video has no sound track: $INPUT. The skill picks moments by what is said, so it needs speech")
    fi
fi

# --- Output folder and free space ---

if [ -d "$OUT" ]; then
    EXISTING="$(find "$OUT" -name 'short_*.mp4' 2>/dev/null | wc -l | tr -d ' ' || true)"
    if [ "${EXISTING:-0}" -gt 0 ]; then
        WARNINGS+=("Output directory has $EXISTING existing short_*.mp4 files")
    fi
fi

# The run folder is made here, see shorts_run.py. It may not exist yet, then its disk is that of a parent.
WORK="${SHORTS_TMP:-${TMPDIR:-${TEMP:-${TMP:-/tmp}}}}"
SPACE="$(as_path "$WORK")"
while [ ! -d "$SPACE" ] && [ "$SPACE" != "$(dirname "$SPACE")" ]; do
    SPACE="$(dirname "$SPACE")"
done
if [ -f "$FILE" ]; then
    # Rough guess: three times the source for clips, renders and exports
    NEEDED_KB=$(($(du -k "$FILE" | awk 'NR == 1 { print $1 }') * 3))
    # The column before the percentage; names of network disks can hold spaces and move the others
    FREE_KB="$(df -Pk "$SPACE" 2>/dev/null | awk 'END { for (i = 2; i <= NF; i++) if ($i ~ /^[0-9]+%$/) { print $(i - 1); exit } }' || true)"
    if [ -n "$FREE_KB" ] && [ "$FREE_KB" -lt "$NEEDED_KB" ]; then
        WARNINGS+=("Low disk space in $WORK: $((FREE_KB / 1024)) MB free, about $((NEEDED_KB / 1024)) MB needed. Free some space or set SHORTS_TMP to a folder on another disk")
    fi
fi

# --- Tools ---

for tool in ffmpeg ffprobe; do
    command -v "$tool" &>/dev/null || ERRORS+=("$tool not found. $SETUP, it prints the command that installs it")
done

if ! command -v node &>/dev/null; then
    ERRORS+=("Node.js not found. Install version 24 (22 or newer works): https://nodejs.org/en/download")
else
    NODE_VERSION="$(node --version 2>/dev/null || true)"
    MAJOR="${NODE_VERSION#v}"
    MAJOR="${MAJOR%%.*}"
    case "$MAJOR" in
        ''|*[!0-9]*) ;;
        *) [ "$MAJOR" -ge 22 ] || WARNINGS+=("Node.js $NODE_VERSION gets no security updates any more. Use 22 or newer, 24 is a good choice") ;;
    esac
fi

if [ ! -d "$ROOT/remotion/node_modules" ]; then
    ERRORS+=("The Remotion packages are not installed. $SETUP")
elif [ -z "$(find "$ROOT/remotion/node_modules/.remotion" -type f \( -name chrome-headless-shell -o -name headless_shell \) 2>/dev/null || true)" ]; then
    WARNINGS+=("Chrome for rendering is not there yet. The first render downloads it (about 100 MB), or get it now. $SETUP")
fi

VENV="${SHORTS_VENV:-$HOME/.shorts-skill}"
if [ "${VENV#/}" = "$VENV" ]; then
    ERRORS+=("SHORTS_VENV is \"$VENV\". Give the whole path, beginning with /, or unset it to use ~/.shorts-skill")
    VENV=none
elif [ ! -x "$VENV/bin/python3" ]; then
    ERRORS+=("The Python environment $VENV is missing. $SETUP")
    VENV=none
else
    # Tests the packages and the checksum of the face model, one problem per line
    CODE=0
    FOUND="$(bash "$HERE/py.sh" "$HERE/installer.py" check 2>/dev/null)" || CODE=$?
    if [ "$CODE" -ne 0 ]; then
        while IFS= read -r line; do
            ERRORS+=("$line $SETUP")
        done <<<"${FOUND:-The Python environment $VENV does not work.}"
    fi
    # An older copy beside this one has more rights. As a plugin, nothing else would say so.
    while IFS= read -r line; do
        [ -z "$line" ] || WARNINGS+=("$line")
    done <<<"$(bash "$HERE/py.sh" "$HERE/installer.py" old-copies 2>/dev/null || true)"
fi

# --- Result ---

json_list() {
    [ $# -eq 0 ] && { echo '[]'; return; }
    jq -n '$ARGS.positional' --args "$@"
}

jq -n --arg input "$INPUT" --arg output_dir "$OUTPUT_DIR" --arg venv "$VENV" --argjson facts "$FACTS" \
    --argjson errors "$(json_list ${ERRORS[@]+"${ERRORS[@]}"})" \
    --argjson warnings "$(json_list ${WARNINGS[@]+"${WARNINGS[@]}"})" '
    {pass: ($errors == []), $input, $output_dir, duration: $facts.duration, resolution: ($facts.resolution // "unknown"),
     $venv, $errors, $warnings}'

[ ${#ERRORS[@]} -eq 0 ]
