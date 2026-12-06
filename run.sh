#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

PORT="${CLIPSS_PORT:-8000}"
HOST="${CLIPSS_HOST:-127.0.0.1}"
MODEL="${CLIPSS_WHISPER_MODEL:-small}"

fail() {
  printf '\n%s\n\n' "$*" >&2
  exit 1
}

# ---------------------------------------------------------------- ön kontroller
command -v python3 >/dev/null 2>&1 \
  || fail "Python 3 bulunamadı. https://www.python.org/downloads/ adresinden 3.10+ kurun."

python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
  || fail "Python 3.10 veya üzeri gerekiyor. Bulunan sürüm: $(python3 -V 2>&1 | awk '{print $2}')"

command -v ffmpeg >/dev/null 2>&1 \
  || fail "FFmpeg bulunamadı.
  Ubuntu/Debian : sudo apt install ffmpeg
  macOS         : brew install ffmpeg
  Windows       : https://www.gyan.dev/ffmpeg/builds/ (PATH'e ekleyin)"

command -v ffprobe >/dev/null 2>&1 \
  || fail "ffprobe bulunamadı; FFmpeg kurulumunu tamamlayın."

if ! ffmpeg -hide_banner -filters 2>/dev/null | grep 'subtitles' >/dev/null; then
  fail "FFmpeg libass desteği olmadan derlenmiş; altyazı yakılamaz.
Tam bir FFmpeg sürümü kurun: https://ffmpeg.org/download.html"
fi

# ---------------------------------------------------------------- sanal ortam
if [ ! -d .venv ]; then
  echo "→ Sanal ortam oluşturuluyor…"
  python3 -m venv .venv
fi

echo "→ Bağımlılıklar kontrol ediliyor…"
PYTHON_BIN="$(pwd)/.venv/bin/python"
REQ_FILE="backend/requirements.txt"
DEPS_STAMP=".venv/.deps-$(sha256sum "$REQ_FILE" | cut -c1-16)"
if [ ! -f "$DEPS_STAMP" ]; then
  "$PYTHON_BIN" -m pip install -q --upgrade pip
  .venv/bin/pip install -q -r "$REQ_FILE"
  rm -f .venv/.deps-*
  touch "$DEPS_STAMP"
fi

# ---------------------------------------------------------------- başlat
echo
echo "  Clipss Pro  →  http://${HOST}:${PORT}"
echo "  Model: ${MODEL} · İlk çalıştırmada model indirilir, sonra önbellekten okunur."
echo "  Durdurmak için Ctrl+C"
echo

cd backend
exec "$PYTHON_BIN" -m uvicorn app.main:app --host "$HOST" --port "$PORT"
