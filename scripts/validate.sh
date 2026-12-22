#!/usr/bin/env bash
# Check the exported shorts before they are handed over.
# Usage: bash validate.sh --run RUN_DIR [--platform P]
#        bash validate.sh --output-dir DIR [--platform P]
#
# Result as JSON on stdout, errors on stderr.
# Exit codes: 0 every file passes, 1 a file fails or is missing, 2 usage.
# Runs with bash 3.2 and the BSD tools of macOS: no mapfile, no empty arrays.
set -euo pipefail
export LC_ALL=C  # some systems write 1,5 for 1.5, which breaks every calculation

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

help() {
    cat <<'TEXT'
Usage: bash validate.sh --run RUN_DIR [--platform PLATFORM] [--output-dir DIR]
       bash validate.sh --output-dir DIR [--platform PLATFORM]

  --run DIR         check exactly the files that the export of this run should have made;
                    a file from before the last render does not count
  --output-dir DIR  check every short_*.mp4 in this folder, but not kept older files
  --platform NAME   youtube, tiktok, instagram or all (default: the run's choice, else all);
                    name it when export.sh got another platform than the run

In the result, "issues" make a file fail. "warnings" do not. "not_checked" names a
check that could not run, so look at that point yourself.
TEXT
}
say() { printf '%s\n' "$*" >&2; }
die() { jq -cn --arg error "$2" '{pass: false, error: $error}' >&2; exit "$1"; }
# A path that starts with a dash or holds a colon would be read as an option or address.
as_path() { case "$1" in /*) printf '%s' "$1" ;; *) printf './%s' "$1" ;; esac; }

for tool in jq ffmpeg ffprobe; do
    command -v "$tool" >/dev/null 2>&1 || {
        case " $* " in *" --help "*) help; exit 0 ;; esac
        echo "{\"pass\":false,\"error\":\"$tool is missing. Install it, then run this again.\"}" >&2
        exit 1
    }
done

RUN="" OUTPUT_DIR="" PLATFORM=""
while [ $# -gt 0 ]; do
    case "$1" in
        --help|-h) help; exit 0 ;;
        --run|--platform|--output-dir) ;;
        *) die 2 "Unknown option: $1. See: validate.sh --help" ;;
    esac
    [ $# -ge 2 ] && [ -n "$2" ] || die 2 "$1 needs a value. See: validate.sh --help"
    case "$1" in
        --run) RUN="$2" ;;
        --platform) PLATFORM="$2" ;;
        --output-dir) OUTPUT_DIR="$2" ;;
    esac
    shift 2
done
[ -n "$RUN$OUTPUT_DIR" ] || die 2 "Name the run folder with --run or the exports with --output-dir. See: validate.sh --help"

if [ -n "$RUN" ]; then
    PATHS=$(bash "$HERE/py.sh" "$HERE/shorts_run.py" show "$(as_path "$RUN")") || exit 1
    SEGMENTS=$(jq -r .snapped <<<"$PATHS")
    RENDERS=$(jq -r .render <<<"$PATHS")
    [ -n "$OUTPUT_DIR" ] || OUTPUT_DIR=$(jq -r .output_dir <<<"$PATHS")
    [ -f "$SEGMENTS" ] || die 1 "$SEGMENTS is missing. Run snap_boundaries.py for this run first."
    [ -n "$PLATFORM" ] || PLATFORM=$(jq -r '.platform // "all"' "$SEGMENTS")
fi

case "${PLATFORM:=all}" in
    all) SUFFIXES="yt tt ig" ;;
    youtube) SUFFIXES=yt ;;
    tiktok) SUFFIXES=tt ;;
    instagram) SUFFIXES=ig ;;
    *) die 2 "Unknown platform: $PLATFORM. Use youtube, tiktok, instagram or all." ;;
esac

OUTPUT_DIR=$(as_path "$OUTPUT_DIR")
[ -d "$OUTPUT_DIR" ] || die 1 "Folder with the exports not found: $OUTPUT_DIR. Run export.sh first, or check the path."

# WANTED holds one file per line: the expected seconds (or null), a space, the name.
WANTED=""
if [ -n "$RUN" ]; then
    WANTED=$(jq -er --arg suffixes "$SUFFIXES" '.segments | if length > 0 and all(.[]; .id | type == "number") then
        .[] | (.duration // (.end - .start)) as $seconds
        | (if .id < 10 then "0\(.id)" else "\(.id)" end) as $id
        | ($suffixes | split(" "))[] | "\($seconds) short_\($id)_\(.).mp4" else error("ids") end' "$SEGMENTS" 2>/dev/null) ||
        die 1 "$SEGMENTS has no usable segments. Run snap_boundaries.py again."
else
    for file in "$OUTPUT_DIR"/short_*.mp4; do
        [ -f "$file" ] || continue
        case "$file" in *.older-*.mp4|*.part.mp4) continue ;; esac
        [ "$PLATFORM" = all ] || case "$file" in *_"$SUFFIXES".mp4) ;; *) continue ;; esac
        WANTED="${WANTED}null ${file##*/}"$'\n'
    done
    WANTED="${WANTED%$'\n'}"
    [ -n "$WANTED" ] || die 1 "No exported short_*.mp4 files in $OUTPUT_DIR. Run export.sh first."
fi

# Prints the mean volume in dB, or nothing when it could not be measured.
mean_volume() {
    local text
    text=$(ffmpeg -hide_banner -nostdin -i "$1" -vn -af volumedetect -f null - 2>&1 </dev/null) || return 0
    printf '%s\n' "$text" | sed -n 's/.*mean_volume: \(.*\) dB.*/\1/p' | tail -n 1
}

# Decodes every picture. Prints the first error, or nothing when the whole picture plays.
picture_error() {
    local text code=0
    text=$(ffmpeg -hide_banner -nostdin -v error -xerror -i "$1" -map 0:V:0 -f null - 2>&1 </dev/null) || code=$?
    [ "$code" -eq 0 ] && [ -z "$text" ] && return 0
    text=$(printf '%s\n' "$text" | head -n 1 | cut -c 1-200)
    printf '%s' "${text:-ffmpeg stopped with code $code}"
}

RESULTS=""
while IFS=' ' read -r expected name; do
    file="$OUTPUT_DIR/$name"
    # Size limits of the platforms, opened 2026-12-22. GB and MB are counted in
    # thousands, the smaller reading.
    #   YouTube 256 GB    https://support.google.com/youtube/answer/71673
    #   TikTok 4 GB       https://developers.tiktok.com/doc/content-posting-api-media-requirements
    #   Instagram 300 MB  https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media
    # The last two also ask for 23 to 60 frames per second. YouTube names no limit.
    case "$name" in
        *_yt.mp4) platform=youtube; limit=256000000000 ;;
        *_tt.mp4) platform=tiktok; limit=4000000000 ;;
        *_ig.mp4) platform=instagram; limit=300000000 ;;
        *) platform=unknown; limit=null ;;
    esac

    problem="" info='{}' volume="" broken=""
    if [ ! -f "$file" ]; then
        problem="File is missing. Run export.sh for this run"
    elif ! info=$(ffprobe -v error -show_entries \
        stream=codec_type,codec_name,width,height,avg_frame_rate:format=duration,size -of json "$file" 2>/dev/null </dev/null); then
        problem="File is not playable or corrupt"
        info='{}'
    elif [ -n "$RUN" ] && [ ! -f "$RENDERS/${name%_*}.mp4" ]; then
        problem="This is an older file: the segment was not rendered in this run. Render it, then run export.sh"
    elif [ -n "$RUN" ] && [ "$RENDERS/${name%_*}.mp4" -nt "$file" ]; then
        problem="This file is older than the render of this run. Run export.sh again"
    else
        if jq -e 'any(.streams[]?; .codec_type == "audio")' <<<"$info" >/dev/null; then
            volume=$(mean_volume "$file")
        fi
        broken=$(picture_error "$file")
    fi

    RESULTS="$RESULTS$(jq -c --arg file "$name" --arg platform "$platform" --arg problem "$problem" \
        --arg volume "$volume" --arg broken "$broken" --argjson limit "$limit" --argjson expected "$expected" '
        def number: try tonumber catch null;
        ([.streams[]? | select(.codec_type == "video")][0] // {}) as $video
        | any(.streams[]?; .codec_type == "audio") as $sound
        | (.format.duration | number) as $seconds
        | (.format.size | number) as $size
        | ($video.avg_frame_rate // "0/0" | split("/") | map(number)
            | if .[1] == 0 then null else .[0] / .[1] * 1000 | round / 1000 end) as $fps
        | (if $volume == "-inf" then -999 else ($volume | number) end) as $db
        | ($fps != null and ($fps < 22.97 or $fps > 60.05)) as $odd_fps
        | "Frame rate is \($fps), outside 23 to 60" as $fps_text
        | [if $problem != "" then $problem else
            (if $video.width != 1080 or $video.height != 1920 then
                "Resolution is \($video.width // 0)x\($video.height // 0), expected 1080x1920" else empty end),
            (if $broken != "" then "The picture cannot be played to its end: \($broken)" else empty end),
            (if $sound | not then "No audio track found" else empty end),
            (if $db != null and $db <= -60 then "Audio appears silent (mean volume: \($volume) dB)" else empty end),
            (if $seconds == null then "Duration cannot be read"
             elif $seconds < 2.5 or $seconds > 180.5 then "Duration \($seconds * 10 | round / 10)s is outside 3-180s range"
             elif $expected != null and ($seconds - $expected | fabs) > 1 then
                "Duration is \($seconds * 10 | round / 10)s, but the segment lasts \($expected)s" else empty end),
            (if $limit != null and ($size // 0) > $limit then
                "File size \($size / 1000000 | round) MB exceeds the \($platform) limit of \($limit / 1000000) MB" else empty end),
            (if $video.codec_name != "h264" then "Video codec is \($video.codec_name // "missing"), expected h264" else empty end),
            (if $odd_fps and ($platform == "tiktok" or $platform == "instagram") then $fps_text else empty end)
          end] as $issues
        | {$file, $platform, pass: ($issues == []), duration: "\($seconds // 0 | round)s",
           size_mb: ($size // 0 | . / 10485.76 | round / 100), $fps, $issues,
           warnings: [if $odd_fps and ($platform == "youtube" or $platform == "unknown") then $fps_text else empty end],
           not_checked: [if $problem != "" then empty else
               (if $sound and $db == null then "volume" else empty end),
               (if $fps == null then "frame_rate" else empty end) end]}' <<<"$info")"$'\n'
done <<<"$WANTED"

REPORT=$(printf '%s' "$RESULTS" | jq -s '{
    action: "validate", pass: all(.[]; .pass), total: length, passed: (map(select(.pass)) | length),
    failed: (map(select(.pass | not)) | length), not_checked: (map(select(.not_checked != [])) | length), files: .
}')
printf '%s\n' "$REPORT"
jq -r '.files[] | select(.not_checked != []) | "Not checked in \(.file): \(.not_checked | join(", ")). Look at this yourself."' <<<"$REPORT" >&2
jq -e .pass <<<"$REPORT" >/dev/null || die 1 "Some files did not pass. The result lists the issues of each file."
