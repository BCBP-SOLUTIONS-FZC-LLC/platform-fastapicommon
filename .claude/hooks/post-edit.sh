#!/usr/bin/env bash
# PostToolUse (Edit|Write|MultiEdit), ported from platform-gincommon's .claude/hooks/post-edit.sh:
# keep files in the state the pre-commit hook and CI expect.
#   *.py under src/ tests/ examples/ → ruff check --fix + ruff format + black (make format-check
#                                      and make lint gate commits and CI; same LINT_PATHS)
# gincommon also regenerates the inventory when registry.json is edited; here registry.json is
# vendored and pre-edit.sh blocks it, so /vendor-gincommon runs make metrics-inventory instead.
# Failures are reported back to Claude (exit 2) but never undo the edit.
set -uo pipefail
f=$(jq -r '.tool_input.file_path // empty')
[ -n "$f" ] || exit 0
root="${CLAUDE_PROJECT_DIR:-$(pwd)}"

case "$f" in
  "$root"/src/*.py | "$root"/tests/*.py | "$root"/examples/*.py | src/*.py | tests/*.py | examples/*.py)
    [ -f "$f" ] || exit 0
    cd "$root" || exit 0
    # Another project's activated venv makes uv warn and can pick the wrong interpreter.
    unset VIRTUAL_ENV
    if ! out=$(uv run --quiet ruff check --fix --quiet "$f" 2>&1); then
      echo "ruff check left issues in $f (fix them; make lint gates commits and CI):" >&2
      echo "$out" | tail -20 >&2
      exit 2
    fi
    if ! out=$( { uv run --quiet ruff format --quiet "$f" && uv run --quiet black --quiet "$f"; } 2>&1); then
      echo "formatting failed on $f: $out" >&2
      exit 2
    fi
    ;;
esac
exit 0
