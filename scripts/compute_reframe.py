#!/usr/bin/env python3
"""Compute the 9:16 crop for each clip.

What it does per content type:
- talking-head, podcast: finds faces in a few frames and sets one fixed crop per
  clip. When people sit too far apart for one crop, it stays on the person seen
  most often (then the one with the biggest face), never on the gap between them.
  It does not know who is speaking and does not follow anyone during the clip.
- screen: moderate zoom that pans after the mouse cursor, or stays in the middle.

Usage:
    compute_reframe.py --run RUN_DIR --content-type podcast
    compute_reframe.py --clips-dir CLIPS_DIR --content-type screen --output reframe.json

With --run only the clips named in snapped_segments.json are read. With
--clips-dir every clip_*.mp4 in the folder is.

Output (reframe.json):
{
    "clips": {
        "clip_01.mp4": {
            "strategy": "face-fixed",
            "source_resolution": "3840x2160",      as a viewer sees it, after rotation
            "source_fps": 29.97002997002997,
            "crop": {"x": 800, "y": 0, "w": 1215, "h": 2160},
            "output_resolution": "1080x1920",
            "faces_seen": 2,                       places where a face was seen
            "followed": "left"                     left, middle, right, only place, or nobody
        }
    }
}
Screen clips with a moving cursor have "crop_keyframes": [{"t": 0.0, "x": 800}, ...].

Exit codes: 0 done, 1 failed (JSON with "error" on stderr), 2 usage.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from statistics import fmean

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shorts_run  # noqa: E402
from face_detector import DetectorError, FaceFinder, probe, sample_frames  # noqa: E402


def find_faces(clip_path, duration, finder, num_samples=9):
    """Positions of the main faces in evenly spaced frames, as fractions of the frame."""
    found, second = [], None
    for second, frame in sample_frames(clip_path, duration, num_samples):
        faces = finder.find(frame)
        for face in faces:
            size = face["w"] * face["h"]
            # Someone in the background, or a photo on a slide, is not a person to stay on.
            if size * 3 >= faces[0]["w"] * faces[0]["h"]:
                found.append({
                    "t": round(second, 2),
                    "x_center": round(face["x"] + face["w"] / 2, 4),
                    "y_center": round(face["y"] + face["h"] / 2, 4),
                    "size": round(size, 5),
                })
    if second is None:
        raise DetectorError(f"No picture could be read from {clip_path}. Cut the clip again, then try again")
    return found


def choose_person(faces, crop_share):
    """Split faces into places more than half a crop apart, and pick one place.

    crop_share is the crop's width as a fraction of the frame's width.
    Returns (faces of the chosen place, number of places, which one).
    """
    places = []
    for face in sorted(faces, key=lambda f: f["x_center"]):
        if places and face["x_center"] - places[-1][-1]["x_center"] <= crop_share / 2:
            places[-1].append(face)
        else:
            places.append([face])
    if not places:
        return [], 0, "nobody"
    best = max(places, key=lambda p: (len({f["t"] for f in p}), fmean(f["size"] for f in p)))
    if len(places) == 1:
        side = "only place"
    else:
        side = "left" if best is places[0] else "right" if best is places[-1] else "middle"
    return sorted(best, key=lambda f: f["t"]), len(places), side


def detect_cursor_positions(clip_path, src_w, src_h, duration, sample_interval=0.5):
    """Detect mouse cursor positions via frame differencing.

    Compares consecutive frames to find small changed regions (cursor movement).
    Returns list of {t, x_norm, y_norm} positions.
    """
    import cv2

    if duration < sample_interval * 2:
        return []

    # The folder removes itself, also when the script is interrupted or a frame is unreadable.
    with tempfile.TemporaryDirectory(prefix="shorts-cursor-") as tmpdir:
        # Extract all sample frames in a single FFmpeg call (much faster than per-frame seeks)
        fps_rate = 1.0 / sample_interval
        try:
            done = subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(Path(clip_path).resolve()),
                 "-vf", f"fps={fps_rate}", "-q:v", "2", str(Path(tmpdir) / "f_%04d.jpg")],
                capture_output=True, stdin=subprocess.DEVNULL, timeout=120 + duration * 10,
            )
        except FileNotFoundError as exc:
            raise DetectorError("ffmpeg is not installed. Install FFmpeg, then try again") from exc
        except subprocess.TimeoutExpired as exc:
            raise DetectorError(f"Reading {clip_path} took too long. Try again with --no-cursor-track") from exc
        if done.returncode:
            raise DetectorError(f"FFmpeg cannot read {clip_path}. Cut the clip again, then try again")

        # FFmpeg numbers the frames from 0001
        frames = []
        for i, frame_path in enumerate(sorted(Path(tmpdir).glob("f_*.jpg"))):
            ts = i * sample_interval
            if ts >= duration:
                break
            frames.append((ts, cv2.imread(str(frame_path), cv2.IMREAD_GRAYSCALE)))

    if len(frames) < 2:
        return []

    cursor_positions = []
    last_known_x = 0.5  # default to center
    moved = False

    for i in range(1, len(frames)):
        ts, curr = frames[i]
        _, prev = frames[i - 1]

        if curr is None or prev is None:
            cursor_positions.append({"t": round(ts, 2), "x_norm": last_known_x})
            continue

        # Compute absolute difference
        diff = cv2.absdiff(prev, curr)

        # Threshold to find changed pixels
        _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)

        # Find contours of changed regions
        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        # Filter for cursor-sized changes (small moving elements)
        # Cursor is typically 10-60px in each dimension
        cursor_candidates = []
        for c in contours:
            area = cv2.contourArea(c)
            x, y, w, h = cv2.boundingRect(c)
            # Cursor-sized: 50-5000 px² area, aspect ratio not too extreme
            if 50 < area < 5000 and 0.2 < (w / max(h, 1)) < 5.0:
                cx = (x + w / 2) / src_w
                cy = (y + h / 2) / src_h
                cursor_candidates.append({
                    "x_norm": cx,
                    "y_norm": cy,
                    "area": area,
                    "dist_from_last": abs(cx - last_known_x),
                })

        if cursor_candidates:
            # Pick the candidate closest to last known position (smooth tracking)
            best = min(cursor_candidates, key=lambda c: c["dist_from_last"])
            last_known_x = best["x_norm"]
            moved = True
            cursor_positions.append({"t": round(ts, 2), "x_norm": round(best["x_norm"], 4)})
        else:
            # No cursor-sized change detected; could be:
            # - cursor not moving (use last known)
            # - large scroll event (ignore, keep position)
            cursor_positions.append({"t": round(ts, 2), "x_norm": round(last_known_x, 4)})

    if not moved:
        return []  # nothing to follow, and nobody should be told that a pointer was seen

    # Add initial position (use first detected or center)
    if cursor_positions:
        cursor_positions.insert(0, {"t": 0.0, "x_norm": cursor_positions[0]["x_norm"]})

    return cursor_positions


def smooth_positions(positions, window=5):
    """Apply moving average smoothing to cursor positions."""
    if len(positions) < window:
        return positions

    import numpy as np
    x_vals = np.array([p["x_norm"] for p in positions])

    # Pad edges for convolution
    kernel = np.ones(window) / window
    smoothed = np.convolve(x_vals, kernel, mode="same")

    # Fix edges (use original values for first/last few)
    half = window // 2
    smoothed[:half] = x_vals[:half]
    smoothed[-half:] = x_vals[-half:]

    result = []
    for i, p in enumerate(positions):
        result.append({"t": p["t"], "x_norm": round(float(smoothed[i]), 4)})

    return result


def crop_size(src_w, src_h, zoom=0.0):
    """Width and height of the crop: 9:16, or wider for a screen that is shown framed.

    It never leaves the source. A source narrower than 9:16 keeps its full width and
    loses height, because a crop wider than the picture shows as a black bar.
    """
    if src_w * 16 <= src_h * 9:
        return src_w, min(src_h, -(-src_w * 16 // 9))
    return min(src_w, max(int(src_w * zoom), src_h * 9 // 16)), src_h


def place_crop(src_w, src_h, crop_w, crop_h, x_center=0.5, y_center=0.5):
    """The crop around a point given in fractions, pushed back inside the source."""
    x = int(x_center * src_w) - crop_w // 2
    y = int(y_center * src_h) - crop_h // 2
    return {"x": max(0, min(x, src_w - crop_w)), "y": max(0, min(y, src_h - crop_h)), "w": crop_w, "h": crop_h}


def compute_crop_screen_with_cursor(src_w, src_h, cursor_positions, zoom=0.55):
    """Compute cursor-tracked crop for screen recordings.

    Args:
        src_w, src_h: Source video dimensions
        cursor_positions: List of {t, x_norm} from detect_cursor_positions
        zoom: Fraction of source width to show (0.55 = 55% of screen visible)

    Returns:
        (crop, crop_keyframes) where:
        - crop: static fallback {x, y, w, h}
        - crop_keyframes: list of {t, x} for animated panning
    """
    crop_w, crop_h = crop_size(src_w, src_h, zoom)

    # Compute crop_x for each cursor position
    keyframes = []
    for pos in cursor_positions:
        cursor_x_px = pos["x_norm"] * src_w
        crop_x = int(cursor_x_px - crop_w / 2)
        crop_x = max(0, min(crop_x, src_w - crop_w))
        keyframes.append({"t": round(pos["t"], 2), "x": crop_x})

    # Deduplicate: remove keyframes where x hasn't changed much
    if len(keyframes) > 2:
        filtered = [keyframes[0]]
        for i in range(1, len(keyframes) - 1):
            prev_x = filtered[-1]["x"]
            curr_x = keyframes[i]["x"]
            # Keep keyframe if position changed by more than 2% of crop width
            if abs(curr_x - prev_x) > crop_w * 0.02:
                # The picture rests until the pointer moves again. Without this it would drift all the time.
                if keyframes[i - 1]["t"] > filtered[-1]["t"]:
                    filtered.append({"t": keyframes[i - 1]["t"], "x": prev_x})
                filtered.append(keyframes[i])
        filtered.append(keyframes[-1])
        keyframes = filtered

    # Static fallback: average position
    if keyframes:
        avg_x = int(sum(k["x"] for k in keyframes) / len(keyframes))
    else:
        avg_x = (src_w - crop_w) // 2

    avg_x = max(0, min(avg_x, src_w - crop_w))

    crop = {"x": avg_x, "y": (src_h - crop_h) // 2, "w": crop_w, "h": crop_h}

    return crop, keyframes


def compute_crop_screen_static(src_w, src_h, zoom=0.55):
    """Static center crop for screen recordings (no cursor tracking)."""
    return place_crop(src_w, src_h, *crop_size(src_w, src_h, zoom))


def compute_crop_faces(src_w, src_h, faces):
    """One 9:16 crop on one person. Returns (crop, faces it is based on, places seen, which one)."""
    crop_w, crop_h = crop_size(src_w, src_h)
    chosen, seen, side = choose_person(faces, crop_w / src_w)
    x = fmean(f["x_center"] for f in chosen) if chosen else 0.5
    y = fmean(f["y_center"] for f in chosen) if chosen else 0.5
    return place_crop(src_w, src_h, crop_w, crop_h, x, y), chosen, seen, side


def clips_of_run(run):
    """The clips that snapped_segments.json names, and no other file in clips/."""
    path = run.path("snapped")
    try:
        segments = json.loads(path.read_text("utf-8"))["segments"]
        clips = [run.clip(segment.get("id", i)) for i, segment in enumerate(segments, 1)]
    except FileNotFoundError as exc:
        raise DetectorError(f"{path.name} is not there yet. Run snap_boundaries.py first") from exc
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise DetectorError(f"{path} cannot be read. Run snap_boundaries.py again") from exc
    if not clips:
        raise DetectorError(f"{path} names no segments. Approve at least one segment first")
    missing = [clip.name for clip in clips if not clip.is_file()]
    if missing:
        raise DetectorError(f"Not cut yet: {', '.join(missing)}. Run extract_clips.py first")
    return clips


def clips_of_folder(folder):
    folder = Path(folder)
    if not folder.is_dir():
        raise DetectorError(f"Clips directory not found: {folder}")
    clips = sorted(folder.glob("clip_*.mp4"))
    if not clips:
        raise DetectorError(f"No clip_*.mp4 files found in {folder}")
    return clips


def reframe_clip(clip, content_type, zoom, cursor_track, finder):
    info = probe(clip)
    src_w, src_h, duration = info["width"], info["height"], info["duration"]
    keyframes, about_faces = [], {}

    if content_type == "screen":
        strategy, crop = "framed", compute_crop_screen_static(src_w, src_h, zoom)
        if cursor_track:
            positions = smooth_positions(detect_cursor_positions(clip, src_w, src_h, duration), window=5)
            if len(positions) >= 2:
                strategy = "cursor-track"
                crop, keyframes = compute_crop_screen_with_cursor(src_w, src_h, positions, zoom=zoom)
        faces = []
    else:
        found = find_faces(clip, duration, finder)
        crop, faces, seen, side = compute_crop_faces(src_w, src_h, found)
        strategy = "face-fixed" if faces else "center"
        about_faces = {"faces_seen": seen, "followed": side}

    entry = {
        "strategy": strategy,
        "source_resolution": f"{src_w}x{src_h}",
        "source_fps": info["fps"],
        "crop": crop,
        "output_resolution": "1080x1920",
        **about_faces,
        "face_positions": faces,
        "duration": round(duration, 2),
    }
    if keyframes:
        entry["crop_keyframes"] = keyframes
    return entry


def main():
    shorts_run.utf8_output()
    parser = argparse.ArgumentParser(description="Compute one 9:16 crop per clip.")
    parser.add_argument("--run", metavar="DIR", help="run folder; fills in the clips and the output file")
    parser.add_argument("--clips-dir", help="folder with clip_*.mp4 files")
    parser.add_argument("--output", help="output JSON file")
    parser.add_argument("--content-type", required=True, choices=["talking-head", "screen", "podcast"],
                        help="talking-head and podcast: a fixed crop on one person; "
                             "screen: a wider crop that pans after the cursor")
    parser.add_argument("--zoom", type=float, default=0.55,
                        help="screen only: fraction of the source width to show (default: 0.55)")
    parser.add_argument("--no-cursor-track", action="store_true",
                        help="screen only: keep the crop in the middle")
    args = parser.parse_args()
    if bool(args.run) == bool(args.clips_dir or args.output) or not (args.run or (args.clips_dir and args.output)):
        parser.error("give either --run DIR, or --clips-dir DIR and --output FILE")
    if not 0 < args.zoom <= 1:
        parser.error("--zoom must be above 0 and at most 1, for example 0.55")

    start = time.time()
    try:
        if args.run:
            run = shorts_run.Run(args.run)
            run.check_input()
            clips, output_path = clips_of_run(run), run.path("reframe")
        else:
            clips = clips_of_folder(args.clips_dir)
            output_path = shorts_run.claim_output(args.output, "compute_reframe.py", clips)
        finder = None if args.content_type == "screen" else FaceFinder()
        results = {clip.name: reframe_clip(clip, args.content_type, args.zoom, not args.no_cursor_track, finder)
                   for clip in clips}
        elapsed = round(time.time() - start, 2)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        shorts_run.save_result(output_path, "compute_reframe.py", {
            "content_type": args.content_type,
            "clip_count": len(results),
            "computation_time_sec": elapsed,
            "clips": results,
        })
    except (DetectorError, shorts_run.RunError) as exc:
        shorts_run.fail(exc)
    except ImportError as exc:
        shorts_run.fail(f"A Python package is missing: {exc.name}. Run: bash setup.sh")
    except OSError as exc:
        shorts_run.fail(f"Cannot write the result: {exc}. Check the folder and the free space")

    summary = {
        "action": "compute_reframe",
        "content_type": args.content_type,
        "clips_processed": len(results),
        "computation_time_sec": elapsed,
    }
    for name, data in results.items():
        summary[name] = {key: data[key] for key in ("strategy", "crop", "faces_seen", "followed") if key in data}
        if "crop_keyframes" in data:
            summary[name]["keyframe_count"] = len(data["crop_keyframes"])
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
