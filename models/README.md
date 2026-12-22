# Face detection model

`face_detection_yunet_2023mar.onnx` is YuNet, the face detector that `scripts/face_detector.py` runs with OpenCV. It is shipped here so that nothing is downloaded while you work.

| | |
| --- | --- |
| Source | https://github.com/opencv/opencv_zoo, folder `models/face_detection_yunet` |
| Commit | `eb9f4f2d4b79b58e5513b5d25d5f0243a8357bf4` |
| File | https://media.githubusercontent.com/media/opencv/opencv_zoo/eb9f4f2d4b79b58e5513b5d25d5f0243a8357bf4/models/face_detection_yunet/face_detection_yunet_2023mar.onnx |
| sha256 | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` |
| Size | 232589 bytes |
| Fetched | 2026-12-22 |
| License | MIT, Copyright (c) 2020 Shiqi Yu, unchanged in `LICENSE` |

Why not the newer `face_detection_yunet_2026may.onnx`: by the zoo's README it is the same network re-exported with a dynamic input shape for the ONNX Runtime engine of OpenCV 5.x, and this skill uses OpenCV 4.x, which runs the 2023 file at any size.

Check the file: `sha256sum -c SHA256SUMS` in this folder. The script checks it too, and refuses a file that differs.
