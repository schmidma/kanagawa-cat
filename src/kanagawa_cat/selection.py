"""Kanagawa Cat wallpaper selection rules."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime

from .weather import FOG_VISIBILITY_M, Weather

MIST_VISIBILITY_M = 5000.0
_warned_missing_is_day = False


@dataclass(frozen=True, slots=True)
class SelectionContext:
    month: int
    hour: int
    doy: int
    weather: Weather
    rain_recently: bool

    @classmethod
    def from_weather(
        cls, weather: Weather, rain_recently: bool, now: datetime | None = None
    ) -> SelectionContext:
        """Build context from location time, optionally overridden for testing."""
        context_time = weather.timestamp if now is None else now
        return cls(
            month=context_time.month,
            hour=context_time.hour,
            doy=context_time.timetuple().tm_yday,
            weather=weather,
            rain_recently=rain_recently,
        )

    @property
    def is_spring(self) -> bool:
        return 3 <= self.month <= 5

    @property
    def is_summer(self) -> bool:
        return 6 <= self.month <= 8

    @property
    def is_autumn(self) -> bool:
        return 9 <= self.month <= 11

    @property
    def is_winter(self) -> bool:
        return self.month == 12 or self.month <= 2

    @property
    def is_daytime(self) -> bool:
        global _warned_missing_is_day
        if self.weather.is_day is not None:
            return self.weather.is_day
        if not _warned_missing_is_day:
            print(
                "Open-Meteo is_day missing; falling back to clock-based daylight.",
                file=sys.stderr,
            )
            _warned_missing_is_day = True
        return day_start_hour(self.month) <= self.hour < day_end_hour(self.month)

    @property
    def is_morning(self) -> bool:
        return self.is_daytime and 5 <= self.hour < 10

    @property
    def is_golden_hourish(self) -> bool:
        return self.is_daytime and 16 <= self.hour < 20

    @property
    def is_dusk(self) -> bool:
        if self.weather.is_day is False:
            return False
        end = day_end_hour(self.month)
        return end - 1 <= self.hour < end + 2 and self.hour < 24


def day_start_hour(month: int) -> int:
    if month in (1, 11, 12):
        return 8
    if month in (2, 9, 10):
        return 7
    if month in (3, 4, 8):
        return 6
    return 5


def day_end_hour(month: int) -> int:
    if month in (1, 11, 12):
        return 17
    if month in (2, 10):
        return 18
    if month == 3:
        return 19
    if month in (4, 9):
        return 20
    if month in (5, 8):
        return 21
    return 22


def select_wallpaper(context: SelectionContext) -> str:
    """Choose a bundled wallpaper filename for the current conditions."""
    weather = context.weather
    family = weather.family
    code = weather.raw_code
    daytime = context.is_daytime

    if (
        weather.visibility_m <= FOG_VISIBILITY_M
        and not weather.has_active_precip
        and family in ("clear", "mainly_clear", "partly_cloudy", "overcast", "unknown")
    ):
        if context.is_dusk:
            return "foggy-dusk.png"
        if daytime:
            return "dense-fog-day.png"
        return "dense-fog-night.png"

    if (
        daytime
        and context.rain_recently
        and weather.is_dry
        and weather.is_clearish_family
        and weather.cloud <= 85
    ):
        return "sunbreak-after-rain.png"

    if daytime:
        if family in ("clear", "mainly_clear"):
            if weather.is_strong_wind:
                return "windy-clear-day.png"
            if context.is_morning:
                if context.is_spring:
                    return "sunny-fresh-morning.png"
                return "sunny-morning.png"
            if context.is_golden_hourish:
                if context.is_autumn:
                    return "maple-golden-hour.png"
                return "golden-afternoon.png"
            if weather.uses_snowy_ground:
                return "snowy-clear-day.png"
            if context.is_spring:
                if context.month == 3 or context.month == 4:
                    if context.doy % 2 == 0:
                        return "cherry-blossom-clear-day.png"
                    return "bright-blossom-day.png"
                return "clear-green-day.png"
            if context.is_summer and weather.temp >= 22:
                return "sunny-warm-day.png"
            if family == "clear" and weather.cloud <= 15:
                return "crisp-clear-day.png"
            return "bright-clear-day.png"

        if family == "partly_cloudy":
            if context.is_golden_hourish and weather.cloud <= 70:
                if context.is_autumn:
                    return "maple-golden-hour.png"
                return "golden-afternoon.png"
            if context.is_spring and weather.cloud <= 55:
                return "clear-green-day.png"
            if weather.cloud <= 90 and weather.low_cloud <= 70:
                return "sunny-partly-cloudy-day.png"
            return "cloudy-overcast-day.png"

        if family == "overcast":
            if context.is_dusk:
                return "cloudy-dusk.png"
            if context.is_morning and (
                weather.visibility_m <= MIST_VISIBILITY_M
                or (weather.low_cloud >= 85 and weather.humidity >= 92)
            ):
                return "pale-misty-morning.png"
            return "cloudy-overcast-day.png"

        if family == "fog":
            if context.is_dusk:
                return "foggy-dusk.png"
            if (
                context.is_morning
                and FOG_VISIBILITY_M < weather.visibility_m <= MIST_VISIBILITY_M
            ):
                return "pale-misty-morning.png"
            return "dense-fog-day.png"

        if family == "rime_fog":
            return "rime-freezing-fog-day.png"

        if family == "drizzle":
            if code == 55 or weather.low_cloud >= 75:
                return "low-clouds-drizzle-day.png"
            return "broken-clouds-drizzle-day.png"

        if family == "freezing_drizzle":
            return "freezing-drizzle-day.png"

        if family == "rain":
            if code == 65 or weather.precip >= 1.8:
                return "heavy-rain-day.png"
            if weather.precip >= 1.2:
                return "strong-rain-day.png"
            if code == 63 or weather.precip >= 0.8:
                return "steady-rain-day.png"
            return "light-rain-overcast-day.png"

        if family == "freezing_rain":
            return "icy-rain-overcast-day.png"

        if family == "rain_showers":
            return "rain-shower-day.png"

        if family == "violent_rain_showers":
            return "violent-rain-shower-day.png"

        if family == "thunderstorm":
            return "thunderstorm-day.png"

        if family == "thunderstorm_with_hail":
            if code == 96:
                return "hail-day.png"
            return "thunderstorm-with-hail-day.png"

        if family == "snow":
            if code == 75 or weather.snowfall_cm >= 0.8:
                return "heavy-snow-day.png"
            if code == 71 or weather.snowfall_cm <= 0.2:
                return "light-snow-day.png"
            return "bright-snowfall-day.png"

        if family == "snow_grains":
            return "snow-grains-day.png"

        if family == "snow_showers":
            return "snow-shower-day.png"

        if weather.snowfall_cm > 0:
            return "light-snow-day.png"
        if weather.precip > 1.8 or weather.rain > 1.8 or weather.showers > 1.8:
            return "heavy-rain-day.png"
        if weather.precip > 0.8 or weather.rain > 0.8:
            return "steady-rain-day.png"
        if weather.has_active_precip:
            if weather.low_cloud >= 75:
                return "low-clouds-drizzle-day.png"
            return "light-rain-overcast-day.png"
        if weather.is_foggy:
            if context.is_morning and weather.visibility_m > FOG_VISIBILITY_M:
                return "pale-misty-morning.png"
            return "dense-fog-day.png"
        if weather.visibility_m <= MIST_VISIBILITY_M and context.is_morning:
            return "pale-misty-morning.png"
        if weather.cloud >= 80:
            return "cloudy-overcast-day.png"
        if weather.uses_snowy_ground:
            return "snowy-clear-day.png"
        return "bright-clear-day.png"

    if context.is_dusk:
        if family == "fog" or (
            weather.visibility_m <= FOG_VISIBILITY_M
            and not weather.has_active_precip
            and family
            in ("clear", "mainly_clear", "partly_cloudy", "overcast", "unknown")
        ):
            return "foggy-dusk.png"
        if family == "overcast":
            return "cloudy-dusk.png"
        if family in ("drizzle", "rain", "rain_showers", "violent_rain_showers"):
            return "rainy-dusk.png"
        if family in ("clear", "mainly_clear", "partly_cloudy"):
            return "warm-dusk.png"

    if family in ("clear", "mainly_clear"):
        if weather.uses_snowy_ground:
            return "snowy-clear-night.png"
        if context.is_summer and weather.temp >= 16:
            return "fireflies-night.png"
        if context.is_autumn:
            return "full-moon-night.png"
        return "clear-crescent-night.png"

    if family == "partly_cloudy":
        if weather.uses_snowy_ground:
            return "snowy-clear-night.png"
        if context.is_summer and weather.temp >= 16 and weather.cloud <= 65:
            return "fireflies-night.png"
        return "partly-cloudy-night.png"

    if family == "overcast":
        return "dark-cloudy-night.png"

    if family == "fog":
        return "dense-fog-night.png"

    if family == "rime_fog":
        return "rime-freezing-fog-night.png"

    if family == "drizzle":
        return "drizzle-night.png"

    if family == "freezing_drizzle":
        return "freezing-drizzle-night.png"

    if family == "rain":
        if code == 65 or weather.precip >= 1.8:
            return "heavy-rain-night.png"
        if code == 61 or weather.precip <= 0.4:
            return "light-rain-night.png"
        return "rainy-night.png"

    if family == "freezing_rain":
        return "freezing-rain-night.png"

    if family == "rain_showers":
        return "rain-shower-night.png"

    if family == "violent_rain_showers":
        return "violent-rain-shower-night.png"

    if family == "thunderstorm":
        return "thunderstorm-night.png"

    if family == "thunderstorm_with_hail":
        return "hail-night.png"

    if family == "snow":
        if code == 75 or weather.snowfall_cm >= 0.8:
            return "heavy-snow-night.png"
        return "snowing-night.png"

    if family == "snow_grains":
        return "snow-grains-night.png"

    if family == "snow_showers":
        return "snow-shower-night.png"

    if weather.snowfall_cm > 0:
        return "snowing-night.png"
    if weather.precip > 1.8 or weather.rain > 1.8 or weather.showers > 1.8:
        return "heavy-rain-night.png"
    if weather.has_active_precip:
        return "rainy-night.png"
    if weather.is_foggy:
        return "dense-fog-night.png"
    if weather.cloud >= 80:
        return "dark-cloudy-night.png"
    if weather.uses_snowy_ground:
        return "snowy-clear-night.png"
    return "clear-crescent-night.png"
