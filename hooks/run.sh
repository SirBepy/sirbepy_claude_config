#!/usr/bin/env bash
# Cross-platform hook launcher. settings.json is shared by Windows (`python`, PowerShell)
# and macOS (`python3` only, no PowerShell), so every hook entry routes through here.
# Usage: run.sh <path relative to ~/.claude> [args...]. Missing script or interpreter = silent exit 0.
# A typo'd path therefore disables that hook silently; ci/check_settings_hook_paths.py is what catches it.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
script="$root/$1"
shift
[ -f "$script" ] || exit 0

if ! command -v python >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
  python() { python3 "$@"; }
  export -f python
fi

case "$script" in
  *.py)  command -v python >/dev/null 2>&1 || exit 0
         python "$script" "$@" ;;
  *.sh)  bash "$script" "$@" ;;
  *.mjs) command -v node >/dev/null 2>&1 || exit 0
         node "$script" "$@" ;;
  *.ps1) command -v powershell >/dev/null 2>&1 || exit 0
         powershell -NoProfile -ExecutionPolicy Bypass -File "$script" "$@" ;;
  *)     exit 0 ;;
esac
