"""DMS wallpaper IPC client."""

from __future__ import annotations

import subprocess
from pathlib import Path


class DmsUnavailable(RuntimeError):
    """Raised when compatible DMS wallpaper IPC is unavailable."""


def get_wallpaper() -> str:
    """Return the global wallpaper or raise DmsUnavailable on IPC failure."""
    try:
        result = subprocess.run(
            ["dms", "ipc", "call", "wallpaper", "get"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError as exc:
        raise DmsUnavailable("DMS executable was not found") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DmsUnavailable(f"DMS wallpaper IPC is unavailable: {exc}") from exc

    current = result.stdout.strip()
    if result.returncode != 0 or not current or current.startswith("ERROR:"):
        detail = result.stderr.strip() or current or f"exit status {result.returncode}"
        raise DmsUnavailable(
            f"DMS wallpaper IPC is unavailable or incompatible: {detail}"
        )
    return current


def set_wallpaper(path: Path) -> None:
    """Set the global wallpaper or raise RuntimeError on IPC failure."""
    try:
        result = subprocess.run(
            ["dms", "ipc", "call", "wallpaper", "set", str(path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"DMS could not set the wallpaper: {exc}") from exc
    if result.returncode != 0 or result.stdout.strip().startswith("ERROR:"):
        detail = (
            result.stderr.strip()
            or result.stdout.strip()
            or f"exit status {result.returncode}"
        )
        raise RuntimeError(f"DMS could not set the wallpaper: {detail}")
