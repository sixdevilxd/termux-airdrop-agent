#!/data/data/com.termux/files/usr/bin/bash
# Cari Chromium yang sudah terpasang di Termux / Debian proot
set -euo pipefail

echo "==> Cari Chromium di PATH..."
for c in chromium chromium-browser google-chrome google-chrome-stable chrome; do
  if command -v "$c" >/dev/null 2>&1; then
    p="$(command -v "$c")"
    echo "FOUND_PATH $p"
  fi
done

echo ""
echo "==> Cari di lokasi umum Termux + proot-distro..."
CANDIDATES=(
  "/usr/bin/chromium"
  "/usr/bin/chromium-browser"
  "/usr/bin/google-chrome"
  "/usr/bin/google-chrome-stable"
  "$PREFIX/bin/chromium"
  "$PREFIX/bin/chromium-browser"
  "$HOME/debian/usr/bin/chromium"
  "$HOME/debian/usr/bin/chromium-browser"
  "$HOME/ubuntu/usr/bin/chromium"
  "/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs/debian/usr/bin/chromium"
  "/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs/debian/usr/bin/chromium-browser"
  "/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs/ubuntu/usr/bin/chromium"
  "/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs/ubuntu/usr/bin/chromium-browser"
)

FOUND=""
for p in "${CANDIDATES[@]}"; do
  if [[ -x "$p" || -e "$p" ]]; then
    echo "FOUND_FILE $p"
    FOUND="$p"
  fi
done

# scan all proot rootfs
PROOT_BASE="/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs"
if [[ -d "$PROOT_BASE" ]]; then
  echo ""
  echo "==> Scan proot-distro rootfs..."
  while IFS= read -r -d '' f; do
    echo "FOUND_PROOT $f"
    FOUND="$f"
  done < <(find "$PROOT_BASE" -type f \( -name 'chromium' -o -name 'chromium-browser' -o -name 'google-chrome' -o -name 'google-chrome-stable' \) -print0 2>/dev/null | head -z -n 20)
fi

echo ""
if [[ -n "$FOUND" ]]; then
  echo "SUGGEST_ENV:"
  echo "CHROMIUM_PATH=$FOUND"
  echo ""
  echo "Tambahkan ke .env:"
  echo "  CHROMIUM_PATH=$FOUND"
  echo "  HEADLESS=true"
else
  echo "NOT FOUND."
  echo "Opsi:"
  echo "  1) Di Debian proot: apt update && apt install -y chromium"
  echo "  2) Di Termux: pkg install tur-repo && pkg install chromium"
  echo "  3) Manual set CHROMIUM_PATH=/path/ke/binary di .env"
fi

# Python detector if venv ready
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
if [[ -f "$ROOT_DIR/.venv/bin/python" ]]; then
  echo ""
  echo "==> Python detector:"
  "$ROOT_DIR/.venv/bin/python" -m src.browser_detect || true
fi
