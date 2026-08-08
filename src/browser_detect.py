"""Detect system Chromium on Termux / Debian proot / PATH."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

# Common locations on Termux + proot-distro (Debian/Ubuntu) + tur-repo
CANDIDATES = [
    # env wins (handled by caller)
    # Debian / Ubuntu inside proot
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium-freeworld",
    "/bin/chromium",
    "/bin/chromium-browser",
    # Termux native / tur-repo
    "/data/data/com.termux/files/usr/bin/chromium",
    "/data/data/com.termux/files/usr/bin/chromium-browser",
    # User home proot mounts (common layouts)
    str(Path.home() / "debian" / "usr" / "bin" / "chromium"),
    str(Path.home() / "debian" / "usr" / "bin" / "chromium-browser"),
    str(Path.home() / "ubuntu" / "usr" / "bin" / "chromium"),
    str(Path.home() / "ubuntu" / "usr" / "bin" / "chromium-browser"),
    str(Path.home() / ".debian" / "usr" / "bin" / "chromium"),
    # proot-distro default roots
    "/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs/debian/usr/bin/chromium",
    "/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs/debian/usr/bin/chromium-browser",
    "/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs/ubuntu/usr/bin/chromium",
    "/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs/ubuntu/usr/bin/chromium-browser",
]


def _is_exec(path: str | Path) -> bool:
    p = Path(path)
    try:
        return p.is_file() and os.access(p, os.X_OK)
    except OSError:
        return False


def which_chromium() -> str | None:
    for name in (
        "chromium",
        "chromium-browser",
        "google-chrome",
        "google-chrome-stable",
        "chrome",
    ):
        hit = shutil.which(name)
        if hit and _is_exec(hit):
            return hit
    return None


def detect_chromium(explicit: str | None = None) -> str | None:
    """Return path to a usable Chromium binary, or None."""
    if explicit:
        exp = explicit.strip()
        if exp and _is_exec(exp):
            return exp
        # still return if exists (playwright may exec via wrapper)
        if exp and Path(exp).exists():
            return exp

    env_keys = (
        "CHROMIUM_PATH",
        "BROWSER_EXECUTABLE_PATH",
        "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH",
        "CHROME_PATH",
    )
    for key in env_keys:
        val = (os.environ.get(key) or "").strip()
        if val and ( _is_exec(val) or Path(val).exists() ):
            return val

    hit = which_chromium()
    if hit:
        return hit

    for path in CANDIDATES:
        if _is_exec(path) or Path(path).exists():
            return path

    # last resort: scan proot-distro rootfs for chromium
    proot_base = Path("/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs")
    if proot_base.is_dir():
        for distro in proot_base.iterdir():
            for rel in (
                "usr/bin/chromium",
                "usr/bin/chromium-browser",
                "usr/bin/google-chrome",
                "usr/bin/google-chrome-stable",
            ):
                cand = distro / rel
                if cand.exists():
                    return str(cand)
    return None


def chromium_launch_args(extra: list[str] | None = None) -> list[str]:
    """Args that usually work on Android / Termux / headless Debian."""
    args = [
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--disable-software-rasterizer",
        "--disable-extensions",
        "--disable-background-networking",
        "--mute-audio",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=TranslateUI",
        "--ignore-certificate-errors",
    ]
    if extra:
        args.extend(extra)
    return args


if __name__ == "__main__":
    path = detect_chromium()
    if path:
        print(path)
    else:
        print("NOT_FOUND")
        raise SystemExit(1)
