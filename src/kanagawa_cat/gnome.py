"""GNOME wallpaper settings client."""

from __future__ import annotations

import ast
import subprocess
from dataclasses import dataclass
from pathlib import Path

SCHEMA = "org.gnome.desktop.background"
LIGHT_KEY = "picture-uri"
DARK_KEY = "picture-uri-dark"
REQUIRED_KEYS = frozenset({LIGHT_KEY, DARK_KEY})
COMMAND_TIMEOUT_SECONDS = 10


class GnomeUnavailable(RuntimeError):
    """Raised when compatible GNOME wallpaper settings are unavailable."""


@dataclass(frozen=True, slots=True)
class SettingValue:
    """A parsed GSettings string and its serialized GVariant form."""

    value: str
    serialized: str


@dataclass(frozen=True, slots=True)
class WallpaperState:
    """The configured light and dark GNOME wallpaper values."""

    light: SettingValue
    dark: SettingValue


def _detail(result: subprocess.CompletedProcess[str]) -> str:
    return (
        result.stderr.strip()
        or result.stdout.strip()
        or f"exit status {result.returncode}"
    )


def _inspect(arguments: list[str], operation: str) -> str:
    command = ["gsettings", *arguments]
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise GnomeUnavailable("gsettings executable was not found") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GnomeUnavailable(
            f"GNOME wallpaper settings are unavailable: {exc}"
        ) from exc
    if result.returncode != 0:
        raise GnomeUnavailable(f"could not {operation}: {_detail(result)}")
    return result.stdout.strip()


def _read_setting(key: str) -> SettingValue:
    serialized = _inspect(["get", SCHEMA, key], f"read GNOME setting {key}")
    try:
        value = ast.literal_eval(serialized)
    except (SyntaxError, ValueError) as exc:
        raise GnomeUnavailable(
            f"GNOME setting {key} was not a serialized string: {serialized!r}"
        ) from exc
    if not isinstance(value, str):
        raise GnomeUnavailable(
            f"GNOME setting {key} was not a serialized string: {serialized!r}"
        )
    return SettingValue(value=value, serialized=serialized)


def get_wallpaper() -> WallpaperState:
    """Return both GNOME wallpaper values or raise GnomeUnavailable."""
    keys = set(
        _inspect(["list-keys", SCHEMA], "list GNOME background settings").splitlines()
    )
    missing = sorted(REQUIRED_KEYS - keys)
    if missing:
        raise GnomeUnavailable(
            "GNOME background schema is missing required settings: "
            + ", ".join(missing)
        )

    for key in (LIGHT_KEY, DARK_KEY):
        writable = _inspect(["writable", SCHEMA, key], f"check GNOME setting {key}")
        if writable != "true":
            if writable == "false":
                raise GnomeUnavailable(f"GNOME setting {key} is not writable")
            raise GnomeUnavailable(
                f"GNOME setting {key} returned invalid writability: {writable!r}"
            )

    return WallpaperState(
        light=_read_setting(LIGHT_KEY),
        dark=_read_setting(DARK_KEY),
    )


def is_selected(state: WallpaperState, path: Path) -> bool:
    """Return whether both appearance variants use path."""
    uri = path.resolve().as_uri()
    return state.light.value == uri and state.dark.value == uri


def _set_setting(key: str, serialized: str) -> None:
    try:
        result = subprocess.run(
            ["gsettings", "set", SCHEMA, key, serialized],
            check=False,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"GNOME could not set {key}: {exc}") from exc
    if result.returncode != 0:
        raise RuntimeError(f"GNOME could not set {key}: {_detail(result)}")


def set_wallpaper(path: Path, previous: WallpaperState) -> None:
    """Set both appearance variants, restoring previous values on failure."""
    uri = path.resolve().as_uri()
    serialized = repr(uri)
    changes = [
        (LIGHT_KEY, previous.light),
        (DARK_KEY, previous.dark),
    ]
    changes = [(key, value) for key, value in changes if value.value != uri]
    attempted: list[tuple[str, SettingValue]] = []

    try:
        for key, value in changes:
            attempted.append((key, value))
            _set_setting(key, serialized)
    except RuntimeError as primary:
        rollback_failures: list[str] = []
        for key, value in reversed(attempted):
            try:
                _set_setting(key, value.serialized)
            except RuntimeError as rollback:
                rollback_failures.append(str(rollback))
        if rollback_failures:
            raise RuntimeError(
                f"{primary}; rollback also failed: {'; '.join(rollback_failures)}"
            ) from primary
        raise RuntimeError(
            f"{primary}; previous GNOME wallpaper settings were restored"
        ) from primary
