#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "============================================================"
echo "  AdobeStock Vector Forge — Installer (Lubuntu/Ubuntu Linux)"
echo "============================================================"

# 1. Check Python 3
if ! command -v python3 >/dev/null 2>&1; then
  echo "[*] Python3 belum terpasang. Memasang python3..."
  sudo apt-get update
  sudo apt-get install -y python3 python3-pip python3-venv
else
  echo "[OK] $(python3 --version) terdeteksi."
fi

# 2. Check python3-venv module
if ! python3 -m venv --help >/dev/null 2>&1; then
  echo "[*] Memasang python3-venv..."
  sudo apt-get update
  sudo apt-get install -y python3-venv
fi

# 3. Check & install Inkscape CLI + librsvg2-bin (fast SVG->PNG preview)
MISSING_PKGS=()
if ! command -v inkscape >/dev/null 2>&1; then
  MISSING_PKGS+=(inkscape)
else
  echo "[OK] $(inkscape --version | head -n1) terdeteksi."
fi

if ! command -v rsvg-convert >/dev/null 2>&1; then
  MISSING_PKGS+=(librsvg2-bin)
else
  echo "[OK] rsvg-convert terdeteksi."
fi

if [ ${#MISSING_PKGS[@]} -gt 0 ]; then
  echo "[*] Memasang dependensi grafis sistem: ${MISSING_PKGS[*]}..."
  sudo apt-get update
  sudo apt-get install -y "${MISSING_PKGS[@]}"
fi

# 4. Create lightweight Python virtual environment
if [ ! -d ".venv" ]; then
  echo "[*] Membuat virtual environment (.venv)..."
  python3 -m venv .venv
fi

echo "[*] Memasang dependensi Python dari requirements.txt..."
.venv/bin/pip install --upgrade pip --quiet
.venv/bin/pip install -r requirements.txt

# 5. Prepare .env from .env.example if absent
if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "[*] File .env dibuat dari .env.example. Isi GEMINI_API_KEY di .env atau lewat tab Pengaturan di web UI."
fi

# 6. Ensure output/data directories exist
mkdir -p data output/staging output/exports

chmod +x start.sh install.sh

echo ""
echo "============================================================"
echo "  Instalasi selesai! Jalankan aplikasi dengan: ./start.sh"
echo "============================================================"
