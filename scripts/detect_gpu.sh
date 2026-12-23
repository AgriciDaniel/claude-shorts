#!/usr/bin/env bash
# Report the NVIDIA card and what this FFmpeg can do with it. Needs no jq.
# Usage: bash detect_gpu.sh
# Output: JSON with gpu_name, driver_version, nvenc_available, encoders[], cuda_filters[]
# Exit codes: 0 done, also when there is no card; 2 usage.
set -euo pipefail

if [ $# -gt 0 ]; then
    echo "Usage: bash detect_gpu.sh   (prints the NVIDIA card and the NVENC encoders as JSON)"
    case "$1" in -h|--help) exit 0 ;; *) exit 2 ;; esac
fi

# A name as JSON text. Drivers print plain names; anything that would need escaping goes.
plain() {
    printf '%s' "$1" | LC_ALL=C tr -d '"\\\000-\037\177' | sed 's/^ *//; s/ *$//'
}

# Every match of a pattern in a text, once each, as a JSON list.
json_list() { # json_list TEXT PATTERN
    local found item out=""
    found="$(printf '%s\n' "$1" | grep -oE "$2" | sort -u || true)"
    for item in $found; do
        out="$out${out:+, }\"$item\""
    done
    printf '[%s]' "$out"
}

GPU="" DRIVER="" ENCODERS="[]" FILTERS="[]"
if command -v nvidia-smi &>/dev/null; then
    # Read everything first: a pipe into head can stop nvidia-smi, and pipefail would call that an error.
    # Without a working driver nvidia-smi prints its error to stdout, so only a good exit counts.
    if CARDS="$(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null)"; then
        FIRST="${CARDS%%$'\n'*}"
        GPU="$(plain "${FIRST%,*}")"
        case "$FIRST" in *,*) DRIVER="$(plain "${FIRST##*,}")" ;; esac
    fi
fi

if [ -n "$GPU" ] && command -v ffmpeg &>/dev/null; then
    ENCODERS="$(json_list "$(ffmpeg -hide_banner -encoders 2>/dev/null </dev/null || true)" '(h264|hevc|av1)_nvenc')"
    FILTERS="$(json_list "$(ffmpeg -hide_banner -filters 2>/dev/null </dev/null || true)" '[A-Za-z0-9_]*cuda[A-Za-z0-9_]*')"
fi

DETECTED=false NVENC=false ADVICE="No NVIDIA card found, using the CPU to encode"
if [ -n "$GPU" ]; then
    DETECTED=true
    ADVICE="This ffmpeg has no NVENC encoder, using the CPU to encode"
    if [ "$ENCODERS" != "[]" ]; then
        NVENC=true
        ADVICE="Use NVENC to encode faster. export.sh tests it first and uses the CPU if it fails"
    fi
fi

cat <<EOF
{
  "gpu_detected": $DETECTED,
  "gpu_name": "${GPU:-none}",
  "driver_version": "${DRIVER:-none}",
  "nvenc_available": $NVENC,
  "encoders": $ENCODERS,
  "cuda_filters": $FILTERS,
  "recommendation": "$ADVICE"
}
EOF
