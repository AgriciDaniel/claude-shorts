"""Find faces with YuNet through OpenCV, plus the two video helpers that go with it.

The model file ships in models/. Nothing is downloaded and nothing is sent.

    finder = FaceFinder()
    for t, frame in sample_frames(path, probe(path)["duration"], 10):
        faces = finder.find(frame)   # [{"x", "y", "w", "h", "score"}], biggest first

All numbers of a face are fractions of the frame, so 0.5 is the middle.
"""
import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path

MODEL = Path(__file__).resolve().parent.parent / "models" / "face_detection_yunet_2023mar.onnx"
MODEL_SHA256 = "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"
MIN_SCORE = 0.7
# YuNet was trained on faces of about 10 to 300 pixels. The small pass sees close-ups whole,
# the large one still finds a webcam corner in a 4K screen recording.
LONG_SIDES = (480, 1280)


class DetectorError(Exception):
    """A problem with the model or a video, with a message that says what to do next."""


def verified_model(path=MODEL):
    """The model's path, only if the file is the one we shipped."""
    try:
        found = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError as exc:
        raise DetectorError(f"The face model is missing: {path}. Install the skill again to restore it") from exc
    if found != MODEL_SHA256:
        raise DetectorError(f"The face model {path} is not the file this skill ships (sha256 {found}). "
                            "Install the skill again to restore it")
    return str(path)


def overlap(a, b):
    """Shared area as a fraction of the smaller box, so a box inside another counts as the same face."""
    width = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    height = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    smaller = min(a["w"] * a["h"], b["w"] * b["h"])
    return max(width, 0) * max(height, 0) / smaller if smaller > 0 else 0.0


class FaceFinder:
    def __init__(self, model=MODEL, min_score=MIN_SCORE):
        model = verified_model(model)
        try:
            import cv2
            self.cv2 = cv2
            self.net = cv2.FaceDetectorYN.create(model, "", (320, 320), min_score, 0.3, 500)
        except (ImportError, AttributeError) as exc:
            raise DetectorError("OpenCV 4.8 or newer is not installed. Run: bash setup.sh") from exc
        except cv2.error as exc:
            raise DetectorError("OpenCV could not load the face model. Run: bash setup.sh") from exc

    def _pass(self, frame, long_side):
        height, width = frame.shape[:2]
        scale = min(1.0, long_side / max(height, width))
        if scale < 1:
            frame = self.cv2.resize(frame, (max(1, round(width * scale)), max(1, round(height * scale))),
                                    interpolation=self.cv2.INTER_AREA)
        height, width = frame.shape[:2]
        self.net.setInputSize((width, height))
        rows = self.net.detect(frame)[1]
        for row in rows if rows is not None else ():
            # A face at the edge gets a box that sticks out of the frame. Keep the visible part.
            left, top = max(0.0, float(row[0])), max(0.0, float(row[1]))
            right, bottom = min(width, float(row[0] + row[2])), min(height, float(row[1] + row[3]))
            if right > left and bottom > top:
                yield {"x": left / width, "y": top / height, "w": (right - left) / width,
                       "h": (bottom - top) / height, "score": float(row[14])}

    def find(self, frame):
        """Faces in one BGR picture, biggest first."""
        longest = max(frame.shape[:2])
        sides = [LONG_SIDES[0]] + [side for side in LONG_SIDES[1:] if longest > LONG_SIDES[0]]
        found = [face for side in sides for face in self._pass(frame, side)]
        kept = []
        for face in sorted(found, key=lambda f: -f["score"]):
            if all(overlap(face, other) < 0.5 for other in kept):
                kept.append(face)
        return sorted(kept, key=lambda f: -f["w"] * f["h"])


def _tool(command, timeout):
    try:
        return subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
    except FileNotFoundError as exc:
        raise DetectorError(f"{command[0]} is not installed. Install FFmpeg, then try again") from exc
    except subprocess.TimeoutExpired as exc:
        raise DetectorError(f"{command[0]} did not finish in {timeout} seconds. "
                            "Check that the video plays, then try again") from exc


def _rate(text):
    try:
        return Fraction(text or "0")
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


def probe(path):
    """Width and height as a viewer sees them, exact frame rate, and duration of a video."""
    done = _tool(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format",
                  "-select_streams", "V:0", str(Path(path).resolve())], 60)
    try:
        data = json.loads(done.stdout.decode("utf-8", "replace"))
        stream = data["streams"][0]
        width, height = int(stream["width"]), int(stream["height"])
        duration = float(data.get("format", {}).get("duration") or stream["duration"])
        # Phones store a portrait video as landscape plus a note to turn it.
        turns = [side["rotation"] for side in stream.get("side_data_list", ()) if "rotation" in side]
        rotation = float(turns[0] if turns else stream.get("tags", {}).get("rotate", 0))
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise DetectorError(f"No readable video in {path}. Check that the file plays, then try again") from exc
    if width <= 0 or height <= 0 or duration <= 0:
        raise DetectorError(f"{path} has no picture or no length. Check that the file plays, then try again")
    if round(rotation / 90) % 2:
        width, height = height, width
    # The nominal rate is exact, but for uneven or interlaced video it can be far too high.
    nominal, average = _rate(stream.get("r_frame_rate")), _rate(stream.get("avg_frame_rate"))
    fps = nominal if nominal and (not average or abs(nominal - average) <= average / 20) else average
    return {"width": width, "height": height, "fps": float(fps or 30), "duration": duration}


def sample_frames(path, duration, count):
    """Yield (second, BGR picture) at even distances. Frames go through a pipe, so no temp file can be left behind."""
    import cv2
    import numpy
    for i in range(count):
        second = duration * (i + 0.5) / count
        done = _tool(["ffmpeg", "-v", "error", "-ss", f"{second:.3f}", "-i", str(Path(path).resolve()),
                      "-map", "0:V:0", "-frames:v", "1", "-f", "image2pipe", "-c:v", "bmp", "-"], 120)
        frame = cv2.imdecode(numpy.frombuffer(done.stdout, numpy.uint8), cv2.IMREAD_COLOR) if done.stdout else None
        if frame is not None:
            yield second, frame
