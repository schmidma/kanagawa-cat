"""Open-Meteo transport and weather parsing."""

from __future__ import annotations

import gzip
import json
import math
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol, Self, cast
from urllib.parse import urlencode
from urllib.request import Request, urlopen

type JsonScalar = str | int | float | bool | None
type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]
type JsonObject = dict[str, JsonValue]
type JsonArray = list[JsonValue]

OPEN_METEO_BASE_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_CURRENT_FIELDS = (
    "temperature_2m",
    "relative_humidity_2m",
    "is_day",
    "precipitation",
    "rain",
    "showers",
    "snowfall",
    "weather_code",
    "cloud_cover",
    "wind_speed_10m",
    "wind_gusts_10m",
)
OPEN_METEO_HOURLY_FIELDS = (
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "rain",
    "showers",
    "snowfall",
    "weather_code",
    "cloud_cover",
    "cloud_cover_low",
    "visibility",
    "wind_speed_10m",
    "wind_gusts_10m",
    "is_day",
)
FORECAST_HOURS = 3
DRY_PRECIP_MM = 0.05
RECENT_RAIN_PRECIP_MM = 0.1
STRONG_WIND_KMH = 35.0
STRONG_GUST_KMH = 55.0
FOG_VISIBILITY_M = 1000.0
CLEARISH_FAMILIES = ("clear", "mainly_clear", "partly_cloudy")
RAIN_FAMILIES = (
    "drizzle",
    "freezing_drizzle",
    "rain",
    "freezing_rain",
    "rain_showers",
    "violent_rain_showers",
    "thunderstorm",
    "thunderstorm_with_hail",
)
SNOW_FAMILIES = ("snow", "snow_grains", "snow_showers")
HOURLY_MATCH_TOLERANCE_SECONDS = 90 * 60


class UrlopenResponse(Protocol):
    def __enter__(self) -> Self: ...
    def __exit__(self, exc_type: object, exc: object, traceback: object) -> object: ...
    def read(self) -> bytes: ...
    def getheader(self, name: str) -> object: ...

    @property
    def headers(self) -> object: ...


@dataclass(frozen=True, slots=True)
class Weather:
    timestamp: datetime
    raw_code: int | None
    family: str
    is_day: bool | None
    temp: float
    cloud: float
    low_cloud: float
    visibility_m: float
    humidity: float
    wind_kmh: float
    gust_kmh: float
    precip: float
    rain: float
    showers: float
    snowfall_cm: float

    @property
    def is_clearish_family(self) -> bool:
        return self.family in CLEARISH_FAMILIES

    @property
    def is_rain_family(self) -> bool:
        return self.family in RAIN_FAMILIES

    @property
    def is_precip_family(self) -> bool:
        return self.is_rain_family or self.family in SNOW_FAMILIES

    @property
    def has_active_precip(self) -> bool:
        return (
            self.precip > DRY_PRECIP_MM
            or self.rain > DRY_PRECIP_MM
            or self.showers > DRY_PRECIP_MM
            or self.snowfall_cm > 0
        )

    @property
    def is_strong_wind(self) -> bool:
        return self.wind_kmh >= STRONG_WIND_KMH or self.gust_kmh >= STRONG_GUST_KMH

    @property
    def is_foggy(self) -> bool:
        return self.visibility_m <= FOG_VISIBILITY_M or (
            self.low_cloud >= 90 and self.humidity >= 92
        )

    @property
    def uses_snowy_ground(self) -> bool:
        return self.temp <= 2

    @property
    def is_dry(self) -> bool:
        return not self.is_precip_family and not self.has_active_precip


@dataclass(frozen=True, slots=True)
class ParsedWeather:
    weather: Weather
    rain_recently: bool


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def int_or_none(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if not isinstance(value, (str, int, float)):
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def required_number(value: object, name: str) -> float:
    if (
        value is None
        or isinstance(value, bool)
        or not isinstance(value, (str, int, float))
    ):
        raise ValueError(f"Open-Meteo field {name} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Open-Meteo field {name} must be a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"Open-Meteo field {name} must be a finite number")
    return result


def required_integer(value: object, name: str) -> int:
    result = required_number(value, name)
    if not result.is_integer():
        raise ValueError(f"Open-Meteo field {name} must be an integer")
    return int(result)


def bool_or_none(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if value == 1:
            return True
        if value == 0:
            return False
        return None
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ("1", "true"):
            return True
        if normalized in ("0", "false"):
            return False
    return None


def load_json_object(text: str, message: str) -> JsonObject:
    value = cast(JsonValue, json.loads(text))
    if not isinstance(value, dict):
        raise TypeError(message)
    return value


def read_json_object(path: Path, message: str) -> JsonObject:
    return load_json_object(path.read_text(encoding="utf-8"), message)


def json_object(value: object) -> JsonObject | None:
    return cast(JsonObject, value) if isinstance(value, dict) else None


def json_array(value: object) -> JsonArray | None:
    return cast(JsonArray, value) if isinstance(value, list) else None


def required_json_object(data: JsonObject, key: str, message: str) -> JsonObject:
    value = json_object(data.get(key))
    if value is None:
        raise ValueError(message)
    return value


def json_sequence_value(data: JsonObject, key: str, index: int) -> JsonValue | None:
    values = json_array(data.get(key))
    if values is None or index < 0 or index >= len(values):
        return None
    return values[index]


def weather_code_family(code: int | None) -> str:
    if code == 0:
        return "clear"
    if code == 1:
        return "mainly_clear"
    if code == 2:
        return "partly_cloudy"
    if code == 3:
        return "overcast"
    if code == 45:
        return "fog"
    if code == 48:
        return "rime_fog"
    if code in (51, 53, 55):
        return "drizzle"
    if code in (56, 57):
        return "freezing_drizzle"
    if code in (61, 63, 65):
        return "rain"
    if code in (66, 67):
        return "freezing_rain"
    if code in (71, 73, 75):
        return "snow"
    if code == 77:
        return "snow_grains"
    if code in (80, 81):
        return "rain_showers"
    if code == 82:
        return "violent_rain_showers"
    if code in (85, 86):
        return "snow_showers"
    if code == 95:
        return "thunderstorm"
    if code in (96, 99):
        return "thunderstorm_with_hail"
    return "unknown"


def parse_local_open_meteo_timestamp(value: str, utc_offset_seconds: int) -> datetime:
    timestamp = parse_timestamp(value)
    if timestamp.tzinfo is not None:
        return timestamp
    return timestamp.replace(tzinfo=timezone(timedelta(seconds=utc_offset_seconds)))


def _hourly_times(payload: JsonObject) -> list[datetime]:
    hourly = json_object(payload.get("hourly"))
    values = json_array(hourly.get("time")) if hourly is not None else None
    if values is None:
        return []
    offset = int_or_none(payload.get("utc_offset_seconds")) or 0
    result: list[datetime] = []
    for index, value in enumerate(values):
        field = f"hourly.time[{index}]"
        if not isinstance(value, str) or not value:
            raise ValueError(
                f"Open-Meteo field {field} must be a non-empty local timestamp "
                "in YYYY-MM-DDTHH:MM format"
            )
        try:
            timestamp = datetime.strptime(value, "%Y-%m-%dT%H:%M").replace(
                tzinfo=timezone(timedelta(seconds=offset))
            )
            if timestamp.strftime("%Y-%m-%dT%H:%M") != value:
                raise ValueError("timestamp is not in canonical Open-Meteo format")
            result.append(timestamp)
        except ValueError as exc:
            raise ValueError(
                f"Open-Meteo field {field} must be a valid local timestamp "
                "in YYYY-MM-DDTHH:MM format"
            ) from exc
    return result


def matching_hourly_index(payload: JsonObject, timestamp: datetime) -> int | None:
    best_index: int | None = None
    best_delta = float(HOURLY_MATCH_TOLERANCE_SECONDS)
    for index, hourly_timestamp in enumerate(_hourly_times(payload)):
        delta = abs((hourly_timestamp - timestamp).total_seconds())
        if delta <= HOURLY_MATCH_TOLERANCE_SECONDS and (
            best_index is None or delta < best_delta
        ):
            best_index = index
            best_delta = delta
    return best_index


def required_hourly_number(hourly: JsonObject, index: int, name: str) -> float:
    return required_number(
        json_sequence_value(hourly, name, index), f"hourly.{name}[{index}]"
    )


def _rain_in_hour(hourly: JsonObject, index: int) -> bool:
    code = required_integer(
        json_sequence_value(hourly, "weather_code", index),
        f"hourly.weather_code[{index}]",
    )
    rain = required_hourly_number(hourly, index, "rain")
    showers = required_hourly_number(hourly, index, "showers")
    return (
        weather_code_family(code) in RAIN_FAMILIES
        or rain > RECENT_RAIN_PRECIP_MM
        or showers > RECENT_RAIN_PRECIP_MM
    )


def was_rain_recently(payload: JsonObject, timestamp: datetime, hours: float) -> bool:
    """Return whether hourly observations report rain in the trailing window."""
    if hours <= 0:
        return False
    hourly = required_json_object(
        payload, "hourly", "Open-Meteo payload has no hourly object"
    )
    earliest = timestamp - timedelta(hours=hours)
    hourly_times = _hourly_times(payload)
    if not any(hourly_timestamp <= earliest for hourly_timestamp in hourly_times):
        raise ValueError(
            "Open-Meteo hourly history does not cover the recent-rain window: "
            f"hourly.time must include a timestamp at or before {earliest.isoformat()}"
        )
    rain_recently = False
    for index, hourly_timestamp in enumerate(hourly_times):
        if earliest <= hourly_timestamp <= timestamp and _rain_in_hour(hourly, index):
            rain_recently = True
    return rain_recently


def parse_weather(payload: JsonObject, recent_rain_hours: float = 3.0) -> ParsedWeather:
    """Validate an Open-Meteo response and derive selection-ready weather."""
    current = required_json_object(
        payload, "current", "Open-Meteo payload has no current object"
    )
    current_time = current.get("time")
    if not isinstance(current_time, str) or not current_time:
        raise ValueError("Open-Meteo current object has no time")

    offset = int_or_none(payload.get("utc_offset_seconds")) or 0
    timestamp = parse_local_open_meteo_timestamp(current_time, offset)
    raw_code = required_integer(current.get("weather_code"), "current.weather_code")
    is_day = bool_or_none(current.get("is_day"))
    if "is_day" in current and is_day is None:
        raise ValueError("Open-Meteo field current.is_day is invalid")

    hourly = required_json_object(
        payload, "hourly", "Open-Meteo payload has no hourly object"
    )
    hourly_index = matching_hourly_index(payload, timestamp)
    if hourly_index is None:
        raise ValueError(
            "Open-Meteo payload has no hourly record matching current.time"
        )

    weather = Weather(
        timestamp=timestamp,
        raw_code=raw_code,
        family=weather_code_family(raw_code),
        is_day=is_day,
        temp=required_number(current.get("temperature_2m"), "current.temperature_2m"),
        cloud=required_number(current.get("cloud_cover"), "current.cloud_cover"),
        low_cloud=required_hourly_number(hourly, hourly_index, "cloud_cover_low"),
        visibility_m=required_hourly_number(hourly, hourly_index, "visibility"),
        humidity=required_number(
            current.get("relative_humidity_2m"), "current.relative_humidity_2m"
        ),
        wind_kmh=required_number(
            current.get("wind_speed_10m"), "current.wind_speed_10m"
        ),
        gust_kmh=required_number(
            current.get("wind_gusts_10m"), "current.wind_gusts_10m"
        ),
        precip=required_number(current.get("precipitation"), "current.precipitation"),
        rain=required_number(current.get("rain"), "current.rain"),
        showers=required_number(current.get("showers"), "current.showers"),
        snowfall_cm=required_number(current.get("snowfall"), "current.snowfall"),
    )
    return ParsedWeather(
        weather=weather,
        rain_recently=was_rain_recently(payload, timestamp, recent_rain_hours),
    )


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as temp_file:
        temp_path = Path(temp_file.name)
        temp_file.write(text)
    temp_path.replace(path)


def _response_content_encoding(response: object) -> str:
    getheader = getattr(response, "getheader", None)
    if callable(getheader):
        value = cast(Callable[[str], object], getheader)("Content-Encoding")
        if isinstance(value, str):
            return value.lower()
    headers = getattr(response, "headers", None)
    get = getattr(headers, "get", None)
    if callable(get):
        value = cast(Callable[[str], object], get)("Content-Encoding")
        if isinstance(value, str):
            return value.lower()
    return ""


def open_meteo_query(
    latitude: str, longitude: str, altitude: str | None, recent_rain_hours: float
) -> str:
    parameters: dict[str, str] = {
        "latitude": latitude,
        "longitude": longitude,
        "timezone": "auto",
        "forecast_hours": str(FORECAST_HOURS),
        "past_hours": str(max(1, math.ceil(recent_rain_hours))),
        "current": ",".join(OPEN_METEO_CURRENT_FIELDS),
        "hourly": ",".join(OPEN_METEO_HOURLY_FIELDS),
    }
    if altitude is not None:
        parameters["elevation"] = altitude
    return urlencode(parameters)


def fetch_weather(
    *,
    latitude: str,
    longitude: str,
    altitude: str | None,
    recent_rain_hours: float,
    user_agent: str,
    diagnostic_file: Path | None = None,
) -> JsonObject:
    """Fetch fresh weather, retrying failures without using stale responses."""
    query = open_meteo_query(latitude, longitude, altitude, recent_rain_hours)
    request = Request(
        f"{OPEN_METEO_BASE_URL}?{query}",
        headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"},
    )
    last_error: Exception | None = None
    for _attempt in range(3):
        try:
            with cast(UrlopenResponse, urlopen(request, timeout=12)) as response:
                body = response.read()
                if "gzip" in _response_content_encoding(response):
                    body = gzip.decompress(body)
            text = body.decode("utf-8")
            payload = load_json_object(
                text, "Open-Meteo response was not a JSON object"
            )
            if diagnostic_file is not None:
                _write_text_atomic(diagnostic_file, text)
            return payload
        except Exception as exc:  # noqa: BLE001 - retry all transport/decoding failures
            last_error = exc
    detail = f": {last_error}" if last_error is not None else ""
    raise RuntimeError(f"fresh Open-Meteo request failed after 3 attempts{detail}")
