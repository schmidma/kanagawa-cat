"""Shared test helpers and source-tree import setup."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


def weather_payload(
    *,
    current_time: str = "2026-04-10T12:30",
    utc_offset_seconds: int = 7200,
    weather_code: int = 0,
    is_day: int = 1,
    hourly: dict[str, list[object]] | None = None,
    **current_overrides: object,
) -> dict[str, Any]:
    """Build a complete synthetic Open-Meteo payload."""
    current: dict[str, object] = {
        "time": current_time,
        "temperature_2m": 18.0,
        "relative_humidity_2m": 55.0,
        "is_day": is_day,
        "precipitation": 0.0,
        "rain": 0.0,
        "showers": 0.0,
        "snowfall": 0.0,
        "snow_depth": 0.0,
        "weather_code": weather_code,
        "cloud_cover": 10.0,
        "wind_speed_10m": 5.0,
        "wind_gusts_10m": 8.0,
    }
    current.update(current_overrides)
    earliest_time = (
        datetime.fromisoformat(current_time) - timedelta(hours=3)
    ).strftime("%Y-%m-%dT%H:%M")
    return {
        "utc_offset_seconds": utc_offset_seconds,
        "current": current,
        "daily": {
            "time": [current_time[:10]],
            "sunrise": [f"{current_time[:10]}T06:00"],
            "sunset": [f"{current_time[:10]}T18:00"],
            "daylight_duration": [43_200.0],
        },
        "hourly": hourly
        or {
            "time": [earliest_time, current_time],
            "weather_code": [weather_code, weather_code],
            "rain": [0.0, 0.0],
            "showers": [0.0, 0.0],
            "snowfall": [0.0, 0.0],
            "precipitation": [0.0, 0.0],
            "cloud_cover_low": [5.0, 5.0],
            "visibility": [100000.0, 100000.0],
        },
    }


def write_payload(path: Path, payload: dict[str, Any] | None = None) -> None:
    path.write_text(json.dumps(payload or weather_payload()), encoding="utf-8")


def aware_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value)
