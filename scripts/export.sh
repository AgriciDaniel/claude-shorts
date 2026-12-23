#!/usr/bin/env bash
# Encode the rendered shorts for each platform.
# Usage: bash export.sh --run RUN_DIR [--platform youtube|tiktok|instagram|all]
#        bash export.sh --input-dir DIR [--platform P] [--output-dir DIR]
#
# Result as JSON on stdout, progress and errors on stderr.
# Exit codes: 0 every file was written, 1 something failed, 2 usage.
# Runs with bash 3.2 and the BSD tools of macOS: no mapfile, no empty arrays.
set -euo pipefail
export LC_ALL=C  # some systems write 1,5 for 1.5, which breaks every calculation

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

help() {
    cat <<'TEXT'
Usage: bash export.sh --run RUN_DIR [--platform PLATFORM] [--output-dir DIR]
       bash export.sh --input-dir DIR [--platform PLATFORM] [--output-dir DIR]

  --run DIR         run folder; exports the segments that snapped_segments.json names
  --input-dir DIR   folder with short_*.mp4, when there is no run folder
  --platform NAME   youtube, tiktok, instagram or all (default: the run's choice, else all)
  --output-dir DIR  where the files go (default: the run's choice, else ./shorts)
  --force           accepted for old command lines; it changes nothing

A file with the same name is never overwritten. It is kept next to the new one
as short_01_tt.older-DATE-TIME.mp4.
TEXT
}
say() { printf '%s\n' "$*" >&2; }
die() { jq -cn --arg error "$2" '{error: $error}' >&2; exit "$1"; }
# A path that starts with a dash or holds a colon would be read as an option or address.
as_path() { case "$1" in /*) printf '%s' "$1" ;; *) printf './%s' "$1" ;; esac; }
last_lines() { printf '%s\n' "$1" | tail -n 4 | sed 's/^/  ffmpeg: /' >&2; }

for tool in jq ffmpeg ffprobe; do
    command -v "$tool" >/dev/null 2>&1 || {
        case " $* " in *" --help "*) help; exit 0 ;; esac
        echo "{\"error\":\"$tool is missing. Install it, then run this again.\"}" >&2
        exit 1
    }
done

RUN="" INPUT_DIR="" OUTPUT_DIR="" PLATFORM=""
while [ $# -gt 0 ]; do
    case "$1" in
        --help|-h) help; exit 0 ;;
        --force) say "--force is no longer needed: every file is made again and older files are kept."; shift; continue ;;
        --run|--input-dir|--platform|--output-dir) ;;
        *) die 2 "Unknown option: $1. See: export.sh --help" ;;
    esac
    [ $# -ge 2 ] && [ -n "$2" ] || die 2 "$1 needs a value. See: export.sh --help"
    case "$1" in
        --run) RUN="$2" ;;
        --input-dir) INPUT_DIR="$2" ;;
        --platform) PLATFORM="$2" ;;
        --output-dir) OUTPUT_DIR="$2" ;;
    esac
    shift 2
done
[ -n "$RUN$INPUT_DIR" ] || die 2 "Name the run folder with --run or the renders with --input-dir. See: export.sh --help"
[ -z "$RUN" ] || [ -z "$INPUT_DIR" ] || die 2 "Use --run or --input-dir, not both."

# NAMES holds one render per line, without the folder and .mp4.
if [ -n "$RUN" ]; then
    PATHS=$(bash "$HERE/py.sh" "$HERE/shorts_run.py" show "$(as_path "$RUN")") || exit 1
    INPUT_DIR=$(jq -r .render <<<"$PATHS")
    SEGMENTS=$(jq -r .snapped <<<"$PATHS")
    [ -n "$OUTPUT_DIR" ] || OUTPUT_DIR=$(jq -r .output_dir <<<"$PATHS")
    [ -f "$SEGMENTS" ] || die 1 "$SEGMENTS is missing. Run snap_boundaries.py for this run first."
    NAMES=$(jq -er '.segments | if length > 0 and all(.[]; .id | type == "number" and . >= 0 and . == floor)
        and (map(.id) | unique | length) == length
        then .[] | .id | if . < 10 then "short_0\(.)" else "short_\(.)" end else error("ids") end' "$SEGMENTS" 2>/dev/null) ||
        die 1 "$SEGMENTS has no segments, or their ids are not different whole numbers. Run snap_boundaries.py again."
    [ -n "$PLATFORM" ] || PLATFORM=$(jq -r '.platform // "all"' "$SEGMENTS")
fi

case "${PLATFORM:=all}" in
    all) PLATFORMS="youtube tiktok instagram" ;;
    youtube|tiktok|instagram) PLATFORMS="$PLATFORM" ;;
    *) die 2 "Unknown platform: $PLATFORM. Use youtube, tiktok, instagram or all." ;;
esac

INPUT_DIR=$(as_path "$INPUT_DIR")
[ -d "$INPUT_DIR" ] || die 1 "Folder with the renders not found: $INPUT_DIR. Render first, or check the path."
OUTPUT_DIR=$(as_path "${OUTPUT_DIR:-shorts}")

if [ -z "$RUN" ]; then
    NAMES=""
    for file in "$INPUT_DIR"/short_*.mp4; do
        [ -f "$file" ] || continue
        case "$file" in *.older-*.mp4|*.part.mp4) continue ;; esac
        # Renders and exports in one folder: do not export an export.
        if [ "$INPUT_DIR" -ef "$OUTPUT_DIR" ]; then
            case "$file" in *_yt.mp4|*_tt.mp4|*_ig.mp4) continue ;; esac
        fi
        file="${file##*/}"
        NAMES="$NAMES${file%.mp4}"$'\n'
    done
    NAMES="${NAMES%$'\n'}"
    [ -n "$NAMES" ] || die 1 "No short_*.mp4 files in $INPUT_DIR. Render the shorts first."
fi

mkdir -p "$OUTPUT_DIR" 2>/dev/null || die 1 "Cannot make the output folder $OUTPUT_DIR. Choose another one with --output-dir."
INPUT_DIR=$(cd "$INPUT_DIR" && pwd)
OUTPUT_DIR=$(cd "$OUTPUT_DIR" && pwd)
[ -w "$OUTPUT_DIR" ] || die 1 "Cannot write to $OUTPUT_DIR. Choose another folder with --output-dir."

# A listed encoder says nothing about the GPU, so encode a few frames with it.
# The list goes into a variable first: with pipefail, "ffmpeg | grep -q" fails on a match.
NVENC=false
ENCODERS=$(ffmpeg -hide_banner -encoders 2>/dev/null </dev/null || true)
case "$ENCODERS" in *h264_nvenc*)
    if errors=$(ffmpeg -hide_banner -nostdin -v error -f lavfi -i color=black:size=256x256:rate=30:duration=0.2 \
        -c:v h264_nvenc -f null - 2>&1 >/dev/null </dev/null); then
        NVENC=true
    else
        say "The NVIDIA encoder does not work here, so the CPU encodes:"
        last_lines "$errors"
    fi ;;
esac

# encode PLATFORM ENCODER INPUT OUTPUT. Prints only ffmpeg's errors.
# Level 4.2 allows 1080x1920 up to 64 frames per second (522240 macroblocks / 8160).
# Instagram takes 25 Mbps, so it gets the same quality as TikTok:
# https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media
encode() {
    local codec rate audio
    case "$2" in
        h264_nvenc) codec=(-c:v h264_nvenc -preset p5 -tune hq -rc vbr) ;;
        *) codec=(-c:v libx264 -preset slow) ;;
    esac
    case "$1:$2" in
        youtube:*) rate=(-b:v 12M -maxrate 14M -bufsize 24M) ;;
        *:h264_nvenc) rate=(-cq 18 -maxrate 10M -bufsize 20M) ;;
        *) rate=(-crf 18 -maxrate 10M -bufsize 20M) ;;
    esac
    # -ar is needed: loudnorm raises the sample rate to 192 kHz inside.
    case "$1" in
        youtube) audio=(-b:a 192k -ar 48000) ;;
        *) audio=(-b:a 128k -ar 44100) ;;
    esac
    # -n: never write into a file, or through a link, that is there already.
    ffmpeg -hide_banner -nostdin -v error -n -i "$3" \
        "${codec[@]}" "${rate[@]}" -profile:v high -level 4.2 -pix_fmt yuv420p \
        -af loudnorm=I=-14:TP=-1:LRA=11 -c:a aac "${audio[@]}" \
        -movflags +faststart "$4" 2>&1 >/dev/null </dev/null
}

probe() { ffprobe -v error -show_entries stream=codec_name:format=duration,size -of json "$1" 2>/dev/null </dev/null || echo '{}'; }

# attempt PLATFORM ENCODER INPUT: encode to $PART and check it. Sets REASON or INFO.
attempt() {
    local errors
    rm -f "$PART"
    if ! errors=$(encode "$1" "$2" "$3" "$PART"); then
        REASON=$(printf '%s\n' "$errors" | tail -n 1)
        REASON="ffmpeg failed: ${REASON:-no message}"
        last_lines "$errors"
        return 1
    fi
    INFO=$(probe "$PART")
    REASON=$(jq -rn --argjson made "$INFO" --argjson render "$(probe "$3")" '
        def seconds: .format.duration // "0" | tonumber;
        if any($made.streams[]?; .codec_name == "h264") | not then "the new file has no H.264 video"
        elif (($made | seconds) - ($render | seconds) | fabs) > 1 then
            "the new file lasts \($made | seconds) s, but the render \($render | seconds) s"
        else "" end')
    [ -z "$REASON" ] || { say "  $REASON"; return 1; }
}

# Give the file $1 its final name $2. An older file keeps its place under a new name.
publish() {
    OLDER=""
    if [ -e "$2" ] || [ -L "$2" ]; then
        local stem count=2
        stem="${2%.mp4}.older-$(date +%Y%m%d-%H%M%S)"
        OLDER="$stem.mp4"
        while [ -e "$OLDER" ] || [ -L "$OLDER" ]; do
            OLDER="$stem-$count.mp4"
            count=$((count + 1))
        done
        mv "$2" "$OLDER" || return 1
    fi
    mv "$1" "$2" && return 0
    [ -z "$OLDER" ] || mv "$OLDER" "$2"
    return 1
}

PART=""
trap '[ -z "$PART" ] || rm -f "$PART"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

FILES="" FAILURES=""
fail_file() {
    say "Failed: $1 for $2: $3"
    FAILURES="$FAILURES$(jq -cn --arg file "$1" --arg platform "$2" --arg reason "$3" '$ARGS.named')"$'\n'
}

SHORTS=0
# Not a pipe: the counts must survive the loop.
while IFS= read -r name; do
    input="$INPUT_DIR/$name.mp4"
    complete=true
    for platform in $PLATFORMS; do
        case "$platform" in youtube) suffix=yt ;; tiktok) suffix=tt ;; instagram) suffix=ig ;; esac
        target="$OUTPUT_DIR/${name}_$suffix.mp4"
        if [ ! -f "$input" ]; then
            fail_file "$target" "$platform" "$input was not rendered. Run render.mjs again, then this script."
            complete=false
            continue
        fi
        say "Encoding ${target##*/}"
        PART="$OUTPUT_DIR/${name}_$suffix.$$.part.mp4"
        encoder=libx264
        [ "$NVENC" = false ] || encoder=h264_nvenc
        if ! attempt "$platform" "$encoder" "$input"; then
            if [ "$encoder" = h264_nvenc ]; then
                say "The NVIDIA encoder failed for ${target##*/}, so the CPU encodes it."
                encoder=libx264
                attempt "$platform" "$encoder" "$input" || encoder=""
            else
                encoder=""
            fi
        fi
        if [ -n "$encoder" ] && ! publish "$PART" "$target"; then
            REASON="could not give the new file its name in $OUTPUT_DIR. Check the free space and the rights of that folder."
            encoder=""
        fi
        if [ -z "$encoder" ]; then
            rm -f "$PART"
            fail_file "$target" "$platform" "$REASON"
            complete=false
            continue
        fi
        [ -z "$OLDER" ] || say "Kept the older file as ${OLDER##*/}"
        FILES="$FILES$(jq -c --arg file "$target" --arg platform "$platform" --arg encoder "$encoder" --arg older "$OLDER" '{
            $file, $platform, duration: "\(.format.duration | tonumber | round)s",
            size_mb: (.format.size | tonumber / 10485.76 | round / 100), $encoder
        } + if $older == "" then {} else {older_file_kept: $older} end' <<<"$INFO")"$'\n'
    done
    [ "$complete" = false ] || SHORTS=$((SHORTS + 1))
done <<<"$NAMES"

jq -n --arg platform "$PLATFORM" --argjson nvenc "$NVENC" --argjson shorts "$SHORTS" --arg output "$OUTPUT_DIR" \
    --argjson files "$(printf '%s' "$FILES" | jq -cs .)" --argjson failures "$(printf '%s' "$FAILURES" | jq -cs .)" '{
    action: "export", $platform, $nvenc, shorts_exported: $shorts, files_written: ($files | length),
    failed: ($failures | length), output_dir: $output, $files, $failures
}'
[ -z "$FAILURES" ] || die 1 "Some files were not exported. The result lists them under failures, each with its reason."
