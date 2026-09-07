"""Wallpaper selection rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .weather import CLEAR_SKY_CONDITIONS, FOG_VISIBILITY_M, Weather, WeatherCondition

SPRING_MONTHS: frozenset[int] = frozenset({3, 4, 5})
SUMMER_MONTHS: frozenset[int] = frozenset({6, 7, 8})
AUTUMN_MONTHS: frozenset[int] = frozenset({9, 10, 11})
CHERRY_BLOSSOM_MONTHS: frozenset[int] = frozenset({3, 4})
MORNING_WINDOW = timedelta(hours=3)
DUSK_WINDOW = timedelta(hours=1)
GOLDEN_AFTERNOON_WINDOW = timedelta(hours=2)

WARM_DAY_MIN_TEMPERATURE_C = 22.0
WARM_NIGHT_MIN_TEMPERATURE_C = 16.0
CRISP_CLEAR_MAX_CLOUD_PERCENT = 15.0
GOLDEN_HOUR_MAX_CLOUD_PERCENT = 70.0
SPRING_SKY_MAX_CLOUD_PERCENT = 55.0
PARTLY_CLOUDY_MAX_CLOUD_PERCENT = 90.0
PARTLY_CLOUDY_MAX_LOW_CLOUD_PERCENT = 70.0
FIREFLY_MAX_CLOUD_PERCENT = 65.0
MIST_VISIBILITY_M = 5000.0
MIST_PROXY_LOW_CLOUD_PERCENT = 85.0
MIST_PROXY_HUMIDITY_PERCENT = 92.0
DRIZZLE_LOW_CLOUD_MIN_PERCENT = 75.0
MEASURED_CLEAR_MAX_CLOUD_PERCENT = 20.0
MEASURED_MAINLY_CLEAR_MAX_CLOUD_PERCENT = 65.0
HEAVY_RAIN_MIN_MM = 1.8
STRONG_RAIN_MIN_MM = 1.2
STEADY_RAIN_MIN_MM = 0.8
LIGHT_RAIN_MAX_MM = 0.4
HEAVY_SNOW_MIN_CM = 0.8
LIGHT_SNOW_MAX_CM = 0.2

WMO_DENSE_DRIZZLE_CODE = 55
WMO_SLIGHT_RAIN_CODE = 61
WMO_MODERATE_RAIN_CODE = 63
WMO_HEAVY_RAIN_CODE = 65
WMO_MODERATE_SNOW_CODE = 73
WMO_HEAVY_SNOW_CODE = 75
WMO_SLIGHT_HAIL_THUNDERSTORM_CODE = 96

CLEAR_OR_MAINLY_CLEAR_CONDITIONS: frozenset[WeatherCondition] = frozenset(
    {WeatherCondition.CLEAR, WeatherCondition.MAINLY_CLEAR}
)
DRY_VISIBILITY_OVERRIDE_CONDITIONS: frozenset[WeatherCondition] = frozenset(
    {
        WeatherCondition.CLEAR,
        WeatherCondition.MAINLY_CLEAR,
        WeatherCondition.PARTLY_CLOUDY,
        WeatherCondition.OVERCAST,
        WeatherCondition.FOG,
        WeatherCondition.UNKNOWN,
    }
)
DUSK_RAIN_CONDITIONS: frozenset[WeatherCondition] = frozenset(
    {
        WeatherCondition.DRIZZLE,
        WeatherCondition.RAIN,
        WeatherCondition.RAIN_SHOWERS,
        WeatherCondition.VIOLENT_RAIN_SHOWERS,
    }
)
SURFACE_STATE_SKY_CONDITIONS: frozenset[WeatherCondition] = frozenset(
    {
        WeatherCondition.CLEAR,
        WeatherCondition.MAINLY_CLEAR,
        WeatherCondition.PARTLY_CLOUDY,
        WeatherCondition.OVERCAST,
        WeatherCondition.UNKNOWN,
    }
)
SKY_SEVERITY: dict[WeatherCondition, int] = {
    WeatherCondition.CLEAR: 0,
    WeatherCondition.MAINLY_CLEAR: 1,
    WeatherCondition.PARTLY_CLOUDY: 2,
    WeatherCondition.OVERCAST: 3,
    WeatherCondition.UNKNOWN: -1,
}


@dataclass(frozen=True, slots=True)
class SelectionContext:
    weather: Weather
    selection_time: datetime

    @classmethod
    def from_weather(
        cls, weather: Weather, now: datetime | None = None
    ) -> SelectionContext:
        """Build a context from weather location time or an explicit override."""
        selection_time = weather.timestamp if now is None else now
        if selection_time.tzinfo is None:
            selection_time = selection_time.replace(tzinfo=weather.timestamp.tzinfo)
        return cls(weather=weather, selection_time=selection_time)

    @property
    def month(self) -> int:
        return self.selection_time.month

    @property
    def hour(self) -> int:
        return self.selection_time.hour

    @property
    def doy(self) -> int:
        return self.selection_time.timetuple().tm_yday

    @property
    def is_spring(self) -> bool:
        return self.month in SPRING_MONTHS

    @property
    def is_summer(self) -> bool:
        return self.month in SUMMER_MONTHS

    @property
    def is_autumn(self) -> bool:
        return self.month in AUTUMN_MONTHS

    @property
    def sunrise(self) -> datetime | None:
        if not self.weather.sunrises:
            return None
        return min(
            self.weather.sunrises,
            key=lambda sunrise: abs(sunrise - self.selection_time),
        )

    @property
    def is_morning(self) -> bool:
        sunrise = self.sunrise
        if sunrise is None:
            return False
        return sunrise <= self.selection_time < sunrise + MORNING_WINDOW

    @property
    def is_late_afternoon(self) -> bool:
        sunset = self.sunset
        if sunset is None:
            return False
        golden_end = sunset - DUSK_WINDOW
        return golden_end - GOLDEN_AFTERNOON_WINDOW <= self.selection_time < golden_end

    @property
    def sunset(self) -> datetime | None:
        if not self.weather.sunsets:
            return None
        return min(
            self.weather.sunsets,
            key=lambda sunset: abs(sunset - self.selection_time),
        )

    @property
    def is_dusk(self) -> bool:
        sunset = self.sunset
        if sunset is None:
            return False
        return sunset - DUSK_WINDOW <= self.selection_time < sunset + DUSK_WINDOW


def _select_rime_fog(context: SelectionContext) -> str | None:
    weather = context.weather
    if weather.condition is not WeatherCondition.RIME_FOG:
        return None
    if weather.is_day:
        return "rime-freezing-fog-day.png"
    return "rime-freezing-fog-night.png"


def _select_dry_visibility_override(context: SelectionContext) -> str | None:
    weather = context.weather
    if not (weather.is_dry and weather.condition in DRY_VISIBILITY_OVERRIDE_CONDITIONS):
        return None
    if weather.visibility_m <= FOG_VISIBILITY_M:
        if context.is_dusk:
            return "foggy-dusk.png"
        if weather.is_day:
            return "dense-fog-day.png"
        return "dense-fog-night.png"
    if (
        weather.is_day
        and context.is_morning
        and weather.visibility_m <= MIST_VISIBILITY_M
    ):
        return "pale-misty-morning.png"
    return None


def _measured_sky_condition(weather: Weather) -> WeatherCondition:
    if (
        weather.cloud > PARTLY_CLOUDY_MAX_CLOUD_PERCENT
        or weather.low_cloud > PARTLY_CLOUDY_MAX_LOW_CLOUD_PERCENT
    ):
        return WeatherCondition.OVERCAST
    if weather.cloud > MEASURED_MAINLY_CLEAR_MAX_CLOUD_PERCENT:
        return WeatherCondition.PARTLY_CLOUDY
    if weather.cloud > MEASURED_CLEAR_MAX_CLOUD_PERCENT:
        return WeatherCondition.MAINLY_CLEAR
    return WeatherCondition.CLEAR


def _effective_sky_condition(weather: Weather) -> WeatherCondition:
    measured = _measured_sky_condition(weather)
    if SKY_SEVERITY[weather.condition] >= SKY_SEVERITY[measured]:
        return weather.condition
    return measured


def _condition_with_cloud_upgrade(weather: Weather) -> WeatherCondition:
    if weather.condition not in SURFACE_STATE_SKY_CONDITIONS:
        return weather.condition
    if weather.condition is WeatherCondition.UNKNOWN and weather.has_active_precip:
        return weather.condition
    return _effective_sky_condition(weather)


def _uses_overcast_day_surface_scene(weather: Weather) -> bool:
    return _effective_sky_condition(weather) is WeatherCondition.OVERCAST


def _uses_cloudy_night_surface_scene(weather: Weather) -> bool:
    return _effective_sky_condition(weather) in {
        WeatherCondition.PARTLY_CLOUDY,
        WeatherCondition.OVERCAST,
    }


def _select_snow_cover(context: SelectionContext) -> str | None:
    weather = context.weather
    if not (
        weather.has_snow_cover
        and weather.is_dry
        and weather.condition in SURFACE_STATE_SKY_CONDITIONS
    ):
        return None

    if context.is_dusk:
        return "snowy-dusk.png"
    if weather.is_day:
        if _uses_overcast_day_surface_scene(weather):
            return "snowy-overcast-day.png"
        return "snowy-clear-day.png"
    if _uses_cloudy_night_surface_scene(weather):
        return "snowy-cloudy-night.png"
    return "snowy-clear-night.png"


def _select_post_rain(context: SelectionContext) -> str | None:
    weather = context.weather
    if not (
        weather.rain_recently
        and weather.is_dry
        and weather.condition in SURFACE_STATE_SKY_CONDITIONS
    ):
        return None

    if context.is_dusk:
        return "wet-dusk.png"
    if weather.is_day:
        if _uses_overcast_day_surface_scene(weather):
            return "wet-overcast-day.png"
        return "sunbreak-after-rain.png"
    if _uses_cloudy_night_surface_scene(weather):
        return "wet-cloudy-night.png"
    return "wet-clear-night.png"


def _measured_precip_intensity_mm(weather: Weather) -> float:
    return max(weather.precip, weather.rain, weather.showers)


def _select_dusk(context: SelectionContext) -> str | None:
    if not context.is_dusk:
        return None
    weather = context.weather
    condition = _condition_with_cloud_upgrade(weather)
    if condition is WeatherCondition.FOG:
        return "foggy-dusk.png"
    if condition is WeatherCondition.OVERCAST:
        return "cloudy-dusk.png"
    if condition in DUSK_RAIN_CONDITIONS:
        return "rainy-dusk.png"
    if condition in CLEAR_SKY_CONDITIONS:
        return "warm-dusk.png"
    return None


def select_wallpaper(context: SelectionContext) -> str:
    """Return the bundled wallpaper filename for these conditions."""
    rime_fog_pick = _select_rime_fog(context)
    if rime_fog_pick is not None:
        return rime_fog_pick

    visibility_pick = _select_dry_visibility_override(context)
    if visibility_pick is not None:
        return visibility_pick

    snow_cover_pick = _select_snow_cover(context)
    if snow_cover_pick is not None:
        return snow_cover_pick

    post_rain_pick = _select_post_rain(context)
    if post_rain_pick is not None:
        return post_rain_pick

    dusk_pick = _select_dusk(context)
    if dusk_pick is not None:
        return dusk_pick

    if context.weather.is_day:
        return _select_day(context)
    return _select_night(context)


def _select_day(context: SelectionContext) -> str:
    weather = context.weather
    condition = _condition_with_cloud_upgrade(weather)
    code = weather.raw_code

    # Clear and cloudy skies.
    if condition in CLEAR_OR_MAINLY_CLEAR_CONDITIONS:
        if weather.is_strong_wind:
            return "windy-clear-day.png"
        if context.is_morning:
            if context.is_spring:
                return "sunny-fresh-morning.png"
            return "sunny-morning.png"
        if context.is_late_afternoon:
            if context.is_autumn:
                return "maple-golden-hour.png"
            return "golden-afternoon.png"
        if context.is_spring:
            if context.month in CHERRY_BLOSSOM_MONTHS:
                if context.doy % 2 == 0:
                    return "cherry-blossom-clear-day.png"
                return "bright-blossom-day.png"
            return "clear-green-day.png"
        if context.is_summer and weather.temp >= WARM_DAY_MIN_TEMPERATURE_C:
            return "sunny-warm-day.png"
        if (
            condition is WeatherCondition.CLEAR
            and weather.cloud <= CRISP_CLEAR_MAX_CLOUD_PERCENT
        ):
            return "crisp-clear-day.png"
        return "bright-clear-day.png"

    if condition is WeatherCondition.PARTLY_CLOUDY:
        if context.is_late_afternoon and weather.cloud <= GOLDEN_HOUR_MAX_CLOUD_PERCENT:
            if context.is_autumn:
                return "maple-golden-hour.png"
            return "golden-afternoon.png"
        if context.is_spring and weather.cloud <= SPRING_SKY_MAX_CLOUD_PERCENT:
            return "clear-green-day.png"
        if (
            weather.cloud <= PARTLY_CLOUDY_MAX_CLOUD_PERCENT
            and weather.low_cloud <= PARTLY_CLOUDY_MAX_LOW_CLOUD_PERCENT
        ):
            return "sunny-partly-cloudy-day.png"
        return "cloudy-overcast-day.png"

    if condition is WeatherCondition.OVERCAST:
        if context.is_morning and (
            weather.visibility_m <= MIST_VISIBILITY_M
            or (
                weather.low_cloud >= MIST_PROXY_LOW_CLOUD_PERCENT
                and weather.humidity >= MIST_PROXY_HUMIDITY_PERCENT
            )
        ):
            return "pale-misty-morning.png"
        return "cloudy-overcast-day.png"

    # Visibility-specific conditions.
    if condition is WeatherCondition.FOG:
        if (
            context.is_morning
            and FOG_VISIBILITY_M < weather.visibility_m <= MIST_VISIBILITY_M
        ):
            return "pale-misty-morning.png"
        return "dense-fog-day.png"

    # Rain and drizzle.
    if condition is WeatherCondition.DRIZZLE:
        if (
            code == WMO_DENSE_DRIZZLE_CODE
            or weather.low_cloud >= DRIZZLE_LOW_CLOUD_MIN_PERCENT
        ):
            return "low-clouds-drizzle-day.png"
        return "broken-clouds-drizzle-day.png"

    if condition is WeatherCondition.FREEZING_DRIZZLE:
        return "freezing-drizzle-day.png"

    if condition is WeatherCondition.RAIN:
        measured_intensity = _measured_precip_intensity_mm(weather)
        if code == WMO_HEAVY_RAIN_CODE or measured_intensity >= HEAVY_RAIN_MIN_MM:
            return "heavy-rain-day.png"
        if measured_intensity >= STRONG_RAIN_MIN_MM:
            return "strong-rain-day.png"
        if code == WMO_MODERATE_RAIN_CODE or measured_intensity >= STEADY_RAIN_MIN_MM:
            return "steady-rain-day.png"
        return "light-rain-overcast-day.png"

    if condition is WeatherCondition.FREEZING_RAIN:
        return "icy-rain-overcast-day.png"

    if condition is WeatherCondition.RAIN_SHOWERS:
        return "rain-shower-day.png"

    if condition is WeatherCondition.VIOLENT_RAIN_SHOWERS:
        return "violent-rain-shower-day.png"

    # Snow and storms.
    if condition is WeatherCondition.THUNDERSTORM:
        return "thunderstorm-day.png"

    if condition is WeatherCondition.THUNDERSTORM_WITH_HAIL:
        if code == WMO_SLIGHT_HAIL_THUNDERSTORM_CODE:
            return "hail-day.png"
        return "thunderstorm-with-hail-day.png"

    if condition is WeatherCondition.SNOW:
        if code == WMO_HEAVY_SNOW_CODE or weather.snowfall_cm >= HEAVY_SNOW_MIN_CM:
            return "heavy-snow-day.png"
        if code == WMO_MODERATE_SNOW_CODE or weather.snowfall_cm > LIGHT_SNOW_MAX_CM:
            return "bright-snowfall-day.png"
        return "light-snow-day.png"

    if condition is WeatherCondition.SNOW_GRAINS:
        return "snow-grains-day.png"

    if condition is WeatherCondition.SNOW_SHOWERS:
        return "snow-shower-day.png"

    # Unknown-code fallbacks preserve measured-weather precedence.
    if weather.snowfall_cm >= HEAVY_SNOW_MIN_CM:
        return "heavy-snow-day.png"
    if weather.snowfall_cm > LIGHT_SNOW_MAX_CM:
        return "bright-snowfall-day.png"
    if weather.snowfall_cm > 0:
        return "light-snow-day.png"
    measured_intensity = _measured_precip_intensity_mm(weather)
    if measured_intensity >= HEAVY_RAIN_MIN_MM:
        return "heavy-rain-day.png"
    if measured_intensity >= STRONG_RAIN_MIN_MM:
        return "strong-rain-day.png"
    if measured_intensity >= STEADY_RAIN_MIN_MM:
        return "steady-rain-day.png"
    if weather.has_active_precip:
        if weather.low_cloud >= DRIZZLE_LOW_CLOUD_MIN_PERCENT:
            return "low-clouds-drizzle-day.png"
        return "light-rain-overcast-day.png"
    if context.is_morning and weather.is_foggy:
        return "pale-misty-morning.png"
    if _measured_sky_condition(weather) is WeatherCondition.OVERCAST:
        return "cloudy-overcast-day.png"
    return "bright-clear-day.png"


def _select_night(context: SelectionContext) -> str:
    weather = context.weather
    condition = _condition_with_cloud_upgrade(weather)
    code = weather.raw_code

    # Clear and cloudy skies.
    if condition in CLEAR_OR_MAINLY_CLEAR_CONDITIONS:
        if context.is_summer and weather.temp >= WARM_NIGHT_MIN_TEMPERATURE_C:
            return "fireflies-night.png"
        if context.is_autumn:
            return "full-moon-night.png"
        return "clear-crescent-night.png"

    if condition is WeatherCondition.PARTLY_CLOUDY:
        if (
            context.is_summer
            and weather.temp >= WARM_NIGHT_MIN_TEMPERATURE_C
            and weather.cloud <= FIREFLY_MAX_CLOUD_PERCENT
        ):
            return "fireflies-night.png"
        return "partly-cloudy-night.png"

    if condition is WeatherCondition.OVERCAST:
        return "dark-cloudy-night.png"

    # Visibility-specific conditions.
    if condition is WeatherCondition.FOG:
        return "dense-fog-night.png"

    # Rain and drizzle.
    if condition is WeatherCondition.DRIZZLE:
        return "drizzle-night.png"

    if condition is WeatherCondition.FREEZING_DRIZZLE:
        return "freezing-drizzle-night.png"

    if condition is WeatherCondition.RAIN:
        measured_intensity = _measured_precip_intensity_mm(weather)
        if code == WMO_HEAVY_RAIN_CODE or measured_intensity >= HEAVY_RAIN_MIN_MM:
            return "heavy-rain-night.png"
        if code == WMO_SLIGHT_RAIN_CODE and measured_intensity <= LIGHT_RAIN_MAX_MM:
            return "light-rain-night.png"
        return "rainy-night.png"

    if condition is WeatherCondition.FREEZING_RAIN:
        return "freezing-rain-night.png"

    if condition is WeatherCondition.RAIN_SHOWERS:
        return "rain-shower-night.png"

    if condition is WeatherCondition.VIOLENT_RAIN_SHOWERS:
        return "violent-rain-shower-night.png"

    # Snow and storms.
    if condition is WeatherCondition.THUNDERSTORM:
        return "thunderstorm-night.png"

    if condition is WeatherCondition.THUNDERSTORM_WITH_HAIL:
        return "hail-night.png"

    if condition is WeatherCondition.SNOW:
        if code == WMO_HEAVY_SNOW_CODE or weather.snowfall_cm >= HEAVY_SNOW_MIN_CM:
            return "heavy-snow-night.png"
        return "snowing-night.png"

    if condition is WeatherCondition.SNOW_GRAINS:
        return "snow-grains-night.png"

    if condition is WeatherCondition.SNOW_SHOWERS:
        return "snow-shower-night.png"

    # Unknown-code fallbacks preserve measured-weather precedence.
    if weather.snowfall_cm >= HEAVY_SNOW_MIN_CM:
        return "heavy-snow-night.png"
    if weather.snowfall_cm > 0:
        return "snowing-night.png"
    measured_intensity = _measured_precip_intensity_mm(weather)
    if measured_intensity >= HEAVY_RAIN_MIN_MM:
        return "heavy-rain-night.png"
    if weather.has_active_precip:
        if measured_intensity <= LIGHT_RAIN_MAX_MM:
            return "light-rain-night.png"
        return "rainy-night.png"
    if _measured_sky_condition(weather) is WeatherCondition.OVERCAST:
        return "dark-cloudy-night.png"
    return "clear-crescent-night.png"
