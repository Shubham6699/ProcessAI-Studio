#!/usr/bin/env bash
# Starts ProcessAI Studio on this computer only and opens the browser.  bash start.sh   (--check: self-check only)
set -u
cd "$(dirname "$0")" || exit 1
APP="$(pwd)"
VENV_PY="$APP/.venv/bin/python"
PORT="${PROCESSAI_PORT:-8501}"
[ -x "$VENV_PY" ] || { echo "ProcessAI Studio is not installed yet. Run:  bash install.sh"; exit 1; }
if [ "${1:-}" = "--check" ]; then exec "$VENV_PY" "$APP/scripts/selfcheck.py"; fi

echo "Keep this window open while using ProcessAI Studio. Close it to stop the app."
echo "Address: http://localhost:$PORT"
(
  for _ in $(seq 1 120); do
    if "$VENV_PY" -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:$PORT/_stcore/health', timeout=2)" 2>/dev/null; then
      if command -v open >/dev/null 2>&1; then open "http://localhost:$PORT"; elif command -v xdg-open >/dev/null 2>&1; then xdg-open "http://localhost:$PORT" >/dev/null 2>&1; fi
      exit 0
    fi
    sleep 1
  done
) &
exec "$VENV_PY" -m streamlit run "$APP/app.py" --server.address 127.0.0.1 --server.port "$PORT" \
  --server.headless true --browser.gatherUsageStats false
