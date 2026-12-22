#!/usr/bin/env python3
"""Move the start and end of each approved segment to a natural cut point.

    1. Starts at the beginning of a word, if possible of a sentence.
    2. Ends at the end of a sentence when one is near (3 seconds), else of a word.
    3. Leaves a little room on both sides, but never reaches into another word.
    4. Listens for silence around the cut points and cuts there.

Usage:
    snap_boundaries.py --run RUN_DIR [--no-silence]
    snap_boundaries.py --segments approved_segments.json --transcript transcript.json \\
        --input-video VIDEO --output snapped_segments.json [--no-silence]

Writes the same format with new times and a "duration" per segment. A segment
that would be longer than 180 seconds ends earlier, at a sentence end if one is
near, and gets "capped": true.
Exit codes: 0 done, 1 failed or refused (JSON with "error" on stderr), 2 usage.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shorts_run  # noqa: E402
from check_segments import MAX_SEC, check, checked, is_number, probe_video, read_json  # noqa: E402
from shorts_run import RunError  # noqa: E402
from transcribe import check_source  # noqa: E402

LEAD, PAD = 0.15, 0.3   # room before the first and after the last word, seconds
CAP_LOOK_BACK = 20.0    # how far the cap may go back for a sentence end
SCAN = 2.0              # seconds listened to on each side of a cut point
SENTENCE_END = re.compile(r"[.?!…。？！؟।][\"'”’»)\]]*$")


def load_words(data):
    """Every word as {text, start, end} in seconds, in order."""
    try:
        words = [{"text": w["word"].strip(), "start": w["start"], "end": w["end"]}
                 for seg in data.get("segments", []) for w in seg.get("words") or []]
        if not words:
            words = [{"text": c["text"].strip(), "start": c["startMs"] / 1000, "end": c["endMs"] / 1000}
                     for c in data.get("captions", [])]
    except (KeyError, TypeError, AttributeError) as exc:
        raise RunError("The transcript is damaged: a word has no text or no time. Run transcribe.py again") from exc
    if not words:
        raise RunError("The transcript has no words with times. Run transcribe.py again")
    if not all(is_number(w["start"]) and is_number(w["end"]) for w in words):
        raise RunError("The transcript is damaged: a time is not a number. Run transcribe.py again")
    return sorted(words, key=lambda w: w["start"])


def ends_sentence(word):
    return bool(SENTENCE_END.search(word["text"]))


def detect_silences(video, start, length, min_duration=0.3, noise=-35):
    """Silences between start and start + length, in the time of the whole video."""
    # -vn: the picture is not needed, and decoding it takes minutes on a long video.
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(video), "-vn",
         "-map", "0:a:0", "-af", f"silencedetect=noise={noise}dB:d={min_duration}", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20 + 2 * length)
    if result.returncode != 0:
        raise RunError((result.stderr.strip().splitlines() or ["ffmpeg stopped"])[-1])
    silences, begin = [], None
    for name, value in re.findall(r"silence_(start|end): *(-?[\d.]+)", result.stderr):
        if name == "start":
            begin = max(0.0, float(value))
        elif begin is not None:
            silences.append((start + begin, start + float(value)))
            begin = None
    if begin is not None:
        silences.append((start + begin, start + length))
    return silences


def first_word(words, wanted, window=1.5):
    """Number of the word to start with: a sentence start near the wanted time, else the nearest word."""
    near = [i for i, w in enumerate(words) if abs(w["start"] - wanted) <= window]
    sentences = [i for i in near if i == 0 or ends_sentence(words[i - 1])]
    return min(sentences or near, key=lambda i: abs(words[i]["start"] - wanted), default=None)


def last_word(words, wanted, window=3.0):
    """Number of the word to end with: the end of a sentence that is near, else the nearest word."""
    last = max((i for i, w in enumerate(words) if w["end"] <= wanted + 0.2), default=None)
    if last is None:
        return None
    for i in range(last, len(words)):
        if i > last and words[i]["end"] > wanted + window:
            break
        if ends_sentence(words[i]):
            return i
    near = [i for i, w in enumerate(words) if abs(w["end"] - wanted) <= 1.0]
    return min(near, key=lambda i: abs(words[i]["end"] - wanted), default=None)


def start_before(words, i, silences):
    """A cut between the word before and word i, in the silence if there is one."""
    word = words[i]["start"]
    floor = max((w["end"] for w in words[:i]), default=0.0)
    cut = word - LEAD
    quiet = [s for s in silences if s[0] < word and s[1] > max(floor, word - 1.0)]
    if quiet:
        cut = max(sum(quiet[-1]) / 2, quiet[-1][1] - LEAD)
    return max(0.0, min(word, max(floor, cut)))


def end_after(words, i, silences, duration):
    """A cut between word i and the word after it, in the silence if there is one."""
    word = words[i]["end"]
    ceiling = words[i + 1]["start"] if i + 1 < len(words) else duration
    cut = word + PAD
    quiet = [s for s in silences if s[1] > word and s[0] < min(ceiling, word + 1.0)]
    if quiet:
        cut = min(sum(quiet[0]) / 2, quiet[0][0] + PAD)
    return min(duration, max(word, min(ceiling, cut)))


def snap_segment(words, silences, seg, duration):
    """Return (start, end, capped) for one segment."""
    chosen_start, chosen_end = seg["start"], min(seg["end"], duration)
    # A segment that the person chose to be short stays short.
    minimum = 5.0 if seg["end"] - seg["start"] >= 5.0 else 3.0

    first, last = first_word(words, chosen_start), last_word(words, chosen_end)
    start = round(chosen_start if first is None else start_before(words, first, silences), 3)
    if last is None or words[last]["end"] <= start:
        last, end = None, chosen_end
    else:
        end = end_after(words, last, silences, duration)

    if end - start < minimum:
        later = next((i for i, w in enumerate(words) if w["end"] >= start + minimum), None)
        if later is None or words[later]["start"] >= start + minimum:
            end = min(duration, start + minimum)
        else:
            end = end_after(words, later, silences, duration)
        if end - start < minimum:   # the video ends here, so begin earlier
            earlier = max((i for i, w in enumerate(words) if w["start"] <= end - minimum), default=None)
            start = round(max(0.0, end - minimum) if earlier is None else start_before(words, earlier, silences), 3)

    capped = end - start > MAX_SEC
    if capped:
        limit = start + MAX_SEC
        fits = [i for i, w in enumerate(words) if start + minimum <= w["end"] <= limit]
        sentences = [i for i in fits if ends_sentence(words[i]) and words[i]["end"] >= limit - CAP_LOOK_BACK]
        end = min(limit, end_after(words, (sentences or fits)[-1], silences, duration)) if fits else limit
    return start, round(end, 3), capped


def scan_around(video, words, segments, duration):
    """Silences around the cut points only, and how that went."""
    silences = set()
    try:
        for seg in segments:
            for point in snap_segment(words, [], seg, duration)[:2]:
                begin = max(0.0, point - SCAN)
                silences.update(detect_silences(video, begin, min(duration, point + SCAN) - begin))
    except subprocess.TimeoutExpired:
        return [], "failed: ffmpeg took too long. The cuts follow the word times instead"
    except (RunError, OSError) as exc:
        return [], f"failed: {str(exc)[:200]}. The cuts follow the word times instead"
    return sorted(silences), "ok"


def main():
    shorts_run.utf8_output()
    parser = argparse.ArgumentParser(description="Move the start and end of each segment to a natural cut point.")
    parser.add_argument("--run", metavar="RUN_DIR", help="run folder; fills in all paths")
    parser.add_argument("--segments", help="approved segments JSON (without --run)")
    parser.add_argument("--transcript", help="transcript JSON (without --run)")
    parser.add_argument("--input-video", help="source video (without --run)")
    parser.add_argument("--output", help="JSON file to write (without --run)")
    parser.add_argument("--no-silence", action="store_true", help="use the word times only, do not listen for silence")
    args = parser.parse_args()
    explicit = (args.segments, args.transcript, args.input_video, args.output)
    if args.run and any(explicit):
        parser.error("--run already knows all paths. Leave out the others")
    if not args.run and not all(explicit):
        parser.error("give --run RUN_DIR, or all of --segments, --transcript, --input-video and --output")

    try:
        if args.run:
            run = shorts_run.Run(args.run)
            video = run.check_input()
            segments_file, transcript, output = (run.path(n) for n in ("approved", "transcript", "snapped"))
        else:
            segments_file, transcript = args.segments, args.transcript
            video = Path(args.input_video).expanduser().resolve()
            output = shorts_run.claim_output(args.output, "snap_boundaries.py", [segments_file, transcript, video])
        duration = probe_video(video)["duration"]
        data = read_json(segments_file, "segments file")
        warnings = checked(data, duration, complete=bool(args.run))
        spoken = read_json(transcript, "transcript")
        if args.run:
            check_source(spoken, run)
        words = load_words(spoken)

        silences, scan = [], "skipped"
        if not args.no_silence:
            silences, scan = scan_around(video, words, data["segments"], duration)

        adjustments = []
        for seg in data["segments"]:
            old_start, old_end = seg["start"], seg["end"]
            start, end, capped = snap_segment(words, silences, seg, duration)
            seg.pop("capped", None)
            seg.update(start=start, end=end, duration=round(end - start, 3))
            change = {
                "id": seg["id"],
                "old": f"{old_start:.1f}-{old_end:.1f}",
                "new": f"{start:.3f}-{end:.3f}",
                "delta_start": f"{(start - old_start) * 1000:+.0f}ms",
                "delta_end": f"{(end - old_end) * 1000:+.0f}ms",
            }
            if capped:
                seg["capped"] = True
                change.update(capped=True, dropped_sec=round(max(0.0, old_end - end), 1))
            adjustments.append(change)

        # Snapping can push a segment over a minute or into its neighbour.
        warnings += [w for w in check(data, None, complete=False)[1] if w not in warnings]
        output.parent.mkdir(parents=True, exist_ok=True)
        shorts_run.save_result(output, "snap_boundaries.py", data)
        print(json.dumps({
            "action": "snap_boundaries",
            "output": str(output),
            "segments_processed": len(adjustments),
            "silence_scan": scan,
            "silences_detected": len(silences),
            "word_count": len(words),
            "warnings": warnings,
            "adjustments": adjustments,
        }, indent=2, ensure_ascii=False))
    except RunError as exc:
        shorts_run.fail(exc)
    except OSError as exc:
        shorts_run.fail(f"Cannot write the segments: {exc}. Check the folder and the free space")


if __name__ == "__main__":
    main()
