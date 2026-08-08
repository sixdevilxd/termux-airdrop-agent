#!/data/data/com.termux/files/usr/bin/bash
# Install termux-airdrop-agent — reuse Debian/Termux Chromium yang sudah ada
set -euo pipefail

echo "==> Updating Termux packages (python only — browser pakai yang sudah ada)"
pkg update -y
pkg install -y python git which curl clang libffi openssl libjpeg-turbo freetype harfbuzz || true
pkg install -y termux-api || true

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

echo "==> Creating venv + pip deps (Playwright library saja, TANPA download browser)"
python -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip wheel setuptools
pip install -r requirements.txt

# JANGAN playwright install chromium kalau user sudah punya Debian/system chromium
export PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="${PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD:-1}"

echo "==> Detect existing Chromium (Debian proot / Termux)"
bash scripts/detect_chromium.sh || true

DETECTED=""
if [[ -x .venv/bin/python ]]; then
  DETECTED="$(.venv/bin/python -m src.browser_detect 2>/dev/null || true)"
fi
if [[ -z "$DETECTED" || "$DETECTED" == "NOT_FOUND" ]]; then
  for c in chromium chromium-browser google-chrome; do
    if command -v "$c" >/dev/null 2>&1; then
      DETECTED="$(command -v "$c")"
      break
    fi
  done
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "==> Created .env from .env.example"
fi

if [[ -n "$DETECTED" && "$DETECTED" != "NOT_FOUND" ]]; then
  echo "==> Auto-set CHROMIUM_PATH=$DETECTED di .env (jika belum ada)"
  if grep -q '^CHROMIUM_PATH=$' .env 2>/dev/null || ! grep -q '^CHROMIUM_PATH=' .env 2>/dev/null; then
    if grep -q '^CHROMIUM_PATH=' .env; then
      # replace empty or update
      sed -i "s|^CHROMIUM_PATH=.*|CHROMIUM_PATH=$DETECTED|" .env
    else
      echo "CHROMIUM_PATH=$DETECTED" >> .env
    fi
  fi
  echo "OK: pakai Chromium yang sudah terpasang."
else
  echo ""
  echo "WARN: Chromium belum ketemu di PATH/rootfs."
  echo "Karena kamu bilang sudah install Debian+Chromium, jalankan:"
  echo "  bash scripts/detect_chromium.sh"
  echo "Lalu isi manual di .env:"
  echo "  CHROMIUM_PATH=/path/dari/output/detect"
  echo ""
  echo "Kalau mau pakai Playwright bundled (sering gagal di Android):"
  echo "  PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=0 playwright install chromium"
fi

mkdir -p data/browser_profile data/sessions data/screenshots
chmod +x scripts/*.sh || true

echo ""
echo "Install OK."
echo "1) nano .env  → TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_USER_ID, SITE_EMAIL, SITE_PASSWORD, CHROMIUM_PATH"
echo "2) source .venv/bin/activate"
echo "3) python main.py bot"
echo "4) Telegram: /go https://target-site.com/quests"
