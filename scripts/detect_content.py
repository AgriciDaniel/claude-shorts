#!/usr/bin/env python3
"""Guess the kind of video: talking-head, screen recording, or podcast.

Looks for faces in a few frames spread evenly over the video and decides by how
many there are, how big they are and how close to the middle. It is a guess for
the user to confirm, not a fact.

Usage:
    detect_content.py --run RUN_DIR
    detect_content.py INPUT_VIDEO --output content_type.json

Output:
{
    "content_type": "talking-head",
    "confidence": 0.92,
    "face_stats": {"avg_count": 1.0, "avg_size_pct": 15.2, "center_bias": 0.85, ...},
    "frames_sampled": 10
}

Exit codes: 0 done, 1 failed (JSON with "error" on stderr), 2 usage.
"""
import argparse
import json
import sys
import time
from pathlib import Path
from statistics import fmean, pstdev

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shorts_run  # noqa: E402
from face_detector import DetectorError, FaceFinder, probe, sample_frames  # noqa: E402

# Sizes are percent of the frame area. HEAD and CORNER are the limits used with mediapipe and
# still fit: on NASA clips with real people YuNet measured faces within about 20 percent of it,
# some smaller, some larger, and every right answer stayed right. TINY is new: YuNet also sees
# speakers in the corner of a slide recording (0.03 to 0.2 percent), which mediapipe missed, and
# two of those would count as a podcast. People in a wide podcast shot measured 0.6 and up.
HEAD, CORNER, TINY = 5, 8, 0.4


def face_statistics(frames_faces):
    """Numbers for classify() from the faces of each frame."""
    def size(face):
        return face["w"] * face["h"] * 100

    counted = [[face for face in faces if size(face) >= TINY] for faces in frames_faces]
    sizes = [size(face) for faces in counted for face in faces]
    offsets = [abs(face["x"] + face["w"] / 2 - 0.5) for faces in counted for face in faces]
    return {
        "avg_count": round(fmean(map(len, counted)), 2) if counted else 0,
        "avg_size_pct": round(fmean(sizes), 2) if sizes else 0,
        "max_size_pct": round(max(sizes, default=0), 2),
        "size_std": round(pstdev(sizes), 2) if sizes else 0,
        # 1.0 is the middle of the frame, 0.0 its left or right edge.
        "center_bias": round(1 - fmean(offsets) * 2, 3) if offsets else 0.0,
        "frames_with_faces": sum(1 for faces in counted if faces),
        "total_frames": len(counted),
        "tiny_faces_ignored": sum(map(len, frames_faces)) - len(sizes),
    }


def classify(face_stats):
    """Content type and confidence from face_statistics()."""
    avg_count = face_stats["avg_count"]
    avg_size = face_stats["avg_size_pct"]
    center_bias = face_stats["center_bias"]
    face_ratio = face_stats["frames_with_faces"] / max(face_stats["total_frames"], 1)

    # Screen recording: few or no faces, or small ones now and then
    if avg_count < 0.5 or (avg_size < HEAD and face_ratio < 0.5):
        confidence = min(1.0, max(0.0, 1.0 - avg_count) * 0.5 + (1.0 - face_ratio) * 0.5)
        return "screen", round(confidence, 3)

    # Podcast: several faces most of the time
    if avg_count >= 1.8 and face_ratio > 0.7:
        confidence = min(1.0, (avg_count - 1.0) * 0.3 + face_ratio * 0.3 + 0.4)
        return "podcast", round(confidence, 3)

    # A webcam in the corner: following that face would lose the screen it talks about
    if avg_size < CORNER and center_bias < 0.4:
        confidence = min(1.0, (1.0 - center_bias) * 0.3 + (CORNER - avg_size) / CORNER * 0.3 + 0.3)
        return "screen", round(confidence, 3)

    if avg_size >= HEAD:
        confidence = min(1.0, center_bias * 0.4 + min(avg_size / 20, 1.0) * 0.3 + face_ratio * 0.3)
        return "talking-head", round(confidence, 3)

    # Not sure
    return "screen", 0.5


def detect(video, num_frames=10):
    start = time.time()
    finder = FaceFinder()
    faces = [finder.find(frame) for _, frame in sample_frames(video, probe(video)["duration"], num_frames)]
    if not faces:
        raise DetectorError(f"No picture could be read from {video}. Check that the file plays, then try again")
    stats = face_statistics(faces)
    content_type, confidence = classify(stats)
    return {
        "content_type": content_type,
        "confidence": confidence,
        "face_stats": stats,
        "frames_sampled": len(faces),
        "detection_time_sec": round(time.time() - start, 2),
    }


def main():
    shorts_run.utf8_output()
    parser = argparse.ArgumentParser(description="Guess the content type of a video from the faces in it.")
    parser.add_argument("input", nargs="?", help="input video file")
    parser.add_argument("--output", help="output JSON file")
    parser.add_argument("--run", metavar="DIR", help="run folder; fills in the video and the output file")
    parser.add_argument("--frames", type=int, default=10, help="number of frames to look at (default: 10)")
    args = parser.parse_args()
    if bool(args.run) == bool(args.input or args.output) or not (args.run or (args.input and args.output)):
        parser.error("give either --run DIR, or INPUT and --output FILE")
    if not 1 <= args.frames <= 1000:
        parser.error("--frames must be from 1 to 1000")

    try:
        if args.run:
            run = shorts_run.Run(args.run)
            video, output = run.check_input(), run.path("content_type")
        else:
            video = Path(args.input)
            output = shorts_run.claim_output(args.output, "detect_content.py", [video])
            if not video.is_file():
                raise DetectorError(f"Input file not found: {args.input}")
        found = detect(video, args.frames)
        output.parent.mkdir(parents=True, exist_ok=True)
        shorts_run.save_result(output, "detect_content.py", found)
    except (DetectorError, shorts_run.RunError) as exc:
        shorts_run.fail(exc)
    except ImportError as exc:
        shorts_run.fail(f"A Python package is missing: {exc.name}. Run: bash setup.sh")
    except OSError as exc:
        shorts_run.fail(f"Cannot write the result: {exc}. Check the folder and the free space")
    print(json.dumps(found, indent=2))


if __name__ == "__main__":
    main()
