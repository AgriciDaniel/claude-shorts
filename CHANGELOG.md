# Changelog

## Unreleased

- Fixed: new installs stopped at content detection with `module 'mediapipe' has no attribute 'solutions'`. Setup now installs a mediapipe version that still has the face detection we use, and repairs an environment that already has a newer one. That version needs Python 3.10, 3.11 or 3.12, and setup now says so before it downloads anything. Reported by @blazardsky (#12)
- Fixed: transcription stopped on Python 3.12 with `open() got an unexpected keyword argument 'metadata_errors'`. Setup now keeps PyAV below version 19, and repairs an environment that already has it. Reported by @blazardsky (#12)
- Fixed: the final check rejected good exports with `Resolution is 1080,x1920,, expected 1080x1920` when the video stream carried extra data such as a color profile or a rotation tag. Reported by @blazardsky (#12)
- Fixed: sound in rendered shorts was 43 ms late. Remotion is now 4.0.551, pinned to that exact version, and renders are tagged as BT.709 so colors stay the same on the platforms
- Fixed: after `setup.sh` and `install.sh`, the installed skill stopped with `Remotion dependencies not installed`. `install.sh` now installs those packages in the installed copy, and stops with a clear message when Node.js or npm is missing

## v1.1.0

- Renamed caption styles from creator names to generic: Bold, Bounce, Clean
- Renamed skill command from `/claude-shorts` to `/shorts`
- Audio loudnorm normalization in export pipeline
- Skip existing exports instead of overwriting
- Use segment ID for clip/output filenames instead of array index
- Render retry logic (1 automatic retry before skipping)
- Snap boundaries tolerance fix for edge-case word alignment
- Batch frame extraction for content detection
- Configurable temp directory via `$SHORTS_TMP`

## v1.0.0 — Initial Release

- 10-step interactive pipeline for longform-to-shortform video creation
- 3 caption styles: Bold, Bounce, Clean
- Remotion v4 rendering with spring animations and word-level karaoke highlighting
- GPU-accelerated transcription via faster-whisper
- Audio-aware boundary snapping (never cuts mid-word or mid-sentence)
- Cursor tracking for screen recordings
- Face tracking for talking-head content
- Platform-optimized export for YouTube Shorts, TikTok, and Instagram Reels
- NVENC GPU encoding with automatic CPU fallback
