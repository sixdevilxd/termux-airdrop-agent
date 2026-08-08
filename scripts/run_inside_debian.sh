#!/data/data/com.termux/files/usr/bin/bash
# Jalankan agent DI DALAM Debian proot (kalau Chromium cuma hidup di sana)
# Usage:
#   bash scripts/run_inside_debian.sh bot
#   bash scripts/run_inside_debian.sh mission https://site/quests
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CMD="${*:-bot}"

# deteksi nama distro proot
DISTRO="debian"
if command -v proot-distro >/dev/null 2>&1; then
  if proot-distro list 2>/dev/null | grep -qi ubuntu; then
    # prefer debian if both; user can export PROOT_DISTRO=ubuntu
    true
  fi
fi
DISTRO="${PROOT_DISTRO:-debian}"

echo "Running inside proot-distro: $DISTRO"
echo "Command: python main.py $CMD"

# Pastikan deps python di dalam debian juga (sekali saja user bisa install)
proot-distro login "$DISTRO" -- bash -lc "
  set -e
  cd '$ROOT_DIR'
  if [[ ! -d .venv-debian ]]; then
    python3 -m venv .venv-debian || python -m venv .venv-debian
    . .venv-debian/bin/activate
    pip install -U pip wheel setuptools
    pip install -r requirements.txt
    # chromium system — skip playwright browser download
    export PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
  else
    . .venv-debian/bin/activate
  fi
  # auto chromium di debian biasanya /usr/bin/chromium
  if [[ -z \"\${CHROMIUM_PATH:-}\" ]]; then
    export CHROMIUM_PATH=\$(command -v chromium || command -v chromium-browser || echo /usr/bin/chromium)
  fi
  export HEADLESS=\${HEADLESS:-true}
  python main.py $CMD
"
