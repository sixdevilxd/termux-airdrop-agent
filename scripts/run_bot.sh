#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"
# keep CPU awake lightly while bot runs (requires termux-api)
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock || true
source .venv/bin/activate
exec python main.py bot
