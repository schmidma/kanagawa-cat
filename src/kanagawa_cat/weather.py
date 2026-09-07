"""Open-Meteo transport and weather parsing."""

from __future__ import annotations

import gzip
import http.client
import json
import math
import ssl
import tempfile
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from typing import cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

type JsonObject = dict[str, object]
type JsonArray = list[object]

OPEN_METEO_BASE_URL = "https://api.open-meteo.com/v1/forecast"
DEFAULT_REQUEST_TIMEOUT_SECONDS = 12.0
MAX_REQUEST_TIMEOUT_SECONDS = 60.0
DEFAULT_REQUEST_ATTEMPTS = 3
MAX_REQUEST_ATTEMPTS = 10
OPEN_METEO_CURRENT_FIELDS = (
    "temperature_2m",
    "relative_humidity_2m",
    "is_day",
    "precipitation",
    "rain",
    "showers",
    "snowfall",
    "snow_depth",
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
FOG_PROXY_LOW_CLOUD_PERCENT = 90.0
FOG_PROXY_HUMIDITY_PERCENT = 92.0
SNOW_COVER_MIN_DEPTH_M = 0.01
HOURLY_MATCH_TOLERANCE_SECONDS = 90 * 60
MAX_UTC_OFFSET_SECONDS = 14 * 60 * 60


class WeatherUnavailable(RuntimeError):
    """Fresh weather could not be acquired because no connection was available."""


class WeatherResponseError(RuntimeError):
    """The weather service returned an unusable response."""


class WeatherCondition(StrEnum):
    """Fine-grained weather conditions derived from Open-Meteo WMO codes."""

    CLEAR = "clear"
    MAINLY_CLEAR = "mainly_clear"
    PARTLY_CLOUDY = "partly_cloudy"
    OVERCAST = "overcast"
    FOG = "fog"
    RIME_FOG = "rime_fog"
    DRIZZLE = "drizzle"
    FREEZING_DRIZZLE = "freezing_drizzle"
    RAIN = "rain"
    FREEZING_RAIN = "freezing_rain"
    SNOW = "snow"
    SNOW_GRAINS = "snow_grains"
    RAIN_SHOWERS = "rain_showers"
    VIOLENT_RAIN_SHOWERS = "violent_rain_showers"
    SNOW_SHOWERS = "snow_showers"
    THUNDERSTORM = "thunderstorm"
    THUNDERSTORM_WITH_HAIL = "thunderstorm_with_hail"
    UNKNOWN = "unknown"


WMO_CONDITION_BY_CODE: dict[int, WeatherCondition] = {
    0: WeatherCondition.CLEAR,
    1: WeatherCondition.MAINLY_CLEAR,
    2: WeatherCondition.PARTLY_CLOUDY,
    3: WeatherCondition.OVERCAST,
    45: WeatherCondition.FOG,
    48: WeatherCondition.RIME_FOG,
    51: WeatherCondition.DRIZZLE,
    53: WeatherCondition.DRIZZLE,
    55: WeatherCondition.DRIZZLE,
    56: WeatherCondition.FREEZING_DRIZZLE,
    57: WeatherCondition.FREEZING_DRIZZLE,
    61: WeatherCondition.RAIN,
    63: WeatherCondition.RAIN,
    65: WeatherCondition.RAIN,
    66: WeatherCondition.FREEZING_RAIN,
    67: WeatherCondition.FREEZING_RAIN,
    71: WeatherCondition.SNOW,
    73: WeatherCondition.SNOW,
    75: WeatherCondition.SNOW,
    77: WeatherCondition.SNOW_GRAINS,
    80: WeatherCondition.RAIN_SHOWERS,
    81: WeatherCondition.RAIN_SHOWERS,
    82: WeatherCondition.VIOLENT_RAIN_SHOWERS,
    85: WeatherCondition.SNOW_SHOWERS,
    86: WeatherCondition.SNOW_SHOWERS,
    95: WeatherCondition.THUNDERSTORM,
    96: WeatherCondition.THUNDERSTORM_WITH_HAIL,
    99: WeatherCondition.THUNDERSTORM_WITH_HAIL,
}
CLEAR_SKY_CONDITIONS: frozenset[WeatherCondition] = frozenset(
    {
        WeatherCondition.CLEAR,
        WeatherCondition.MAINLY_CLEAR,
        WeatherCondition.PARTLY_CLOUDY,
    }
)
RAIN_CONDITIONS: frozenset[WeatherCondition] = frozenset(
    {
        WeatherCondition.DRIZZLE,
        WeatherCondition.FREEZING_DRIZZLE,
        WeatherCondition.RAIN,
        WeatherCondition.FREEZING_RAIN,
        WeatherCondition.RAIN_SHOWERS,
        WeatherCondition.VIOLENT_RAIN_SHOWERS,
        WeatherCondition.THUNDERSTORM,
        WeatherCondition.THUNDERSTORM_WITH_HAIL,
    }
)
SNOW_CONDITIONS: frozenset[WeatherCondition] = frozenset(
    {
        WeatherCondition.SNOW,
        WeatherCondition.SNOW_GRAINS,
        WeatherCondition.SNOW_SHOWERS,
    }
)
PRECIPITATION_CONDITIONS: frozenset[WeatherCondition] = (
    RAIN_CONDITIONS | SNOW_CONDITIONS
)


@dataclass(frozen=True, slots=True)
class Weather:
    timestamp: datetime
    raw_code: int
    condition: WeatherCondition
    is_day: bool
    sunrises: tuple[datetime, ...]
    sunsets: tuple[datetime, ...]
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
    snow_depth_m: float
    rain_recently: bool

    @property
    def is_clear_sky_condition(self) -> bool:
        return self.condition in CLEAR_SKY_CONDITIONS

    @property
    def is_precipitation_condition(self) -> bool:
        return self.condition in PRECIPITATION_CONDITIONS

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
            self.low_cloud >= FOG_PROXY_LOW_CLOUD_PERCENT
            and self.humidity >= FOG_PROXY_HUMIDITY_PERCENT
        )

    @property
    def has_snow_cover(self) -> bool:
        return self.snow_depth_m >= SNOW_COVER_MIN_DEPTH_M

    @property
    def is_dry(self) -> bool:
        return not self.is_precipitation_condition and not self.has_active_precip


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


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


def required_utc_offset_seconds(payload: JsonObject) -> int:
    value = payload.get("utc_offset_seconds")
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("Open-Meteo field utc_offset_seconds must be an integer")
    if not -MAX_UTC_OFFSET_SECONDS <= value <= MAX_UTC_OFFSET_SECONDS:
        raise ValueError(
            "Open-Meteo field utc_offset_seconds is outside timezone range"
        )
    return value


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
    value = cast(object, json.loads(text))
    if not isinstance(value, dict):
        raise TypeError(message)
    return cast(JsonObject, value)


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


def json_sequence_value(data: JsonObject, key: str, index: int) -> object | None:
    values = json_array(data.get(key))
    if values is None or index < 0 or index >= len(values):
        return None
    return values[index]


def weather_code_condition(code: int) -> WeatherCondition:
    return WMO_CONDITION_BY_CODE.get(code, WeatherCondition.UNKNOWN)


def parse_local_open_meteo_timestamp(value: str, utc_offset_seconds: int) -> datetime:
    timestamp = datetime.strptime(value, "%Y-%m-%dT%H:%M")
    if timestamp.strftime("%Y-%m-%dT%H:%M") != value:
        raise ValueError("timestamp is not in canonical Open-Meteo format")
    return timestamp.replace(tzinfo=timezone(timedelta(seconds=utc_offset_seconds)))


def _hourly_times(payload: JsonObject) -> list[datetime]:
    hourly = json_object(payload.get("hourly"))
    values = json_array(hourly.get("time")) if hourly is not None else None
    if values is None:
        return []
    offset = required_utc_offset_seconds(payload)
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


def available_solar_events(
    payload: JsonObject, timestamp: datetime, event_name: str
) -> tuple[datetime, ...]:
    daily = required_json_object(
        payload, "daily", "Open-Meteo payload has no daily object"
    )
    dates = json_array(daily.get("time"))
    if dates is None:
        raise ValueError("Open-Meteo daily object has no time array")
    events = json_array(daily.get(event_name))
    if events is None:
        raise ValueError(f"Open-Meteo daily object has no {event_name} array")
    daylight_durations = json_array(daily.get("daylight_duration"))
    if daylight_durations is None:
        raise ValueError("Open-Meteo daily object has no daylight_duration array")
    if len(events) != len(dates):
        raise ValueError(
            f"Open-Meteo daily time and {event_name} arrays must be the same length"
        )
    if len(daylight_durations) != len(dates):
        raise ValueError(
            "Open-Meteo daily time and daylight_duration arrays must be the same length"
        )

    current_date = timestamp.strftime("%Y-%m-%d")
    has_current_date = False
    candidates: list[datetime] = []
    offset = required_utc_offset_seconds(payload)
    for index, date_value in enumerate(dates):
        if not isinstance(date_value, str):
            raise ValueError(
                f"Open-Meteo field daily.time[{index}] must be a local date"
            )
        try:
            daily_date = datetime.strptime(date_value, "%Y-%m-%d").date()
            if daily_date.strftime("%Y-%m-%d") != date_value:
                raise ValueError("date is not in canonical Open-Meteo format")
        except ValueError as exc:
            raise ValueError(
                f"Open-Meteo field daily.time[{index}] must be a valid local date"
            ) from exc
        if date_value == current_date:
            has_current_date = True

        daylight_duration = required_number(
            daylight_durations[index], f"daily.daylight_duration[{index}]"
        )
        if not 0 <= daylight_duration <= 24 * 60 * 60:
            raise ValueError(
                f"Open-Meteo field daily.daylight_duration[{index}] is outside day range"
            )

        event_value = events[index]
        if event_value is None:
            continue
        if not isinstance(event_value, str) or not event_value:
            raise ValueError(
                f"Open-Meteo field daily.{event_name}[{index}] must be a local timestamp"
            )
        try:
            event = parse_local_open_meteo_timestamp(event_value, offset)
        except ValueError as exc:
            raise ValueError(
                f"Open-Meteo field daily.{event_name}[{index}] must be a valid "
                "local timestamp"
            ) from exc
        event_day_offset = (event.date() - daily_date).days
        if event_day_offset not in {0, 1}:
            raise ValueError(
                f"Open-Meteo field daily.{event_name}[{index}] must fall on "
                f"daily.time[{index}] or the following date"
            )
        if daylight_duration in {0, 24 * 60 * 60}:
            continue
        candidates.append(event)

    if not has_current_date:
        raise ValueError(f"Open-Meteo daily.time has no current date {current_date}")
    return tuple(candidates)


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
        weather_code_condition(code) in RAIN_CONDITIONS
        or rain > RECENT_RAIN_PRECIP_MM
        or showers > RECENT_RAIN_PRECIP_MM
    )


def was_rain_recently(payload: JsonObject, timestamp: datetime, hours: float) -> bool:
    """Return whether hourly data reports rain in the trailing window."""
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


def parse_weather(payload: JsonObject, recent_rain_hours: float = 3.0) -> Weather:
    """Validate an Open-Meteo response and derive weather for selection."""
    current = required_json_object(
        payload, "current", "Open-Meteo payload has no current object"
    )
    current_time = current.get("time")
    if not isinstance(current_time, str) or not current_time:
        raise ValueError("Open-Meteo current object has no time")

    offset = required_utc_offset_seconds(payload)
    try:
        timestamp = parse_local_open_meteo_timestamp(current_time, offset)
    except ValueError as exc:
        raise ValueError(
            "Open-Meteo field current.time must be a valid local timestamp "
            "in YYYY-MM-DDTHH:MM format"
        ) from exc
    raw_code = required_integer(current.get("weather_code"), "current.weather_code")
    is_day = bool_or_none(current.get("is_day"))
    if is_day is None:
        raise ValueError("Open-Meteo field current.is_day is missing or invalid")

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
        condition=weather_code_condition(raw_code),
        is_day=is_day,
        sunrises=available_solar_events(payload, timestamp, "sunrise"),
        sunsets=available_solar_events(payload, timestamp, "sunset"),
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
        snow_depth_m=required_number(current.get("snow_depth"), "current.snow_depth"),
        rain_recently=was_rain_recently(payload, timestamp, recent_rain_hours),
    )
    return weather


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as temp_file:
        temp_path = Path(temp_file.name)
        temp_file.write(text)
    temp_path.replace(path)


def open_meteo_query(
    latitude: str, longitude: str, altitude: str | None, recent_rain_hours: float
) -> str:
    parameters: dict[str, str] = {
        "latitude": latitude,
        "longitude": longitude,
        "timezone": "auto",
        "forecast_hours": str(FORECAST_HOURS),
        "past_hours": str(max(1, math.ceil(recent_rain_hours))),
        "past_days": "1",
        "current": ",".join(OPEN_METEO_CURRENT_FIELDS),
        "hourly": ",".join(OPEN_METEO_HOURLY_FIELDS),
        "daily": "sunrise,sunset,daylight_duration",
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
    request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
    request_attempts: int = DEFAULT_REQUEST_ATTEMPTS,
    diagnostic_file: Path | None = None,
) -> JsonObject:
    """Fetch fresh weather, retry failures, and never use a stale response."""
    query = open_meteo_query(latitude, longitude, altitude, recent_rain_hours)
    request = Request(
        f"{OPEN_METEO_BASE_URL}?{query}",
        headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"},
    )
    last_error: Exception | None = None
    last_response_error: Exception | None = None
    payload: JsonObject | None = None
    text = ""
    for _attempt in range(request_attempts):
        try:
            with urlopen(request, timeout=request_timeout_seconds) as response:
                body = response.read()
                encoding = response.headers.get("Content-Encoding", "")
                if "gzip" in encoding.lower():
                    body = gzip.decompress(body)
            text = body.decode("utf-8")
            decoded = cast(object, json.loads(text))
        except HTTPError as exc:
            last_error = last_response_error = exc
            continue
        except URLError as exc:
            last_error = exc
            if isinstance(exc.reason, ssl.SSLError):
                last_response_error = exc
            continue
        except gzip.BadGzipFile as exc:
            last_error = last_response_error = exc
            continue
        except http.client.HTTPException as exc:
            last_error = last_response_error = exc
            continue
        except OSError as exc:
            last_error = exc
            if isinstance(exc, ssl.SSLError):
                last_response_error = exc
            continue
        except (
            EOFError,
            zlib.error,
            UnicodeDecodeError,
            json.JSONDecodeError,
        ) as exc:
            last_error = last_response_error = exc
            continue
        if not isinstance(decoded, dict):
            last_error = last_response_error = TypeError(
                "Open-Meteo response was not a JSON object"
            )
            continue
        payload = cast(JsonObject, decoded)
        break
    if payload is None:
        reported_error = last_response_error or last_error
        detail = f": {reported_error}" if reported_error is not None else ""
        attempt_label = "attempt" if request_attempts == 1 else "attempts"
        error_type = (
            WeatherResponseError
            if last_response_error is not None
            else WeatherUnavailable
        )
        raise error_type(
            f"fresh Open-Meteo request failed after {request_attempts} "
            f"{attempt_label}{detail}"
        )
    if diagnostic_file is not None:
        _write_text_atomic(diagnostic_file, text)
    return payload
