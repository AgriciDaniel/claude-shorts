#!/usr/bin/env bash
# Install what the shorts skill needs: a Python environment, the Remotion packages and Chrome.
# Usage: bash setup.sh
#
# The Python environment is ~/.shorts-skill, or the folder in SHORTS_VENV. An environment
# from a version before 2.0 is replaced only when the new one works, and kept under a new name.
# Nothing is installed system-wide; missing programs are listed with the command to get them.
# Exit codes: 0 done, 1 something is missing or failed, 2 usage.
set -euo pipefail

if [ $# -gt 0 ]; then
    echo "Usage: bash setup.sh   (installs the Python environment, the Remotion packages and Chrome)"
    case "$1" in -h|--help) exit 0 ;; *) exit 2 ;; esac
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="${SHORTS_VENV:-$HOME/.shorts-skill}"
case "$VENV" in
    /*) ;;
    *)  echo "ERROR: SHORTS_VENV is \"$VENV\". Give the whole path, beginning with /, so that every script finds the same folder." >&2
        exit 1 ;;
esac
MARK="shorts-setup.txt"
NEW=""

# Python and npm look into the current folder for code, so work in our own. Python also
# loads code from the folders in these variables, and from the user's own packages.
cd "$HERE"
unset PYTHONPATH PYTHONHOME
export PYTHONNOUSERSITE=1

stop() {
    echo "" >&2
    printf '%s\n' "ERROR: $1" "${@:2}" >&2
    exit 1
}

# The line that installs a program here: install_line APT DNF BREW
install_line() {
    if command -v brew &>/dev/null && [ "$(uname -s)" = Darwin ]; then
        echo "brew install $3"
    elif command -v apt-get &>/dev/null; then
        echo "sudo apt install $1"
    elif command -v dnf &>/dev/null; then
        echo "sudo dnf install $2"
    else
        echo "Debian, Ubuntu: sudo apt install $1 | Fedora: sudo dnf install $2 | macOS: brew install $3"
    fi
}

echo "=== claude-shorts setup ==="
echo ""

# --- Node.js first: without it nothing below is of use, and it is quick to check ---

for tool in node npm; do
    command -v "$tool" &>/dev/null || stop "$tool not found." \
        "Install Node.js 24 (22 or newer works, it includes npm) from https://nodejs.org/en/download" \
        "or, on macOS: brew install node@24" "Then run: bash \"$HERE/setup.sh\""
done
NODE_VERSION="$(node --version 2>/dev/null || true)"
NODE_MAJOR="${NODE_VERSION#v}"
NODE_MAJOR="${NODE_MAJOR%%.*}"
case "$NODE_MAJOR" in
    ''|*[!0-9]*) ;;
    *) if [ "$NODE_MAJOR" -lt 22 ]; then
           echo "[Node] WARNING: Node.js $NODE_VERSION gets no security updates any more. Use 22 or newer, 24 is a good choice:"
           echo "       https://nodejs.org/en/download"
       fi ;;
esac

# --- Python ---

LAST=14
# The last onnxruntime for Intel Macs has no build for Python 3.14.
if [ "$(uname -s)-$(uname -m)" = Darwin-x86_64 ]; then
    LAST=13
fi

minor_of() { # the Y of Python 3.Y, or nothing when that Python does not start
    "$1" -I -c 'import sys; print(sys.version_info[1] if sys.version_info[0] == 3 else 0)' 2>/dev/null || true
}

in_range() {
    [ -n "$1" ] && [ "$1" -ge 10 ] && [ "$1" -le "$LAST" ]
}

make_environment() { # fills NEW with the newest Python that can, sets PY, or explains what is wrong
    local name minor found="" no_venv="" broken="" out=""
    PY=""
    for name in $(seq "$LAST" -1 10 | sed 's/^/python3./') python3; do
        command -v "$name" &>/dev/null || continue
        minor="$(minor_of "$name")"
        if ! in_range "$minor"; then
            found="$found 3.${minor:-?}"
            continue
        fi
        # Debian and Ubuntu ship Python without the part that makes environments.
        if "$name" -I -c 'import ensurepip, venv' 2>/dev/null; then
            PY="$(command -v "$name")"
            PY_MINOR="$minor"
            # Some pass that test and still fail here, such as an older one that uv installed.
            if out="$("$PY" -m venv --clear "$NEW" 2>&1)"; then
                return
            fi
            echo "[Python] Python 3.$minor ($PY) cannot make an environment. Trying another one..."
            broken="$PY"
            continue
        fi
        no_venv="${no_venv:-3.$minor}"
    done
    if [ -n "$broken" ]; then
        printf '%s\n' "$out" | tail -n 5 >&2
        stop "No Python here could make an environment. The last one tried was $broken, see above." \
            "Install another one beside it: $(install_line "python3 python3-venv" "python3.$LAST" "python@3.$LAST")" \
            "Then run: bash \"$HERE/setup.sh\""
    fi
    if [ -n "$no_venv" ]; then
        stop "Python $no_venv is here, but cannot make environments." \
            "Run: $(install_line "python$no_venv-venv" "python$no_venv" "python@$no_venv")" \
            "Then run: bash \"$HERE/setup.sh\""
    fi
    stop "No usable Python found${found:+ (found:$found)}. The skill needs Python 3.10 to 3.$LAST." \
        "onnxruntime, a part of the speech recognition, has no build for newer versions yet." \
        "Install one that works beside your own, it does not replace it:" \
        "  $(install_line "python3 python3-venv" "python3.$LAST" "python@3.$LAST")" \
        "Then run: bash \"$HERE/setup.sh\""
}

GPU=false
# Without a working driver nvidia-smi prints its error to stdout, so its exit code counts.
if CARD="$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null)" && [ -n "$CARD" ]; then
    if [ "$(uname -s)-$(uname -m)" = Linux-x86_64 ]; then
        GPU=true
    else
        echo "[Python] NVIDIA card found, but the speech recognition has no GPU build for this system. It will use the processor."
    fi
fi

install_packages() { # install_packages ENVIRONMENT
    # Exact versions with checksums, and only ready-made builds: nothing is compiled here.
    local pip=("$1/bin/python3" -m pip install --disable-pip-version-check --quiet --require-hashes --only-binary :all:)
    "${pip[@]}" -r "$HERE/requirements.lock" || return 1
    if [ "$GPU" = true ]; then
        echo "[Python] NVIDIA card found. Installing the CUDA libraries (about 1.4 GB the first time)..."
        "${pip[@]}" -r "$HERE/requirements-gpu.lock" || return 1
    fi
    "$1/bin/python3" -I "$HERE/scripts/installer.py" check || return 1
    echo "Made by setup.sh of claude-shorts. It updates this environment in place." > "$1/$MARK"
}

clean_up() {
    # Only the half made environment of this very run, never one that was there before.
    if [ -n "$NEW" ] && [ -d "$NEW" ]; then
        rm -rf "$NEW"
    fi
}
trap clean_up EXIT
trap 'exit 130' INT TERM

if [ -d "$HOME/.video-skill" ]; then
    echo "[Python] ~/.video-skill is no longer used by this skill. It was not touched."
fi

if [ -L "$VENV" ]; then
    # Work where the link leads, so that a folder on another disk stays there.
    VENV="$(cd "$VENV" 2>/dev/null && pwd -P)" || stop "$VENV is a link to a folder that is not there." \
        "Make that folder or remove the link, then run: bash \"$HERE/setup.sh\""
elif [ -e "$VENV" ] && [ ! -d "$VENV" ]; then
    stop "$VENV is a file. Move it away, then run: bash \"$HERE/setup.sh\""
fi

IS_NEW=true
if [ -d "$VENV" ] && [ -n "$(ls -A "$VENV")" ]; then
    IS_NEW=false
    if [ -n "${SHORTS_VENV:-}" ] && [ ! -f "$VENV/$MARK" ]; then
        stop "SHORTS_VENV points to $VENV, which this setup did not make." \
            "Set SHORTS_VENV to a new folder, or unset it to use ~/.shorts-skill. Nothing was changed."
    fi
fi

if [ -f "$VENV/$MARK" ] && in_range "$(minor_of "$VENV/bin/python3")" &&
    "$VENV/bin/python3" -I -c 'import pip' 2>/dev/null; then
    echo "[Python] Updating $VENV..."
    install_packages "$VENV" || stop "The Python packages were not installed, see above." \
        "Check the internet connection and the free space, then run: bash \"$HERE/setup.sh\""
else
    mkdir -p "$(dirname "$VENV")"
    # Built beside the old one, which goes on working until the new one is ready.
    NEW="$(mktemp -d "$VENV.new-XXXXXX")"
    make_environment
    echo "[Python] Using Python 3.$PY_MINOR ($PY)"
    echo "[Python] Installing the packages (about 180 MB to download)..."
    install_packages "$NEW" || stop "The Python packages were not installed, see above. $([ "$IS_NEW" = true ] || echo "Your old environment was not changed.")" \
        "Check the internet connection and the free space, then run: bash \"$HERE/setup.sh\""
    "$PY" -I "$HERE/scripts/installer.py" swap-env "$NEW" "$VENV"
    NEW=""
fi
echo "[Python] Ready: $VENV"
echo ""

# --- Remotion and Chrome ---

echo "[Node] $HERE/remotion"
"$VENV/bin/python3" -I "$HERE/scripts/installer.py" packages "$HERE/remotion" --if-needed
echo ""
# --- Programs and libraries of the system: name what is missing, install nothing ---

UNFINISHED=()

APT="" DNF="" BREW=""
want() { # want PROGRAM APT DNF BREW
    command -v "$1" &>/dev/null && return
    UNFINISHED+=("$1 is missing")
    case " $APT " in *" $2 "*) ;; *) APT="$APT $2" DNF="$DNF $3" BREW="$BREW $4" ;; esac
}
want ffmpeg ffmpeg ffmpeg ffmpeg
want ffprobe ffmpeg ffmpeg ffmpeg
want jq jq jq jq
if [ -n "$APT" ]; then
    echo "[System] Missing programs. Run: $(install_line "${APT# }" "${DNF# }" "${BREW# }")"
    case "$DNF" in *ffmpeg*)
        if command -v dnf &>/dev/null; then
            echo "         Fedora has the full ffmpeg in RPM Fusion: https://rpmfusion.org/Configuration"
        fi ;;
    esac
fi

# Chrome needs a few libraries that a server or WSL can lack. Without them the first render fails.
CHROME="$(find "$HERE/remotion/node_modules/.remotion" -type f \( -name chrome-headless-shell -o -name headless_shell \) 2>/dev/null | head -n 1 || true)"
if [ -n "$CHROME" ] && command -v ldd &>/dev/null; then
    LINKS="$(ldd "$CHROME" 2>&1 || true)"
    MISSING="$(printf '%s\n' "$LINKS" | awk '/=> not found/ { print $1 }' | sort -u | tr '\n' ' ')"
    if [ -n "$MISSING" ]; then
        UNFINISHED+=("Chrome cannot start without: ${MISSING% }")
        APT="" DNF=""
        for lib in $MISSING; do
            DNF="$DNF '$lib()(64bit)'"
            case "$lib" in
                libnss3.so|libnssutil3.so|libsmime3.so) lib=libnss3 ;;
                libnspr4.so) lib=libnspr4 ;;
                libexpat.so.1) lib=libexpat1 ;;
                *) lib="" ;;
            esac
            case " $APT " in *" $lib "*) ;; *) APT="$APT $lib" ;; esac
        done
        echo "[System] Chrome needs these libraries: ${MISSING% }"
        if [ -n "${APT// }" ] && { command -v apt-get || command -v dnf; } &>/dev/null; then
            echo "         Run: $(install_line "${APT# }" "${DNF# }" "")"
        fi
        echo "         All packages by system: https://www.remotion.dev/docs/miscellaneous/linux-dependencies"
    fi
    case "$LINKS" in *GLIBC_*"not found"*)
        UNFINISHED+=("this Linux is too old for Chrome")
        echo "[System] This Linux is too old for the Chrome that Remotion uses. It needs glibc 2.35, for example Ubuntu 22.04 or newer." ;;
    esac
fi

if [ ${#UNFINISHED[@]} -gt 0 ]; then
    stop "Setup is not finished:" "${UNFINISHED[@]/#/  }" "Follow the lines above, then run: bash \"$HERE/setup.sh\""
fi
echo "[System] ffmpeg, ffprobe and jq are there."
echo ""
echo "=== Setup complete ==="
echo "Python: $VENV"
echo "Use /shorts in Claude Code."

OLD="$("$VENV/bin/python3" -I "$HERE/scripts/installer.py" old-copies || true)"
if [ -n "$OLD" ]; then
    printf '\nWARNING: %s\n' "$OLD"
fi
