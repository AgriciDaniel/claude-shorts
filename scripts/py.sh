#!/usr/bin/env bash
# Run one of the skill's Python scripts with the skill's own environment.
# Usage: bash py.sh SCRIPT.py [arguments]
#
# The environment is ~/.shorts-skill, or the folder in SHORTS_VENV. Python starts
# in isolated mode (-I), so files in the user's current folder are never imported.
# Exit codes: those of the script; 127 when the environment is missing or SHORTS_VENV is not a whole path.
set -euo pipefail

if [ $# -eq 0 ] || [ "$1" = "--help" ]; then
    echo "Usage: bash py.sh SCRIPT.py [arguments]   (runs it with ~/.shorts-skill)"
    [ $# -gt 0 ] && exit 0 || exit 2
fi

VENV="${SHORTS_VENV:-$HOME/.shorts-skill}"
# Any other path would be looked for in the user's current folder.
case "$VENV" in
    /*) ;;
    *)  echo "SHORTS_VENV is \"$VENV\". Give the whole path, beginning with /, or unset it to use ~/.shorts-skill." >&2
        exit 127 ;;
esac
SETUP="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/setup.sh"
if [ ! -x "$VENV/bin/python3" ]; then
    echo "The Python environment $VENV is missing. Run: bash \"$SETUP\"" >&2
    exit 127
fi

# ctranslate2 loads the NVIDIA libraries that pip installed only when their
# folders are on the library path before Python starts.
for lib in "$VENV"/lib/python3.*/site-packages/nvidia/{cublas,cudnn}/lib; do
    if [ -d "$lib" ]; then
        export LD_LIBRARY_PATH="$lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    fi
done

exec "$VENV/bin/python3" -I "$@"
