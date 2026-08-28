"""CLI for selecting and applying wallpapers."""

from __future__ import annotations

import argparse
import math
import os
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from . import dms
from .selection import SelectionContext, select_wallpaper
from .weather import (
    JsonObject,
    ParsedWeather,
    fetch_weather,
    parse_timestamp,
    parse_weather,
    read_json_object,
)

DEFAULT_USER_AGENT = "kanagawa-cat/0.1.0 (+https://github.com/schmidma/kanagawa-cat)"
CONFIG_SUBDIR = "kanagawa-cat"


@dataclass(frozen=True, slots=True)
class Config:
    latitude: str | None
    longitude: str | None
    altitude: str | None
    recent_rain_hours: float
    wallpaper_dir: Path
    state_dir: Path
    user_agent: str

    @property
    def response_file(self) -> Path:
        return self.state_dir / "open-meteo.json"

    @property
    def last_wallpaper_file(self) -> Path:
        return self.state_dir / "last-wallpaper"


@dataclass(frozen=True, slots=True)
class CliArgs:
    dry_run: bool
    json_file: Path | None
    now: str | None
    config: Path | None
    state_dir: Path | None
    wallpaper_dir: Path | None


def _xdg_path(variable: str, fallback: Path) -> Path:
    value = os.environ.get(variable)
    return Path(value).expanduser() if value else fallback


def _optional_scalar(value: object, label: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise TypeError(f"{label} must be a string or number")
    text = str(value).strip()
    if not text:
        raise ValueError(f"{label} must not be empty")
    return text


def _path_value(value: object, label: str) -> Path | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty path string")
    return Path(value).expanduser()


def _float_value(value: object, label: str, default: float) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise TypeError(f"{label} must be a number")
    try:
        parsed = float(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be a number") from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(f"{label} must be a finite non-negative number")
    return parsed


def _table(data: dict[str, object], name: str) -> dict[str, object]:
    value = data.get(name)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TypeError(f"[{name}] must be a TOML table")
    return cast(dict[str, object], value)


def _read_toml(path: Path, *, required: bool) -> dict[str, object]:
    try:
        with path.open("rb") as config_file:
            value = tomllib.load(config_file)
    except FileNotFoundError:
        if not required:
            return {}
        raise ValueError(f"configuration file not found: {path}") from None
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"could not read configuration file {path}: {exc}") from exc
    return cast(dict[str, object], value)


def _env(name: str) -> str | None:
    value = os.environ.get(name)
    return value if value is not None and value.strip() else None


def load_config(args: CliArgs) -> Config:
    config_root = _xdg_path("XDG_CONFIG_HOME", Path.home() / ".config")
    config_path = args.config or config_root / CONFIG_SUBDIR / "config.toml"
    data = _read_toml(config_path, required=args.config is not None)
    location = _table(data, "location")
    weather = _table(data, "weather")
    paths = _table(data, "paths")

    data_root = _xdg_path("XDG_DATA_HOME", Path.home() / ".local/share")
    state_root = _xdg_path("XDG_STATE_HOME", Path.home() / ".local/state")

    latitude = _optional_scalar(location.get("latitude"), "[location] latitude")
    longitude = _optional_scalar(location.get("longitude"), "[location] longitude")
    altitude = _optional_scalar(location.get("altitude"), "[location] altitude")
    recent_rain_hours = _float_value(
        weather.get("recent_rain_hours"), "[weather] recent_rain_hours", 3.0
    )
    wallpaper_dir = _path_value(paths.get("wallpaper_dir"), "[paths] wallpaper_dir")
    state_dir = _path_value(paths.get("state_dir"), "[paths] state_dir")

    latitude = _env("KANAGAWA_CAT_LATITUDE") or latitude
    longitude = _env("KANAGAWA_CAT_LONGITUDE") or longitude
    altitude = _env("KANAGAWA_CAT_ALTITUDE") or altitude
    env_hours = _env("KANAGAWA_CAT_RECENT_RAIN_HOURS")
    if env_hours is not None:
        recent_rain_hours = _float_value(
            env_hours, "KANAGAWA_CAT_RECENT_RAIN_HOURS", recent_rain_hours
        )
    env_wallpapers = _env("KANAGAWA_CAT_WALLPAPER_DIR")
    if env_wallpapers is not None:
        wallpaper_dir = Path(env_wallpapers).expanduser()
    env_state = _env("KANAGAWA_CAT_STATE_DIR")
    if env_state is not None:
        state_dir = Path(env_state).expanduser()

    return Config(
        latitude=latitude,
        longitude=longitude,
        altitude=altitude,
        recent_rain_hours=recent_rain_hours,
        wallpaper_dir=args.wallpaper_dir
        or wallpaper_dir
        or data_root / CONFIG_SUBDIR / "wallpapers",
        state_dir=args.state_dir or state_dir or state_root / CONFIG_SUBDIR,
        user_agent=_env("KANAGAWA_CAT_OPEN_METEO_USER_AGENT") or DEFAULT_USER_AGENT,
    )


def parse_args(argv: list[str] | None = None) -> CliArgs:
    parser = argparse.ArgumentParser(
        description="Select and apply a Kanagawa Cat wallpaper based on Open-Meteo weather."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show diagnostics without changing the wallpaper",
    )
    parser.add_argument(
        "--json-file",
        type=Path,
        help="read weather from this Open-Meteo JSON file instead of fetching live data",
    )
    parser.add_argument(
        "--now",
        metavar="ISO_TIMESTAMP",
        help="override the selection time with this ISO timestamp",
    )
    parser.add_argument(
        "--config", type=Path, help="read configuration from this TOML file"
    )
    parser.add_argument("--state-dir", type=Path, help="override the state directory")
    parser.add_argument(
        "--wallpaper-dir", type=Path, help="override the wallpaper directory"
    )
    namespace = parser.parse_args(argv)
    return CliArgs(
        dry_run=namespace.dry_run,
        json_file=namespace.json_file,
        now=namespace.now,
        config=namespace.config,
        state_dir=namespace.state_dir,
        wallpaper_dir=namespace.wallpaper_dir,
    )


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as temp_file:
        temporary_path = Path(temp_file.name)
        temp_file.write(text)
    temporary_path.replace(path)


def _format_weather_time(timestamp: datetime) -> str:
    if timestamp.utcoffset() == UTC.utcoffset(None):
        return timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return timestamp.isoformat()


def print_diagnostics(
    parsed: ParsedWeather, context: SelectionContext, pick: str
) -> None:
    weather = parsed.weather
    raw_code = "unknown" if weather.raw_code is None else str(weather.raw_code)
    if weather.is_day is True:
        daylight = "day (Open-Meteo)"
    elif weather.is_day is False:
        daylight = "night (Open-Meteo)"
    else:
        daylight = "unknown (clock estimate)"
    print(f"Open-Meteo time: {_format_weather_time(weather.timestamp)}")
    print(
        f"Selection time: month={context.month} hour={context.hour} day-of-year={context.doy}"
    )
    print(f"WMO code / family: {raw_code} / {weather.family}")
    print(f"Daylight: {daylight}")
    print(f"Temperature: {weather.temp}°C")
    print(f"Cloud / low cloud: {weather.cloud}% / {weather.low_cloud}%")
    print(f"Visibility / humidity: {weather.visibility_m} m / {weather.humidity}%")
    print(f"Wind / gusts: {weather.wind_kmh:.1f} / {weather.gust_kmh:.1f} km/h")
    print(
        "Precipitation / rain / showers / snowfall: "
        f"{weather.precip} / {weather.rain} / {weather.showers} mm / {weather.snowfall_cm} cm"
    )
    print(f"Recent rain: {'yes' if parsed.rain_recently else 'no'}")
    print(f"Selected wallpaper: {pick}")
    print(
        "Weather data by Open-Meteo.com: https://open-meteo.com/ "
        "(CC BY 4.0: https://creativecommons.org/licenses/by/4.0/)"
    )


def _load_payload(args: CliArgs, config: Config) -> JsonObject:
    if args.json_file is not None:
        return read_json_object(
            args.json_file, "weather JSON file did not contain a JSON object"
        )
    if config.latitude is None or config.longitude is None:
        raise ValueError(
            "live weather requires [location] latitude and longitude "
            "(or KANAGAWA_CAT_LATITUDE and KANAGAWA_CAT_LONGITUDE)"
        )
    return fetch_weather(
        latitude=config.latitude,
        longitude=config.longitude,
        altitude=config.altitude,
        recent_rain_hours=config.recent_rain_hours,
        user_agent=config.user_agent,
        diagnostic_file=None if args.dry_run else config.response_file,
    )


def main(argv: list[str] | None = None) -> int:
    """Run one update and return a process exit status."""
    try:
        args = parse_args(argv)
        config = load_config(args)

        current_wallpaper: str | None = None
        if not args.dry_run:
            try:
                current_wallpaper = dms.get_wallpaper()
            except dms.DmsUnavailable as exc:
                print(f"No wallpaper change: {exc}.")
                return 0

        payload = _load_payload(args, config)
        parsed = parse_weather(payload, config.recent_rain_hours)
        override_time = parse_timestamp(args.now) if args.now is not None else None
        context = SelectionContext.from_weather(
            parsed.weather, parsed.rain_recently, override_time
        )
        pick = select_wallpaper(context)
        print_diagnostics(parsed, context, pick)

        selected_path = config.wallpaper_dir / pick
        if not selected_path.is_file():
            raise RuntimeError(f"selected wallpaper not found: {selected_path}")
        if args.dry_run:
            print("Dry run: wallpaper was not changed.")
            return 0

        selected = str(selected_path)
        if current_wallpaper == selected:
            print("Wallpaper already selected; no DMS change needed.")
        else:
            dms.set_wallpaper(selected_path)
            print("Wallpaper changed.")
        _write_text_atomic(config.last_wallpaper_file, selected + "\n")
        return 0
    except Exception as exc:  # noqa: BLE001 - CLI boundary reports operational errors
        print(f"kanagawa-cat: {exc}", file=sys.stderr)
        return 1
