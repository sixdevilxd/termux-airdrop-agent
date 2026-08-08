#!/data/data/com.termux/files/usr/bin/bash
# Install termux-airdrop-agent on Termux (Android)
set -euo pipefail

echo "==> Updating packages"
pkg update -y
pkg install -y python git clang libffi openssl libjpeg-turbo freetype harfbuzz which curl

echo "==> Optional: termux-api for notifications / wake locks"
pkg install -y termux-api || true

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

echo "==> Creating venv"
python -m venv .venv
source .venv/bin/activate
pip install --upgrade pip wheel setuptools
pip install -r requirements.txt

echo "==> Installing Playwright Chromium"
# On some Android devices browser download may fail — fallback instructions in README
playwright install chromium || {
  echo "WARN: playwright install chromium failed."
  echo "Try: pkg install tur-repo && pkg install chromium"
  echo "Or run browser on another machine and point HTTP_PROXY."
}

if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "==> Created .env from .env.example — edit it now"
fi

mkdir -p data/browser_profile data/sessions data/screenshots

echo ""
echo "Install OK."
echo "1) Edit .env (Telegram token + allowed user id)"
echo "2) source .venv/bin/activate"
echo "3) python main.py bot"
