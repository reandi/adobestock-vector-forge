#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

if [ ! -d ".venv" ]; then
  echo "[!] Virtual environment .venv belum ada. Menjalankan ./install.sh terlebih dahulu..."
  ./install.sh
fi

# Load host/port from .env if present
APP_HOST="127.0.0.1"
APP_PORT="8080"
if [ -f ".env" ]; then
  HOST_VAL="$(grep -E '^APP_HOST=' .env | tail -n1 | cut -d'=' -f2- | tr -d '[:space:]' || true)"
  PORT_VAL="$(grep -E '^APP_PORT=' .env | tail -n1 | cut -d'=' -f2- | tr -d '[:space:]' || true)"
  [ -n "$HOST_VAL" ] && APP_HOST="$HOST_VAL"
  [ -n "$PORT_VAL" ] && APP_PORT="$PORT_VAL"
fi

URL="http://${APP_HOST}:${APP_PORT}"
echo "============================================================"
echo "  AdobeStock Vector Forge berjalan di ${URL}"
echo "  Tekan Ctrl+C untuk menghentikan server."
echo "============================================================"

# Auto-open local browser on desktop sessions after server starts
if [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
  if command -v xdg-open >/dev/null 2>&1; then
    (
      sleep 2
      xdg-open "$URL" >/dev/null 2>&1 || true
    ) &
  fi
fi

exec .venv/bin/uvicorn app.main:app --host "$APP_HOST" --port "$APP_PORT"
