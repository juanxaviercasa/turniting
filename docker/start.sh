#!/usr/bin/env bash
set -euo pipefail

export APP_HOST="${APP_HOST:-0.0.0.0}"
export PORT="${PORT:-7860}"
export AIDETECT_ENABLED="${AIDETECT_ENABLED:-true}"
export AI_DETECT_HISTORY="off"
export HF_HUB_OFFLINE="1"
export TRANSFORMERS_OFFLINE="1"

if [ "${AIDETECT_ENABLED}" = "true" ] && [ -x "/opt/aidetect-venv/bin/ai-detect" ]; then
  echo "[start.sh] Iniciando detector neuronal local ai-detect en 127.0.0.1:8765 (offline estricto)..."
  /opt/aidetect-venv/bin/ai-detect serve --port 8765 --no-browser &
  for i in $(seq 1 30); do
    if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/state', timeout=1)" >/dev/null 2>&1; then
      echo "[start.sh] ai-detect listo en 127.0.0.1:8765"
      break
    fi
    sleep 1
  done
fi

echo "[start.sh] Iniciando PurgaLocal Studio en ${APP_HOST}:${PORT}..."
exec /app/.venv/bin/uvicorn humanizer_local.web.app:app --host "${APP_HOST}" --port "${PORT}"
