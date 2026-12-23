#!/usr/bin/env bash
# Remove the installed shorts skill, after you approved the list of files.
# Usage: bash uninstall.sh
#
# Deletes only what install.sh put there. Files you added or changed stay.
# Without a person at the keyboard it prints the plan, deletes nothing and exits 3.
# Exit codes: 0 done, 1 failed or refused, 2 usage, 3 needs a person's approval.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# A function, because bash reads a script while it runs, and this one deletes itself.
main() {
    if [ $# -gt 0 ]; then
        echo "Usage: bash uninstall.sh   (removes the installed shorts skill after you approved the list)"
        case "$1" in -h|--help) exit 0 ;; *) exit 2 ;; esac
    fi
    if ! command -v python3 &>/dev/null; then
        echo "ERROR: python3 not found. Install Python 3.9 or newer, then run: bash uninstall.sh" >&2
        exit 1
    fi

    local config="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
    # The installed copy removes itself, wherever it was installed.
    if [ -f "$HERE/install-manifest.json" ]; then
        config="$(cd "$HERE/../.." && pwd)"
    fi

    local plan code=0
    plan="$(python3 -I "$HERE/scripts/installer.py" uninstall --config-dir "$config")" || code=$?

    if [ "$code" -eq 3 ] && [ -t 0 ] && [ -t 1 ] && [ -z "${CLAUDE_CODE_CHILD_SESSION:-}" ]; then
        local id
        id="$(printf '%s\n' "$plan" | sed -n 's/^ *"plan_id": "\([0-9a-f]*\)".*/\1/p')"
        python3 -I "$HERE/scripts/approval_gate.py" approve "$id" || exit $?
        echo ""
        python3 -I "$HERE/scripts/approval_gate.py" run "$id" || exit $?
        exit 0
    fi

    if [ -n "$plan" ]; then
        printf '%s\n' "$plan"
    fi
    exit "$code"
}

main "$@"
