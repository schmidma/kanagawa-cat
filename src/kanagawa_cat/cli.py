"""CLI for selecting and applying wallpapers."""

from __future__ import annotations

import argparse
import math
import os
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, cast

from . import __version__, dms, gnome
from .selection import (
    INDETERMINATE_WALLPAPER,
    WEATHER_UNAVAILABLE_WALLPAPER,
    SelectionContext,
    select_wallpaper,
)
from .weather import (
    DEFAULT_REQUEST_ATTEMPTS,
    DEFAULT_REQUEST_TIMEOUT_SECONDS,
    MAX_REQUEST_ATTEMPTS,
    MAX_REQUEST_TIMEOUT_SECONDS,
    JsonObject,
    Weather,
    WeatherResponseError,
    WeatherUnavailable,
    fetch_weather,
    parse_timestamp,
    parse_weather,
    read_json_object,
)

DEFAULT_USER_AGENT = (
    f"kanagawa-cat/{__version__} (+https://github.com/schmidma/kanagawa-cat)"
)
DEFAULT_FAILURE_GRACE_HOURS = 1.0
MAX_FAILURE_GRACE_HOURS = 24.0
CONFIG_SUBDIR = "kanagawa-cat"
type WallpaperBackend = Literal["dms", "gnome"]


@dataclass(frozen=True, slots=True)
class Config:
    wallpaper_backend: WallpaperBackend
    latitude: str | None
    longitude: str | None
    altitude: str | None
    recent_rain_hours: float
    failure_grace_hours: float
    request_timeout_seconds: float
    request_attempts: int
    wallpaper_dir: Path
    state_dir: Path
    user_agent: str

    @property
    def response_file(self) -> Path:
        return self.state_dir / "open-meteo.json"

    @property
    def last_success_file(self) -> Path:
        return self.state_dir / "last-successful-update"


@dataclass(frozen=True, slots=True)
class CliArgs:
    dry_run: bool
    json_file: Path | None
    now: str | None
    config: Path | None
    state_dir: Path | None
    wallpaper_dir: Path | None
    show_grid_cell: bool = False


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


def _backend_value(value: object, label: str) -> WallpaperBackend:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a string")
    backend = value.strip()
    if backend not in {"dms", "gnome"}:
        raise ValueError(f'{label} must be "dms" or "gnome"')
    return cast(WallpaperBackend, backend)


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


def _failure_grace_value(value: object, label: str, default: float) -> float:
    parsed = _float_value(value, label, default)
    if parsed > MAX_FAILURE_GRACE_HOURS:
        raise ValueError(f"{label} must be at most {MAX_FAILURE_GRACE_HOURS:g}")
    return parsed


def _request_timeout_value(value: object, label: str, default: float) -> float:
    parsed = _float_value(value, label, default)
    if parsed <= 0 or parsed > MAX_REQUEST_TIMEOUT_SECONDS:
        raise ValueError(
            f"{label} must be greater than 0 and at most "
            f"{MAX_REQUEST_TIMEOUT_SECONDS:g}"
        )
    return parsed


def _request_attempts_value(value: object, label: str, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise TypeError(f"{label} must be an integer")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value)
        except ValueError as exc:
            raise ValueError(f"{label} must be an integer") from exc
    else:
        raise TypeError(f"{label} must be an integer")
    if parsed < 1 or parsed > MAX_REQUEST_ATTEMPTS:
        raise ValueError(f"{label} must be between 1 and {MAX_REQUEST_ATTEMPTS}")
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


def _config_data(args: CliArgs) -> dict[str, object]:
    config_root = _xdg_path("XDG_CONFIG_HOME", Path.home() / ".config")
    config_path = args.config or config_root / CONFIG_SUBDIR / "config.toml"
    return _read_toml(config_path, required=args.config is not None)


def _resolve_state_dir(args: CliArgs, paths: dict[str, object]) -> Path:
    configured = _path_value(paths.get("state_dir"), "[paths] state_dir")
    env_state = _env("KANAGAWA_CAT_STATE_DIR")
    if env_state is not None:
        configured = Path(env_state).expanduser()
    state_root = _xdg_path("XDG_STATE_HOME", Path.home() / ".local/state")
    return args.state_dir or configured or state_root / CONFIG_SUBDIR


def load_config(args: CliArgs) -> Config:
    data = _config_data(args)
    wallpaper = _table(data, "wallpaper")
    location = _table(data, "location")
    weather = _table(data, "weather")
    paths = _table(data, "paths")

    data_root = _xdg_path("XDG_DATA_HOME", Path.home() / ".local/share")

    wallpaper_backend = _backend_value(
        wallpaper.get("backend", "dms"), "[wallpaper] backend"
    )
    latitude = _optional_scalar(location.get("latitude"), "[location] latitude")
    longitude = _optional_scalar(location.get("longitude"), "[location] longitude")
    altitude = _optional_scalar(location.get("altitude"), "[location] altitude")
    recent_rain_hours = _float_value(
        weather.get("recent_rain_hours"), "[weather] recent_rain_hours", 3.0
    )
    failure_grace_hours = _failure_grace_value(
        weather.get("failure_grace_hours"),
        "[weather] failure_grace_hours",
        DEFAULT_FAILURE_GRACE_HOURS,
    )
    request_timeout_seconds = _request_timeout_value(
        weather.get("request_timeout_seconds"),
        "[weather] request_timeout_seconds",
        DEFAULT_REQUEST_TIMEOUT_SECONDS,
    )
    request_attempts = _request_attempts_value(
        weather.get("request_attempts"),
        "[weather] request_attempts",
        DEFAULT_REQUEST_ATTEMPTS,
    )
    wallpaper_dir = _path_value(paths.get("wallpaper_dir"), "[paths] wallpaper_dir")

    env_backend = _env("KANAGAWA_CAT_BACKEND")
    if env_backend is not None:
        wallpaper_backend = _backend_value(env_backend, "KANAGAWA_CAT_BACKEND")
    latitude = _env("KANAGAWA_CAT_LATITUDE") or latitude
    longitude = _env("KANAGAWA_CAT_LONGITUDE") or longitude
    altitude = _env("KANAGAWA_CAT_ALTITUDE") or altitude
    env_hours = _env("KANAGAWA_CAT_RECENT_RAIN_HOURS")
    if env_hours is not None:
        recent_rain_hours = _float_value(
            env_hours, "KANAGAWA_CAT_RECENT_RAIN_HOURS", recent_rain_hours
        )
    env_grace = _env("KANAGAWA_CAT_FAILURE_GRACE_HOURS")
    if env_grace is not None:
        failure_grace_hours = _failure_grace_value(
            env_grace, "KANAGAWA_CAT_FAILURE_GRACE_HOURS", failure_grace_hours
        )
    env_timeout = _env("KANAGAWA_CAT_REQUEST_TIMEOUT_SECONDS")
    if env_timeout is not None:
        request_timeout_seconds = _request_timeout_value(
            env_timeout,
            "KANAGAWA_CAT_REQUEST_TIMEOUT_SECONDS",
            request_timeout_seconds,
        )
    env_attempts = _env("KANAGAWA_CAT_REQUEST_ATTEMPTS")
    if env_attempts is not None:
        request_attempts = _request_attempts_value(
            env_attempts, "KANAGAWA_CAT_REQUEST_ATTEMPTS", request_attempts
        )
    env_wallpapers = _env("KANAGAWA_CAT_WALLPAPER_DIR")
    if env_wallpapers is not None:
        wallpaper_dir = Path(env_wallpapers).expanduser()
    state_dir = _resolve_state_dir(args, paths)

    return Config(
        wallpaper_backend=wallpaper_backend,
        latitude=latitude,
        longitude=longitude,
        altitude=altitude,
        recent_rain_hours=recent_rain_hours,
        failure_grace_hours=failure_grace_hours,
        request_timeout_seconds=request_timeout_seconds,
        request_attempts=request_attempts,
        wallpaper_dir=args.wallpaper_dir
        or wallpaper_dir
        or data_root / CONFIG_SUBDIR / "wallpapers",
        state_dir=state_dir,
        user_agent=_env("KANAGAWA_CAT_OPEN_METEO_USER_AGENT") or DEFAULT_USER_AGENT,
    )


def parse_args(argv: list[str] | None = None) -> CliArgs:
    parser = argparse.ArgumentParser(
        prog="kanagawa-cat",
        description="Select and apply a Kanagawa Cat wallpaper based on Open-Meteo weather.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show diagnostics without changing the wallpaper",
    )
    parser.add_argument(
        "--show-grid-cell",
        action="store_true",
        help="print a map link for the Open-Meteo grid cell",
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
        show_grid_cell=namespace.show_grid_cell,
    )


def _grid_coordinate(
    payload: JsonObject, field: str, minimum: float, maximum: float
) -> float:
    value = payload.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Open-Meteo response has no valid {field}")
    coordinate = float(value)
    if not math.isfinite(coordinate) or not minimum <= coordinate <= maximum:
        raise ValueError(f"Open-Meteo response has no valid {field}")
    return coordinate


def _show_grid_cell(payload: JsonObject) -> int:
    latitude = _grid_coordinate(payload, "latitude", -90, 90)
    longitude = _grid_coordinate(payload, "longitude", -180, 180)
    print(
        "https://www.openstreetmap.org/"
        f"?mlat={latitude}&mlon={longitude}#map=12/{latitude}/{longitude}"
    )
    return 0


def _format_weather_time(timestamp: datetime) -> str:
    if timestamp.utcoffset() == UTC.utcoffset(None):
        return timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return timestamp.isoformat()


def print_diagnostics(weather: Weather, context: SelectionContext, pick: str) -> None:
    raw_code = str(weather.raw_code)
    daylight = "day (Open-Meteo)" if weather.is_day else "night (Open-Meteo)"
    print(f"Open-Meteo time: {_format_weather_time(weather.timestamp)}")
    print(
        f"Selection time: {_format_weather_time(context.selection_time)} "
        f"(month={context.month} hour={context.hour} day-of-year={context.doy})"
    )
    print(f"Morning: {'yes' if context.is_morning else 'no'}")
    print(f"Golden afternoon: {'yes' if context.is_late_afternoon else 'no'}")
    print(f"Dusk: {'yes' if context.is_dusk else 'no'}")
    print(f"WMO code / condition: {raw_code} / {weather.condition}")
    print(f"Daylight: {daylight}")
    sunrise = (
        "none (Open-Meteo)"
        if context.sunrise is None
        else _format_weather_time(context.sunrise)
    )
    print(f"Nearest sunrise: {sunrise}")
    sunset = (
        "none (Open-Meteo)"
        if context.sunset is None
        else _format_weather_time(context.sunset)
    )
    print(f"Nearest sunset: {sunset}")
    print(f"Temperature: {weather.temp}°C")
    print(f"Cloud / low cloud: {weather.cloud}% / {weather.low_cloud}%")
    print(f"Visibility / humidity: {weather.visibility_m} m / {weather.humidity}%")
    print(f"Wind / gusts: {weather.wind_kmh:.1f} / {weather.gust_kmh:.1f} km/h")
    print(
        "Precipitation / rain / showers / snowfall: "
        f"{weather.precip} / {weather.rain} / {weather.showers} mm / {weather.snowfall_cm} cm"
    )
    print(f"Snow depth: {weather.snow_depth_m} m")
    print(f"Recent rain: {'yes' if weather.rain_recently else 'no'}")
    print(f"Selected wallpaper: {pick}")
    print(
        "Weather data by Open-Meteo.com: https://open-meteo.com/ "
        "(CC BY 4.0: https://creativecommons.org/licenses/by/4.0/)"
    )


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _record_success(path: Path, timestamp: datetime) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z") + "\n"
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(text)
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _grace_remaining(config: Config, now: datetime) -> timedelta | None:
    if config.failure_grace_hours == 0:
        return None
    try:
        last_success = parse_timestamp(
            config.last_success_file.read_text(encoding="utf-8").strip()
        )
    except (OSError, ValueError):
        return None
    if last_success.tzinfo is None or last_success.utcoffset() is None:
        return None

    elapsed = now.astimezone(UTC) - last_success.astimezone(UTC)
    grace = timedelta(hours=config.failure_grace_hours)
    if elapsed < timedelta(0) or elapsed >= grace:
        return None
    return grace - elapsed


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
        request_timeout_seconds=config.request_timeout_seconds,
        request_attempts=config.request_attempts,
        diagnostic_file=(
            None if args.dry_run or args.show_grid_cell else config.response_file
        ),
    )


def _load_weather(args: CliArgs, config: Config) -> Weather:
    payload = _load_payload(args, config)
    try:
        return parse_weather(payload, config.recent_rain_hours)
    except (TypeError, ValueError) as exc:
        if args.json_file is None:
            raise WeatherResponseError(
                f"fresh Open-Meteo response was invalid: {exc}"
            ) from exc
        raise


def _apply_wallpaper(
    config: Config,
    selected_path: Path,
    current_dms: str | None,
    current_gnome: gnome.WallpaperState | None,
) -> None:
    if config.wallpaper_backend == "dms":
        if current_dms == str(selected_path):
            print("Wallpaper already selected; no change needed.")
        else:
            dms.set_wallpaper(selected_path)
            print("Wallpaper changed using DMS.")
        return

    if current_gnome is None:
        raise RuntimeError("GNOME wallpaper state was not loaded")
    if gnome.is_selected(current_gnome, selected_path):
        print("Wallpaper already selected; no change needed.")
    else:
        gnome.set_wallpaper(selected_path, current_gnome)
        print("Wallpaper changed using GNOME.")


def _handle_preapply_failure(
    exc: Exception,
    args: CliArgs,
    config: Config,
    current_dms: str | None,
    current_gnome: gnome.WallpaperState | None,
) -> int:
    print(f"kanagawa-cat: {exc}", file=sys.stderr)
    fallback_path = config.wallpaper_dir / INDETERMINATE_WALLPAPER
    if not fallback_path.is_file():
        print(
            f"kanagawa-cat: fallback wallpaper not found: {fallback_path}",
            file=sys.stderr,
        )
        return 1

    print(f"Fallback wallpaper: {fallback_path}")
    if args.dry_run:
        print("Dry run: fallback wallpaper was not applied.")
        return 1

    try:
        _apply_wallpaper(config, fallback_path, current_dms, current_gnome)
    except Exception as fallback_exc:  # noqa: BLE001 - final best-effort boundary
        print(
            f"kanagawa-cat: unable to apply fallback wallpaper: {fallback_exc}",
            file=sys.stderr,
        )
    return 1


def _handle_weather_unavailable(
    exc: WeatherUnavailable,
    args: CliArgs,
    config: Config,
    current_dms: str | None,
    current_gnome: gnome.WallpaperState | None,
) -> int:
    remaining = _grace_remaining(config, _utc_now())
    print(f"kanagawa-cat: weather unavailable: {exc}", file=sys.stderr)
    if remaining is not None:
        minutes = max(1, math.ceil(remaining.total_seconds() / 60))
        print(
            f"Weather unavailability grace period active ({minutes} minutes remaining); "
            "current wallpaper left unchanged."
        )
        return 0

    fallback_path = config.wallpaper_dir / WEATHER_UNAVAILABLE_WALLPAPER
    if not fallback_path.is_file():
        return _handle_preapply_failure(
            RuntimeError(f"unavailable-weather fallback not found: {fallback_path}"),
            args,
            config,
            current_dms,
            current_gnome,
        )

    print(f"Unavailable-weather fallback: {fallback_path}")
    if args.dry_run:
        print("Dry run: unavailable-weather fallback was not applied.")
        return 0

    try:
        _apply_wallpaper(config, fallback_path, current_dms, current_gnome)
    except Exception as fallback_exc:  # noqa: BLE001 - final best-effort boundary
        print(
            f"kanagawa-cat: unable to apply unavailable-weather fallback: "
            f"{fallback_exc}",
            file=sys.stderr,
        )
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    """Run one update and return a process exit status."""
    args = parse_args(argv)
    if args.show_grid_cell:
        try:
            if args.json_file is not None:
                payload = read_json_object(
                    args.json_file,
                    "weather JSON file did not contain a JSON object",
                )
            else:
                config = load_config(args)
                payload = _load_payload(args, config)
            return _show_grid_cell(payload)
        except Exception as exc:  # noqa: BLE001 - read-only display boundary
            print(f"kanagawa-cat: {exc}", file=sys.stderr)
            return 1

    try:
        config = load_config(args)
    except Exception as exc:  # noqa: BLE001 - configuration boundary
        print(f"kanagawa-cat: {exc}", file=sys.stderr)
        return 1

    current_dms: str | None = None
    current_gnome: gnome.WallpaperState | None = None
    if not args.dry_run:
        try:
            if config.wallpaper_backend == "dms":
                current_dms = dms.get_wallpaper()
            else:
                current_gnome = gnome.get_wallpaper()
        except (dms.DmsUnavailable, gnome.GnomeUnavailable) as exc:
            print(
                f"kanagawa-cat: unable to inspect wallpaper backend: {exc}",
                file=sys.stderr,
            )
            return 1

    try:
        weather = _load_weather(args, config)
        override_time = parse_timestamp(args.now) if args.now is not None else None
        context = SelectionContext.from_weather(weather, override_time)
        pick = select_wallpaper(context)
        print_diagnostics(weather, context, pick)

        selected_path = config.wallpaper_dir / pick
        if not selected_path.is_file():
            raise RuntimeError(f"selected wallpaper not found: {selected_path}")
    except WeatherUnavailable as exc:
        return _handle_weather_unavailable(
            exc, args, config, current_dms, current_gnome
        )
    except Exception as exc:  # noqa: BLE001 - decision failures use visual fallback
        return _handle_preapply_failure(exc, args, config, current_dms, current_gnome)

    selected_fallback = pick == INDETERMINATE_WALLPAPER
    if selected_fallback:
        print(
            "kanagawa-cat: weather condition is indeterminate; using fallback wallpaper",
            file=sys.stderr,
        )
    if args.dry_run:
        print("Dry run: wallpaper was not changed.")
        return 1 if selected_fallback else 0

    try:
        _apply_wallpaper(config, selected_path, current_dms, current_gnome)
        if not selected_fallback and args.json_file is None:
            _record_success(config.last_success_file, _utc_now())
    except Exception as exc:  # noqa: BLE001 - never retry after application starts
        print(f"kanagawa-cat: {exc}", file=sys.stderr)
        return 1
    return 1 if selected_fallback else 0
