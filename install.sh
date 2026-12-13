#!/usr/bin/env bash
# ProcessAI Studio installer for macOS and Linux. Run from anywhere:  bash install.sh
# Safe to run again: finished steps are skipped.
set -u
cd "$(dirname "$0")" || exit 1
APP="$(pwd)"
VENV_PY="$APP/.venv/bin/python"

fail() { echo; echo "Installation stopped: $1"; exit 1; }
os="$(uname -s)"

echo "ProcessAI Studio installer"
echo "[1/4] Checking Python 3.12 ..."
PY=""
for c in python3.12 python3 python; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)' 2>/dev/null; then
    PY="$(command -v "$c")"; break
  fi
done
if [ -z "$PY" ]; then
  if [ "$os" = "Darwin" ]; then fail "Python 3.12 is missing. Install it with:  brew install python@3.12   then run install.sh again."
  else fail "Python 3.12 is missing. Install it with:  sudo apt install python3.12 python3.12-venv   (or your distribution's package manager), then run install.sh again."; fi
fi
echo "       OK ($PY)"

echo "[2/4] Checking Graphviz ..."
if ! command -v dot >/dev/null 2>&1; then
  if [ "$os" = "Darwin" ]; then fail "Graphviz is missing. Install it with:  brew install graphviz   then run install.sh again."
  else fail "Graphviz is missing. Install it with:  sudo apt install graphviz   then run install.sh again."; fi
fi
echo "       OK"

echo "[3/4] Checking the app's private Python environment (.venv) ..."
if [ ! -x "$VENV_PY" ] || ! "$VENV_PY" -c "import streamlit, langgraph, processai" >/dev/null 2>&1; then
  [ -d "$APP/.venv" ] && { echo "       Repairing an incomplete environment ..."; rm -rf "$APP/.venv"; }
  "$PY" -m venv "$APP/.venv" || fail "could not create .venv (on Debian/Ubuntu: sudo apt install python3.12-venv)."
fi
echo "       Installing app libraries (5-10 minutes the first time) ..."
"$VENV_PY" -m pip install --disable-pip-version-check -q --upgrade pip || fail "pip failed. Check your internet connection and run install.sh again."
"$VENV_PY" -m pip install --disable-pip-version-check -r "$APP/requirements.txt" || fail "installing the app libraries failed. Check your internet connection and run install.sh again."
echo "       OK"

echo "[4/4] Running a quick self-check ..."
"$VENV_PY" "$APP/scripts/selfcheck.py" || fail "the self-check failed (see above)."

chmod +x "$APP/start.sh" "$APP/uninstall.sh" 2>/dev/null
echo
echo "Done! Start the app with:  bash start.sh"
