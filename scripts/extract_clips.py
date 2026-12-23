#!/usr/bin/env python3
"""Cut one clip per snapped segment out of the source video.

Usage:
    extract_clips.py --run RUN_DIR
    extract_clips.py --segments snapped_segments.json --input-video VIDEO --clips-dir DIR

Copies the picture and sound without encoding them again. An MP4 file then holds
some extra picture before the cut, because a copy can only begin at a key frame,
and an edit list that hides it: players and Remotion start on the exact frame.
When a copy is not possible the clip is encoded again, and the result says so.
Without --run it refuses when a file with the name of a clip is in DIR already.
Exit codes: 0 done, 1 a clip failed or refused (JSON with "error" on stderr), 2 usage.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shorts_run  # noqa: E402
from check_segments import checked, probe_video, read_json  # noqa: E402
from shorts_run import RunError  # noqa: E402

# What an MP4 file can hold and the later steps can read.
COPY_VIDEO = {"h264", "hevc", "av1", "vp9", "mpeg4"}
COPY_AUDIO = {"aac", "mp3", "opus", "flac", "alac", "ac3", "eac3"}
COPY = ["-c", "copy"]
ENCODE = ["-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]


def stands_still(video, media, start):
    """Does the cut begin while the picture stands still, with pictures left out? None, or the reason in words.

    A copy of such a part has the right length, but the still time at its start gets lost in the render,
    and the picture runs seconds ahead of the sound. The average over the whole video finds recordings
    that often stand still. One still part in a long video needs a look at the pictures around the cut.
    """
    fps = media["fps"]
    if fps and media["average_fps"] and media["average_fps"] < 0.9 * fps:
        return "the picture often stands still, with pictures left out"
    try:
        # From the key frame before the cut to 10 seconds after it.
        found = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "V:0", "-read_intervals", f"{start:.3f}%+10",
             "-show_entries", "packet=pts_time:format=start_time", "-of", "json", str(video)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        data = json.loads(found.stdout)
        first = float(data["format"].get("start_time") or 0)
        times = sorted(float(p["pts_time"]) - first for p in data["packets"] if "pts_time" in p)
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError) as exc:
        raise RunError(f"the pictures around the cut cannot be read ({type(exc).__name__})") from exc
    before = max((t for t in times if t <= start), default=start)
    after = min((t for t in times if t > start), default=start + 10)
    if after - before > 2.5 / (fps or 30):
        return f"the picture stands still for {after - before:.1f} s where this segment begins"
    return None


def encoding(media, start, end):
    """Arguments that encode a clip with an even frame rate, and that hold a picture for as long as it stands.

    Screen recorders leave pictures out while nothing moves. So reading begins at the key frame before
    the cut (-noaccurate_seek), "fps" shows the picture that stood there at the start, and "tpad" holds
    the last one until the end. H.264 needs even sizes.
    """
    length = f"{end - start:.3f}"
    picture = (f"fps={media['fps'] or 30:.6f}:start_time=0,tpad=stop_mode=clone:stop_duration={length},"
               "scale=trunc(iw/2)*2:trunc(ih/2)*2")
    return ["-vf", picture, "-af", "atrim=start=0", "-t", length, *ENCODE]


def cut(video, start, end, codecs, target, timeout):
    """Write one clip and return what ffprobe finds in it, or raise RunError with the reason."""
    try:
        # -ss before -i: only this order is exact and fast for a copy.
        where = ["-ss", f"{start:.3f}", "-to", f"{end:.3f}"] if codecs is COPY else ["-noaccurate_seek", "-ss", f"{start:.3f}"]
        result = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", *where, "-i", str(video),
             "-map", "0:V:0", "-map", "0:a:0", "-map_chapters", "-1", *codecs, str(target)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError as exc:
        raise RunError("ffmpeg is missing. Install FFmpeg, then try again") from exc
    except subprocess.TimeoutExpired as exc:
        raise RunError(f"ffmpeg did not finish within {timeout:.0f} seconds") from exc
    if result.returncode != 0:
        raise RunError((result.stderr.strip().splitlines() or ["ffmpeg stopped without a reason"])[-1][:300])
    # ffprobe follows the edit list, so this is the length that plays, not the extra picture.
    clip = probe_video(target)
    if not clip["video"] or not clip["audio"]:
        raise RunError("the clip has no sound" if clip["video"] else
                       "the clip has no picture: in the video, no new picture comes after the start of this segment")
    # The picture on its own too: a video whose picture stops early still gives a file with full sound.
    for what, length in (("clip", clip["duration"]), ("picture of the clip", clip["video_sec"] or clip["duration"])):
        if abs(length - (end - start)) > 1:
            raise RunError(f"the {what} is {length:.1f} s long instead of {end - start:.1f} s")
    return clip


def part_of(target):
    return target.with_name(target.name + ".part.mp4")


def check_targets(video, targets, own_folder):
    """Refuse before the first cut: a clip must never replace the source, or a file that is not ours."""
    for target in targets:
        for path in (target, part_of(target)):
            if shorts_run.same_file(path, video):
                raise RunError(f"{path} is the source video, or a link to it. Nothing was cut. Use another folder for the clips")
            if not own_folder and os.path.lexists(path):
                raise RunError(f"{path} is there already. Nothing was cut. Use another folder for the clips, or move that file away")


def extract(video, media, seg, target):
    """Copy, or encode again when a copy cannot work. Returns what was done."""
    start, end = seg["start"], min(seg["end"], media["duration"])
    part = part_of(target)
    # An older cut of this run must not stay under this name when the new one fails.
    target.unlink(missing_ok=True)
    done = {"id": seg["id"], "clip": str(target), "method": "copy"}
    try:
        try:
            if media["video"] not in COPY_VIDEO or media["audio"] not in COPY_AUDIO:
                raise RunError(f"{media['video']} with {media['audio']} does not fit in an MP4 file")
            if still := stands_still(video, media, start):
                raise RunError(still)
            made = cut(video, start, end, COPY, part, 300)
        except RunError as exc:
            done.update(method="encoded", reason=str(exc))
            print(f"Clip {seg['id']} is encoded again: {exc}", file=sys.stderr, flush=True)
            made = cut(video, start, end, encoding(media, start, end), part, 300 + 40 * (end - start))
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    done["duration"] = round(made["duration"], 3)
    if made["audio_sec"] and made["audio_sec"] < end - start - 1:
        done["note"] = f"the sound ends after {made['audio_sec']:.1f} s"
    elif media["video_sec"] and media["video_sec"] < end - 1:
        done["note"] = f"the picture of the video ends at {media['video_sec']:.1f} s, and its last picture stands from there on"
    return done


def main():
    shorts_run.utf8_output()
    parser = argparse.ArgumentParser(description="Cut one clip per snapped segment out of the source video.")
    parser.add_argument("--run", metavar="RUN_DIR", help="run folder; fills in all paths")
    parser.add_argument("--segments", help="snapped segments JSON (without --run)")
    parser.add_argument("--input-video", help="source video (without --run)")
    parser.add_argument("--clips-dir", help="folder for the clips (without --run)")
    args = parser.parse_args()
    explicit = (args.segments, args.input_video, args.clips_dir)
    if args.run and any(explicit):
        parser.error("--run already knows all paths. Leave out the others")
    if not args.run and not all(explicit):
        parser.error("give --run RUN_DIR, or all of --segments, --input-video and --clips-dir")

    try:
        if args.run:
            run = shorts_run.Run(args.run)
            video, segments_file, clip = run.check_input(), run.path("snapped"), run.clip
        else:
            video, segments_file = Path(args.input_video).expanduser().resolve(), args.segments
            folder = Path(args.clips_dir).expanduser().resolve()

            def clip(number):
                return folder / f"clip_{number:02d}.mp4"
        media = probe_video(video)
        if not media["video"] or not media["audio"]:
            raise RunError(f"{video} has no {'sound' if media['video'] else 'picture'}. Use a video with picture and sound")
        data = read_json(segments_file, "segments file")
        checked(data, media["duration"], complete=bool(args.run))
        if not args.run:
            folder.mkdir(parents=True, exist_ok=True)
        check_targets(video, [clip(seg["id"]) for seg in data["segments"]], own_folder=bool(args.run))

        clips, failed = [], []
        for seg in data["segments"]:
            try:
                clips.append(extract(video, media, seg, clip(seg["id"])))
            except RunError as exc:
                failed.append({"id": seg["id"], "problem": str(exc)})
        if failed:
            shorts_run.fail(f"{len(failed)} of {len(data['segments'])} clips failed. Check that the video plays at "
                            "these times and that the disk has free space, then run this again",
                            failed=failed, clips=clips)
        print(json.dumps({"action": "extract_clips", "clips": clips}, indent=2, ensure_ascii=False))
    except RunError as exc:
        shorts_run.fail(exc)
    except OSError as exc:
        shorts_run.fail(f"Cannot write the clips: {exc}. Check the folder and the free space")


if __name__ == "__main__":
    main()
