#!/usr/bin/env bash
# Setup dependencies for claude-shorts
# Usage: bash setup.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== claude-shorts dependency setup ==="
echo ""

# --- Python Virtual Environment ---

# mediapipe 0.10.30 removed mp.solutions, which our scripts call.
# Keep this the same as in requirements.txt.
MEDIAPIPE="mediapipe>=0.10.0,<0.10.30"

# PyAV 19 removed an option that faster-whisper uses to read audio.
# Keep this the same as in requirements.txt.
PYAV="av<19"

# Those mediapipe releases have no build for Python 3.13 and newer.
require_supported_python() {
    if "$VENV/bin/python3" -c "import sys; sys.exit(sys.version_info >= (3, 13))"; then
        return
    fi
    echo "[Python] ERROR: $VENV uses Python $("$VENV/bin/python3" -c "import sys; print('%d.%d' % sys.version_info[:2])")."
    echo "         Face detection needs Python 3.10, 3.11 or 3.12."
    if [ "$VENV" = "$HOME/.video-skill" ]; then
        echo "         claude-video shares this environment. Recreate it with one of those"
        echo "         versions and run the setup of both skills again."
    else
        echo "         Install one of those versions, for example 3.12, then run:"
        echo "           python3.12 -m venv --clear \"$VENV\""
        echo "           bash setup.sh"
    fi
    exit 1
}

# Check if shared venv exists (from claude-video)
VENV=""
if [ -d "$HOME/.video-skill" ]; then
    VENV="$HOME/.video-skill"
    echo "[Python] Found shared venv at ~/.video-skill"

    # Check if faster-whisper is already installed, with a PyAV it can use
    if "$VENV/bin/python3" -c "import sys, av, faster_whisper; sys.exit(int(av.__version__.split('.')[0]) >= 19)" 2>/dev/null; then
        echo "[Python] faster-whisper already installed — skipping Python setup"
    else
        echo "[Python] Installing faster-whisper into shared venv..."
        "$VENV/bin/pip" install --quiet faster-whisper "$PYAV"
    fi

    # Check mediapipe. opencv-python goes in the same command so that pip picks
    # a version that works with the older numpy this mediapipe needs.
    if ! "$VENV/bin/python3" -c "from mediapipe import solutions" 2>/dev/null; then
        require_supported_python
        echo "[Python] Installing mediapipe..."
        "$VENV/bin/pip" install --quiet "$MEDIAPIPE" opencv-python
    fi

    # Check opencv
    if ! "$VENV/bin/python3" -c "import cv2" 2>/dev/null; then
        echo "[Python] Installing opencv-python..."
        "$VENV/bin/pip" install --quiet opencv-python
    fi
else
    VENV="$HOME/.shorts-skill"
    if [ -d "$VENV" ]; then
        echo "[Python] Found venv at ~/.shorts-skill"
    else
        echo "[Python] Creating venv at ~/.shorts-skill..."
        python3 -m venv "$VENV"
    fi

    require_supported_python

    echo "[Python] Installing dependencies..."
    "$VENV/bin/pip" install --quiet --upgrade pip

    # Check for NVIDIA GPU to decide PyTorch variant
    if command -v nvidia-smi &>/dev/null; then
        echo "[Python] NVIDIA GPU detected — installing PyTorch with CUDA..."
        "$VENV/bin/pip" install --quiet torch torchvision torchaudio \
            --index-url https://download.pytorch.org/whl/cu128
    else
        echo "[Python] No NVIDIA GPU — installing CPU-only PyTorch..."
        "$VENV/bin/pip" install --quiet torch torchvision torchaudio \
            --index-url https://download.pytorch.org/whl/cpu
    fi

    echo "[Python] Installing faster-whisper, mediapipe, numpy, opencv-python..."
    "$VENV/bin/pip" install --quiet faster-whisper "$PYAV" "$MEDIAPIPE" numpy opencv-python
fi

echo "[Python] Venv ready: $VENV"
echo ""

# --- Node.js / Remotion ---

echo "[Node] Setting up Remotion project..."

if [ ! -f "$SCRIPT_DIR/remotion/package.json" ]; then
    echo "[Node] ERROR: remotion/package.json not found"
    echo "       Run this script from the claude-shorts project root"
    exit 1
fi

cd "$SCRIPT_DIR/remotion"

if [ -d "node_modules" ]; then
    echo "[Node] node_modules exists — running npm install to check for updates..."
else
    echo "[Node] Installing Remotion dependencies..."
fi

npm install --silent 2>&1 | tail -1 || npm install

echo "[Node] Remotion ready"
echo ""

# --- System Dependencies ---

MISSING=()

if ! command -v ffmpeg &>/dev/null; then
    MISSING+=("ffmpeg")
fi

if ! command -v jq &>/dev/null; then
    MISSING+=("jq")
fi

if [ ${#MISSING[@]} -gt 0 ]; then
    echo "[System] Missing packages: ${MISSING[*]}"
    echo "[System] Install with: sudo apt install ${MISSING[*]}"
else
    echo "[System] All system dependencies present (ffmpeg, jq)"
fi

echo ""
echo "=== Setup complete ==="
echo ""
echo "Python venv: $VENV"
echo "Remotion:    $SCRIPT_DIR/remotion/"
echo ""
echo "To use: invoke /shorts in Claude Code"
