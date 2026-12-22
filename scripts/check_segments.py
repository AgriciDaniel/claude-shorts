#!/usr/bin/env python3
"""Check the segments file that Claude wrote, before anything is cut.

Usage:
    check_segments.py --run RUN_DIR
    check_segments.py --segments approved_segments.json [--duration SECONDS]

Lists every problem at once, with the segment id and what to change.
Warnings do not stop the work, but the person should hear them.
Exit codes: 0 the file is good, 1 problems (JSON with "error" on stderr), 2 usage.
"""
import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shorts_run  # noqa: E402
from shorts_run import RunError  # noqa: E402

CHOICES = {
    "style": ("bold", "bounce", "clean"),
    "platform": ("youtube", "tiktok", "instagram", "all"),
    "content_type": ("talking-head", "screen", "podcast"),
}
MIN_SEC, MAX_SEC = 3.0, 180.0
HOOK_MAX = 80
# Control characters, line breaks and marks that reverse the reading direction:
# they can hide text from the person who approves it.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
BIDI = re.compile(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")

# YouTube Help, https://support.google.com/youtube/answer/15424877 , quoted from the
# audit of 2026-12-22: "Any Short that is over one minute in duration with an active
# copyright claim of any type, including manual claims, will be blocked globally on YouTube."
YOUTUBE_OVER_A_MINUTE = ("is longer than 60 seconds. YouTube blocks a Short over one minute worldwide when it "
                         "contains music or other content that someone claims. Without such music it is fine")


def rate(text):
    """A number from a fraction such as 30000/1001, or None."""
    try:
        above, below = str(text).split("/")
        return float(above) / float(below)
    except (ValueError, ZeroDivisionError):
        return None


def probe_video(path):
    """Length in seconds, and codec and length (None when not stored) of the first picture and sound stream.

    "fps" is the rate of the recording. When pictures are left out while nothing moves, "average_fps" is lower.
    """
    # An absolute path cannot be taken for an option or a protocol.
    path = str(Path(path).resolve())
    if not Path(path).is_file():
        raise RunError(f"Video not found: {path}. Check the path")
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,codec_name,duration,avg_frame_rate,r_frame_rate:stream_disposition=attached_pic", "-of", "json", path],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        info = json.loads(result.stdout or "{}")
    except FileNotFoundError as exc:
        raise RunError("ffprobe is missing. Install FFmpeg, then try again") from exc
    except (subprocess.TimeoutExpired, ValueError) as exc:
        raise RunError(f"{path} cannot be read by ffprobe. Check that the file is complete") from exc
    if result.returncode != 0 or not info.get("streams"):
        reason = result.stderr.strip().splitlines()[-1:] or ["no picture or sound found"]
        raise RunError(f"{path} cannot be read as a video ({reason[0]}). Check that the file is complete")
    found = {"video": None, "audio": None, "video_sec": None, "audio_sec": None, "fps": None, "average_fps": None}
    for stream in info["streams"]:
        kind = stream.get("codec_type")
        cover = stream.get("disposition", {}).get("attached_pic")
        if kind in ("video", "audio") and not found[kind] and not cover:
            found[kind] = stream.get("codec_name", "unknown")
            if kind == "video":
                rates = [rate(stream.get(name)) for name in ("r_frame_rate", "avg_frame_rate")]
                found["fps"] = next((r for r in rates if r and 1 <= r <= 240), None)
                found["average_fps"] = rates[1]
            try:
                found[kind + "_sec"] = float(stream["duration"])
            except (KeyError, ValueError):
                pass
    try:
        found["duration"] = float(info["format"]["duration"])
    except (KeyError, ValueError) as exc:
        raise RunError(f"{path} does not say how long it is. Repair it with: ffmpeg -i VIDEO -c copy repaired.mkv") from exc
    return found


def read_json(path, what):
    """Read a JSON object, or say what is wrong with the file."""
    try:
        data = json.loads(Path(path).read_text("utf-8-sig"))
    except FileNotFoundError as exc:
        raise RunError(f"The {what} is missing: {path}") from exc
    except OSError as exc:
        raise RunError(f"The {what} cannot be read: {path} ({exc.strerror})") from exc
    except ValueError as exc:
        raise RunError(f"The {what} is not valid JSON: {path} ({exc}). Write it again") from exc
    if not isinstance(data, dict):
        raise RunError(f"The {what} must be a JSON object: {path}. Write it again")
    return data


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def check(data, duration=None, complete=True):
    """Return (problems, warnings), each a list of {"id", "problem"}.

    complete=False is for the old explicit command lines: style, platform and
    content type may be missing, and a segment that is too long is only a warning,
    because snap_boundaries.py shortens it at a sentence end.
    """
    problems, warnings = [], []

    def problem(ident, text):
        problems.append({"id": ident, "problem": text})

    for key, allowed in CHOICES.items():
        if (key in data or complete) and data.get(key) not in allowed:
            problem(None, f'"{key}" is {json.dumps(data.get(key), ensure_ascii=False)}. Use one of: {", ".join(allowed)}')
    segments = data.get("segments")
    if not isinstance(segments, list) or not segments:
        problem(None, '"segments" must be a list with at least one segment')
        return problems, warnings

    seen, good = set(), []
    for place, seg in enumerate(segments, 1):
        if not isinstance(seg, dict):
            problem(None, f"entry {place} of the list is not an object with id, start and end")
            continue
        ident = seg.get("id")
        if not isinstance(ident, int) or isinstance(ident, bool) or not 1 <= ident <= 99:
            problem(ident, f'entry {place} of the list needs an "id" that is a whole number from 1 to 99')
        elif ident in seen:
            problem(ident, "this id is used twice. Give every segment its own number")
        else:
            seen.add(ident)

        for key in ("hook_line1", "hook_line2"):
            line = seg.get(key)
            if line is None:
                continue
            if not isinstance(line, str):
                problem(ident, f'"{key}" must be text')
                continue
            if len(line) > HOOK_MAX:
                problem(ident, f'"{key}" has {len(line)} characters. Shorten it to {HOOK_MAX} or fewer')
            if CONTROL.search(line) or BIDI.search(line):
                problem(ident, f'"{key}" has a line break or a hidden control character. Write it as one plain line')

        start, end = seg.get("start"), seg.get("end")
        if not is_number(start) or not is_number(end):
            problem(ident, '"start" and "end" must be numbers, in seconds')
            continue
        if start < 0:
            problem(ident, f"it starts at {start} s. Use 0 or later")
        if end <= start:
            problem(ident, f"it ends at {end} s, which is not after its start at {start} s")
            continue
        # The last word can be timed a little past the end; snapping corrects that.
        if duration is not None and end > duration + 0.5:
            problem(ident, f"it ends at {end} s, but the video is {duration:.1f} s long. Use an earlier end")
        length = end - start
        if length < MIN_SEC - 0.001:
            problem(ident, f"it is {length:.1f} s long. Make it at least {MIN_SEC:.0f} s")
        if length > MAX_SEC + 0.001:
            text = f"it is {length:.1f} s long and the limit is {MAX_SEC:.0f} s"
            if complete:
                problem(ident, text + ". Choose an earlier end or make two segments")
            else:
                warnings.append({"id": ident, "problem": text + ". It will be shortened"})
        if length > 60 and data.get("platform") in ("youtube", "all"):
            warnings.append({"id": ident, "problem": f"it {YOUTUBE_OVER_A_MINUTE}"})
        good.append((start, end, ident))

    good.sort(key=lambda item: item[:2])
    for i, (start, end, ident) in enumerate(good):
        for start2, _, ident2 in good[i + 1:]:
            if start2 < end:
                warnings.append({"id": ident2, "problem": f"it overlaps with segment {ident}, so both shorts show the same part"})
    return problems, warnings


def checked(data, duration=None, complete=True):
    """Warnings of a good file. A bad file ends here, with every problem listed."""
    problems, warnings = check(data, duration, complete)
    if problems:
        shorts_run.fail(f"The segments file has {len(problems)} problem(s). Correct them all and check again", problems=problems)
    return warnings


def main():
    shorts_run.utf8_output()
    parser = argparse.ArgumentParser(description="Check the segments file before anything is cut.")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--run", metavar="RUN_DIR", help="the run folder; checks its approved_segments.json")
    where.add_argument("--segments", help="a segments file")
    parser.add_argument("--duration", type=float, help="length of the video in seconds (with --segments)")
    args = parser.parse_args()
    if args.duration is not None and (args.run or not is_number(args.duration) or args.duration <= 0):
        parser.error("--duration goes with --segments and must be more than 0")
    try:
        path, duration = args.segments, args.duration
        if args.run:
            run = shorts_run.Run(args.run)
            path, duration = run.path("approved"), probe_video(run.check_input())["duration"]
        data = read_json(path, "segments file")
        warnings = checked(data, duration)
        if duration is None:
            print("The video length is not checked. Give it with --duration", file=sys.stderr)
        print(json.dumps({"action": "check_segments", "ok": True, "segments": len(data["segments"]),
                          "warnings": warnings}, indent=2, ensure_ascii=False))
    except RunError as exc:
        shorts_run.fail(exc)


if __name__ == "__main__":
    main()
