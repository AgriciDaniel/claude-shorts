#!/usr/bin/env bash
# Install or update the shorts skill in Claude's folder.
# Usage: bash install.sh
#
# Goes to ~/.claude/skills/shorts, or to CLAUDE_CONFIG_DIR/skills/shorts if that is set.
# Files you changed are saved in shorts-backups there; files you added are not touched.
# Exit codes: 0 done, 1 failed or refused, 2 usage.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ $# -gt 0 ]; then
    echo "Usage: bash install.sh   (installs or updates the shorts skill)"
    case "$1" in -h|--help) exit 0 ;; *) exit 2 ;; esac
fi

# The installed copy needs its own Remotion packages, so check before copying
for tool in node npm; do
    if ! command -v "$tool" &>/dev/null; then
        echo "ERROR: $tool not found. Install Node.js 24 (22 or newer works, it includes npm), then run: bash install.sh" >&2
        exit 1
    fi
done
if ! command -v python3 &>/dev/null || ! python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    echo "ERROR: Python 3.9 or newer not found. Install it, then run: bash install.sh" >&2
    exit 1
fi

CONFIG="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
python3 -I "$HERE/scripts/installer.py" install --config-dir "$CONFIG"

echo ""
echo "Next steps:"
echo "  1. Install the Python side, if you have not yet: bash \"$CONFIG/skills/shorts/setup.sh\""
echo "  2. Restart Claude Code and use /shorts"
