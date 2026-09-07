"""Verify wallpaper selection and bundled assets."""

from __future__ import annotations

import ast
import hashlib
import re
import struct
import unittest
from datetime import datetime, timedelta

from _support import PROJECT_ROOT

from kanagawa_cat.selection import SelectionContext, select_wallpaper
from kanagawa_cat.weather import Weather, weather_code_condition

WALLPAPER_DIR = PROJECT_ROOT / "wallpapers"
SELECTION_SOURCE = PROJECT_ROOT / "src/kanagawa_cat/selection.py"


def make_weather(
    *,
    timestamp: datetime | None = None,
    sunrise: datetime | None = None,
    sunrises: tuple[datetime, ...] | None = None,
    sunset: datetime | None = None,
    sunsets: tuple[datetime, ...] | None = None,
    code: int = 0,
    is_day: bool = True,
    temp: float = 15.0,
    cloud: float = 10.0,
    low_cloud: float = 10.0,
    visibility_m: float = 100_000.0,
    humidity: float = 50.0,
    wind_kmh: float = 5.0,
    gust_kmh: float = 8.0,
    precip: float = 0.0,
    rain: float = 0.0,
    showers: float = 0.0,
    snowfall_cm: float = 0.0,
    snow_depth_m: float = 0.0,
    rain_recently: bool = False,
) -> Weather:
    return Weather(
        timestamp=timestamp or datetime.fromisoformat("2026-04-10T12:00+09:00"),
        raw_code=code,
        condition=weather_code_condition(code),
        is_day=is_day,
        sunrises=(
            (sunrise,) if sunrises is None and sunrise is not None else sunrises or ()
        ),
        sunsets=(sunset,) if sunsets is None and sunset is not None else sunsets or (),
        temp=temp,
        cloud=cloud,
        low_cloud=low_cloud,
        visibility_m=visibility_m,
        humidity=humidity,
        wind_kmh=wind_kmh,
        gust_kmh=gust_kmh,
        precip=precip,
        rain=rain,
        showers=showers,
        snowfall_cm=snowfall_cm,
        snow_depth_m=snow_depth_m,
        rain_recently=rain_recently,
    )


def pick(weather: Weather) -> str:
    return select_wallpaper(SelectionContext.from_weather(weather))


def referenced_png_literals() -> set[str]:
    tree = ast.parse(SELECTION_SOURCE.read_text(encoding="utf-8"))
    selectors = (
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and (node.name == "select_wallpaper" or node.name.startswith("_select_"))
    )
    return {
        child.value
        for selector in selectors
        for child in ast.walk(selector)
        if isinstance(child, ast.Constant)
        and isinstance(child.value, str)
        and child.value.endswith(".png")
    }


class SelectionTests(unittest.TestCase):
    def test_representative_weather_time_and_season_scenarios(self) -> None:
        cases = [
            (
                "spring morning",
                make_weather(
                    timestamp=datetime.fromisoformat("2026-04-10T08:00+09:00"),
                    sunrise=datetime.fromisoformat("2026-04-10T06:00+09:00"),
                ),
                "sunny-fresh-morning.png",
            ),
            (
                "summer night",
                make_weather(
                    timestamp=datetime.fromisoformat("2026-07-10T01:00+09:00"),
                    is_day=False,
                    temp=20.0,
                ),
                "fireflies-night.png",
            ),
            (
                "autumn golden hour",
                make_weather(
                    timestamp=datetime.fromisoformat("2026-09-10T17:00+09:00"),
                    sunset=datetime.fromisoformat("2026-09-10T20:00+09:00"),
                ),
                "maple-golden-hour.png",
            ),
            (
                "clear winter day with snowy ground",
                make_weather(
                    timestamp=datetime.fromisoformat("2026-01-10T12:00+09:00"),
                    snow_depth_m=0.01,
                ),
                "snowy-clear-day.png",
            ),
            (
                "fog",
                make_weather(code=45, visibility_m=500.0),
                "dense-fog-day.png",
            ),
            (
                "strong rain",
                make_weather(code=63, precip=1.2, rain=1.2),
                "strong-rain-day.png",
            ),
            (
                "heavy rain",
                make_weather(code=65, precip=2.0, rain=2.0),
                "heavy-rain-day.png",
            ),
            (
                "snow night",
                make_weather(
                    timestamp=datetime.fromisoformat("2026-01-10T22:00+09:00"),
                    code=75,
                    is_day=False,
                    temp=-3.0,
                    snowfall_cm=1.0,
                ),
                "heavy-snow-night.png",
            ),
            (
                "thunderstorm",
                make_weather(code=95, precip=1.0),
                "thunderstorm-day.png",
            ),
            (
                "slight hail by day",
                make_weather(code=96, precip=1.0),
                "hail-day.png",
            ),
            (
                "heavy hail by day",
                make_weather(code=99, precip=2.0),
                "thunderstorm-with-hail-day.png",
            ),
            (
                "hail by night",
                make_weather(
                    timestamp=datetime.fromisoformat("2026-07-10T23:00+09:00"),
                    code=96,
                    is_day=False,
                    precip=1.0,
                ),
                "hail-night.png",
            ),
            (
                "wind",
                make_weather(wind_kmh=40.0),
                "windy-clear-day.png",
            ),
            (
                "recent rain",
                make_weather(code=1, cloud=30.0, rain_recently=True),
                "sunbreak-after-rain.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_wmo_sky_severity_is_a_minimum_measurements_can_upgrade(self) -> None:
        day = datetime.fromisoformat("2026-01-10T12:00+09:00")
        cases = [
            (
                "mainly clear measured boundary",
                make_weather(timestamp=day, cloud=65.0),
                "bright-clear-day.png",
            ),
            (
                "partly cloudy immediately above boundary",
                make_weather(timestamp=day, cloud=65.01),
                "sunny-partly-cloudy-day.png",
            ),
            (
                "partly cloudy measured boundary",
                make_weather(timestamp=day, cloud=90.0, low_cloud=70.0),
                "sunny-partly-cloudy-day.png",
            ),
            (
                "total cloud immediately above overcast boundary",
                make_weather(timestamp=day, cloud=90.01, low_cloud=70.0),
                "cloudy-overcast-day.png",
            ),
            (
                "low cloud immediately above overcast boundary",
                make_weather(timestamp=day, cloud=20.0, low_cloud=70.01),
                "cloudy-overcast-day.png",
            ),
            (
                "WMO partly cloudy is not downgraded",
                make_weather(timestamp=day, code=2, cloud=10.0, low_cloud=10.0),
                "sunny-partly-cloudy-day.png",
            ),
            (
                "WMO overcast is not downgraded",
                make_weather(timestamp=day, code=3, cloud=10.0, low_cloud=10.0),
                "cloudy-overcast-day.png",
            ),
            (
                "unknown WMO uses measured partly cloudy tier",
                make_weather(timestamp=day, code=123, cloud=65.01),
                "sunny-partly-cloudy-day.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_cloud_upgrade_is_consistent_across_contexts(self) -> None:
        day = datetime.fromisoformat("2026-01-10T12:00+09:00")
        night = datetime.fromisoformat("2026-01-10T01:00+09:00")
        dusk = datetime.fromisoformat("2026-01-10T18:00+09:00")
        cases = [
            (
                "ordinary night",
                make_weather(
                    timestamp=night,
                    is_day=False,
                    cloud=65.01,
                ),
                "partly-cloudy-night.png",
            ),
            (
                "overcast dusk",
                make_weather(
                    timestamp=dusk,
                    sunset=dusk,
                    cloud=90.01,
                ),
                "cloudy-dusk.png",
            ),
            (
                "wet night",
                make_weather(
                    timestamp=night,
                    is_day=False,
                    cloud=65.01,
                    rain_recently=True,
                ),
                "wet-cloudy-night.png",
            ),
            (
                "snow-covered day",
                make_weather(
                    timestamp=day,
                    cloud=90.01,
                    snow_depth_m=0.01,
                ),
                "snowy-overcast-day.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_post_rain_day_cloud_boundaries(self) -> None:
        noon = datetime.fromisoformat("2026-06-10T12:00+09:00")
        cases = [
            (
                "reported 86 percent cloud case",
                make_weather(
                    timestamp=noon,
                    code=2,
                    cloud=86.0,
                    low_cloud=39.0,
                    rain_recently=True,
                ),
                "sunbreak-after-rain.png",
            ),
            (
                "partly cloudy bounds",
                make_weather(
                    timestamp=noon,
                    code=2,
                    cloud=90.0,
                    low_cloud=70.0,
                    rain_recently=True,
                ),
                "sunbreak-after-rain.png",
            ),
            (
                "total cloud above bound",
                make_weather(
                    timestamp=noon,
                    code=2,
                    cloud=90.01,
                    low_cloud=70.0,
                    rain_recently=True,
                ),
                "wet-overcast-day.png",
            ),
            (
                "low cloud above bound",
                make_weather(
                    timestamp=noon,
                    code=2,
                    cloud=90.0,
                    low_cloud=70.01,
                    rain_recently=True,
                ),
                "wet-overcast-day.png",
            ),
            (
                "overcast condition",
                make_weather(
                    timestamp=noon,
                    code=3,
                    cloud=70.0,
                    rain_recently=True,
                ),
                "wet-overcast-day.png",
            ),
            (
                "unknown partly cloudy",
                make_weather(
                    timestamp=noon,
                    code=123,
                    cloud=79.99,
                    rain_recently=True,
                ),
                "sunbreak-after-rain.png",
            ),
            (
                "unknown low cloud above overcast bound",
                make_weather(
                    timestamp=noon,
                    code=123,
                    cloud=79.99,
                    low_cloud=70.01,
                    rain_recently=True,
                ),
                "wet-overcast-day.png",
            ),
            (
                "unknown remains partly cloudy at 80 percent",
                make_weather(
                    timestamp=noon,
                    code=123,
                    cloud=80.0,
                    rain_recently=True,
                ),
                "sunbreak-after-rain.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_post_rain_time_and_specific_weather_precedence(self) -> None:
        dusk = datetime.fromisoformat("2026-04-10T19:00+09:00")
        night = datetime.fromisoformat("2026-07-10T01:00+09:00")
        cases = [
            (
                "dusk even when API reports night",
                make_weather(
                    timestamp=dusk,
                    sunset=dusk,
                    is_day=False,
                    rain_recently=True,
                ),
                "wet-dusk.png",
            ),
            (
                "clear night",
                make_weather(
                    timestamp=night,
                    code=1,
                    is_day=False,
                    rain_recently=True,
                ),
                "wet-clear-night.png",
            ),
            (
                "partly cloudy night",
                make_weather(
                    timestamp=night,
                    code=2,
                    is_day=False,
                    rain_recently=True,
                ),
                "wet-cloudy-night.png",
            ),
            (
                "overcast night",
                make_weather(
                    timestamp=night,
                    code=3,
                    is_day=False,
                    rain_recently=True,
                ),
                "wet-cloudy-night.png",
            ),
            (
                "dense fog remains specific",
                make_weather(
                    code=45,
                    visibility_m=500.0,
                    rain_recently=True,
                ),
                "dense-fog-day.png",
            ),
            (
                "active rain remains specific",
                make_weather(
                    code=61,
                    precip=0.2,
                    rain=0.2,
                    rain_recently=True,
                ),
                "light-rain-overcast-day.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_snow_cover_uses_depth_instead_of_temperature(self) -> None:
        winter_noon = datetime.fromisoformat("2026-01-10T12:00+09:00")
        cases = [
            (
                "cold without snow cover",
                make_weather(
                    timestamp=winter_noon,
                    temp=-10.0,
                    snow_depth_m=0.0099,
                ),
                "crisp-clear-day.png",
            ),
            (
                "snow depth boundary",
                make_weather(
                    timestamp=winter_noon,
                    temp=10.0,
                    snow_depth_m=0.01,
                ),
                "snowy-clear-day.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_snow_cover_matrix_and_specific_weather_precedence(self) -> None:
        morning = datetime.fromisoformat("2026-01-10T08:00+09:00")
        noon = datetime.fromisoformat("2026-01-10T12:00+09:00")
        dusk = datetime.fromisoformat("2026-01-10T17:00+09:00")
        night = datetime.fromisoformat("2026-01-10T01:00+09:00")
        cases = [
            (
                "clear morning",
                make_weather(timestamp=morning, snow_depth_m=0.01),
                "snowy-clear-day.png",
            ),
            (
                "partly cloudy day",
                make_weather(
                    timestamp=noon,
                    code=2,
                    cloud=90.0,
                    low_cloud=70.0,
                    snow_depth_m=0.01,
                ),
                "snowy-clear-day.png",
            ),
            (
                "partly cloudy beyond bound",
                make_weather(
                    timestamp=noon,
                    code=2,
                    cloud=90.01,
                    low_cloud=70.0,
                    snow_depth_m=0.01,
                ),
                "snowy-overcast-day.png",
            ),
            (
                "overcast day",
                make_weather(
                    timestamp=noon,
                    code=3,
                    snow_depth_m=0.01,
                ),
                "snowy-overcast-day.png",
            ),
            (
                "dusk",
                make_weather(timestamp=dusk, sunset=dusk, snow_depth_m=0.01),
                "snowy-dusk.png",
            ),
            (
                "clear night",
                make_weather(
                    timestamp=night,
                    code=1,
                    is_day=False,
                    snow_depth_m=0.01,
                ),
                "snowy-clear-night.png",
            ),
            (
                "partly cloudy night",
                make_weather(
                    timestamp=night,
                    code=2,
                    is_day=False,
                    snow_depth_m=0.01,
                ),
                "snowy-cloudy-night.png",
            ),
            (
                "snow cover precedes recent rain",
                make_weather(
                    timestamp=noon,
                    snow_depth_m=0.01,
                    rain_recently=True,
                ),
                "snowy-clear-day.png",
            ),
            (
                "dense fog remains specific",
                make_weather(
                    timestamp=noon,
                    visibility_m=500.0,
                    snow_depth_m=0.01,
                ),
                "dense-fog-day.png",
            ),
            (
                "active snowfall remains specific",
                make_weather(
                    timestamp=noon,
                    code=73,
                    snowfall_cm=0.2,
                    snow_depth_m=0.01,
                ),
                "bright-snowfall-day.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_mist_drizzle_and_firefly_proxy_boundaries(self) -> None:
        morning = datetime.fromisoformat("2026-06-10T08:00+09:00")
        night = datetime.fromisoformat("2026-07-10T01:00+09:00")
        cases = [
            (
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    code=3,
                    low_cloud=85.0,
                    humidity=92.0,
                ),
                "pale-misty-morning.png",
            ),
            (
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    code=3,
                    low_cloud=84.99,
                    humidity=92.0,
                ),
                "cloudy-overcast-day.png",
            ),
            (make_weather(code=51, low_cloud=75.0), "low-clouds-drizzle-day.png"),
            (
                make_weather(code=51, low_cloud=74.99),
                "broken-clouds-drizzle-day.png",
            ),
            (
                make_weather(
                    timestamp=night,
                    code=2,
                    is_day=False,
                    temp=16.0,
                    cloud=65.0,
                ),
                "fireflies-night.png",
            ),
            (
                make_weather(
                    timestamp=night,
                    code=2,
                    is_day=False,
                    temp=16.0,
                    cloud=65.01,
                ),
                "partly-cloudy-night.png",
            ),
        ]

        for weather, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(pick(weather), expected)

    def test_direct_visibility_consistently_refines_dry_sky_conditions(self) -> None:
        morning = datetime.fromisoformat("2026-06-10T08:00+09:00")
        dusk = datetime.fromisoformat("2026-04-10T19:00+09:00")
        cases = [
            (
                "dense visibility boundary",
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    visibility_m=1_000.0,
                ),
                "dense-fog-day.png",
            ),
            (
                "partly cloudy above dense boundary",
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    code=2,
                    visibility_m=1_000.01,
                ),
                "pale-misty-morning.png",
            ),
            (
                "mist visibility boundary",
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    visibility_m=5_000.0,
                ),
                "pale-misty-morning.png",
            ),
            (
                "above mist visibility boundary",
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    visibility_m=5_000.01,
                ),
                "sunny-morning.png",
            ),
            (
                "visibility precedes recent rain",
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    visibility_m=4_000.0,
                    rain_recently=True,
                ),
                "pale-misty-morning.png",
            ),
            (
                "dense visibility uses dusk variant",
                make_weather(
                    timestamp=dusk,
                    sunset=dusk,
                    visibility_m=1_000.0,
                ),
                "foggy-dusk.png",
            ),
            (
                "active rain is not overridden",
                make_weather(
                    code=61,
                    visibility_m=500.0,
                    precip=0.2,
                    rain=0.2,
                ),
                "light-rain-overcast-day.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_low_cloud_humidity_proxy_is_restricted_to_morning_fallbacks(
        self,
    ) -> None:
        morning = datetime.fromisoformat("2026-06-10T08:00+09:00")
        night = datetime.fromisoformat("2026-06-10T01:00+09:00")
        cases = [
            (
                "clear WMO upgrades to overcast mist fallback",
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    low_cloud=90.0,
                    humidity=92.0,
                ),
                "pale-misty-morning.png",
            ),
            (
                "partly cloudy WMO upgrades to overcast mist fallback",
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    code=2,
                    cloud=50.0,
                    low_cloud=90.0,
                    humidity=92.0,
                ),
                "pale-misty-morning.png",
            ),
            (
                "overcast morning uses mist proxy",
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    code=3,
                    low_cloud=85.0,
                    humidity=92.0,
                ),
                "pale-misty-morning.png",
            ),
            (
                "unknown morning uses fog proxy",
                make_weather(
                    timestamp=morning,
                    sunrise=morning,
                    code=123,
                    low_cloud=90.0,
                    humidity=92.0,
                ),
                "pale-misty-morning.png",
            ),
            (
                "unknown night uses cloud upgrade rather than mist proxy",
                make_weather(
                    timestamp=night,
                    code=123,
                    is_day=False,
                    low_cloud=90.0,
                    humidity=92.0,
                ),
                "dark-cloudy-night.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_rime_fog_remains_specific_at_dusk_and_visibility_boundary(self) -> None:
        dusk = datetime.fromisoformat("2026-04-10T19:00+09:00")
        cases = [
            (
                make_weather(
                    timestamp=dusk,
                    sunset=dusk,
                    code=48,
                    visibility_m=1_000.0,
                ),
                "rime-freezing-fog-day.png",
            ),
            (
                make_weather(
                    timestamp=dusk,
                    sunset=dusk,
                    code=48,
                    visibility_m=1_000.01,
                ),
                "rime-freezing-fog-day.png",
            ),
            (
                make_weather(
                    timestamp=dusk,
                    sunset=dusk,
                    code=48,
                    is_day=False,
                    visibility_m=500.0,
                ),
                "rime-freezing-fog-night.png",
            ),
        ]

        for weather, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(pick(weather), expected)

    def test_wmo_rain_intensity_is_a_minimum_measurements_can_upgrade(self) -> None:
        night = datetime.fromisoformat("2026-06-10T01:00+09:00")
        cases = [
            ("slight day", make_weather(code=61), "light-rain-overcast-day.png"),
            (
                "below steady boundary",
                make_weather(code=61, precip=0.7999),
                "light-rain-overcast-day.png",
            ),
            (
                "below strong boundary",
                make_weather(code=61, precip=1.1999),
                "steady-rain-day.png",
            ),
            (
                "below heavy boundary",
                make_weather(code=61, precip=1.7999),
                "strong-rain-day.png",
            ),
            (
                "moderate day minimum",
                make_weather(code=63, precip=0.2),
                "steady-rain-day.png",
            ),
            (
                "rain field upgrades to steady",
                make_weather(code=61, rain=0.8),
                "steady-rain-day.png",
            ),
            (
                "showers field upgrades to strong",
                make_weather(code=61, showers=1.2),
                "strong-rain-day.png",
            ),
            (
                "generic precipitation upgrades to heavy",
                make_weather(code=61, precip=1.8),
                "heavy-rain-day.png",
            ),
            ("heavy WMO minimum", make_weather(code=65), "heavy-rain-day.png"),
            (
                "slight night at light boundary",
                make_weather(
                    timestamp=night,
                    code=61,
                    is_day=False,
                    precip=0.4,
                ),
                "light-rain-night.png",
            ),
            (
                "slight night upgraded above light boundary",
                make_weather(
                    timestamp=night,
                    code=61,
                    is_day=False,
                    precip=0.4001,
                ),
                "rainy-night.png",
            ),
            (
                "moderate night minimum",
                make_weather(timestamp=night, code=63, is_day=False),
                "rainy-night.png",
            ),
            (
                "heavy WMO night minimum",
                make_weather(timestamp=night, code=65, is_day=False),
                "heavy-rain-night.png",
            ),
            (
                "rain field upgrades night to heavy",
                make_weather(
                    timestamp=night,
                    code=61,
                    is_day=False,
                    rain=1.8,
                ),
                "heavy-rain-night.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_unknown_wmo_uses_consistent_measured_rain_tiers(self) -> None:
        night = datetime.fromisoformat("2026-06-10T01:00+09:00")
        cases = [
            (
                "generic precipitation steady boundary",
                make_weather(code=123, precip=0.8),
                "steady-rain-day.png",
            ),
            (
                "rain strong boundary",
                make_weather(code=123, rain=1.2),
                "strong-rain-day.png",
            ),
            (
                "showers heavy boundary",
                make_weather(code=123, showers=1.8),
                "heavy-rain-day.png",
            ),
            (
                "showers use steady tier",
                make_weather(code=123, showers=1.0),
                "steady-rain-day.png",
            ),
            (
                "light unknown rain at night",
                make_weather(
                    timestamp=night,
                    code=123,
                    is_day=False,
                    rain=0.2,
                ),
                "light-rain-night.png",
            ),
            (
                "steady unknown rain at night",
                make_weather(
                    timestamp=night,
                    code=123,
                    is_day=False,
                    showers=0.8,
                ),
                "rainy-night.png",
            ),
            (
                "heavy unknown rain at night",
                make_weather(
                    timestamp=night,
                    code=123,
                    is_day=False,
                    precip=1.8,
                ),
                "heavy-rain-night.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_wmo_snow_intensity_is_a_minimum_measurements_can_upgrade(self) -> None:
        night = datetime.fromisoformat("2026-01-10T01:00+09:00")
        cases = [
            (
                "slight at light boundary",
                make_weather(code=71, snowfall_cm=0.2),
                "light-snow-day.png",
            ),
            (
                "slight upgraded above light boundary",
                make_weather(code=71, snowfall_cm=0.2001),
                "bright-snowfall-day.png",
            ),
            (
                "moderate WMO minimum",
                make_weather(code=73, snowfall_cm=0.1),
                "bright-snowfall-day.png",
            ),
            (
                "moderate upgraded at heavy boundary",
                make_weather(code=73, snowfall_cm=0.8),
                "heavy-snow-day.png",
            ),
            (
                "heavy WMO minimum",
                make_weather(code=75),
                "heavy-snow-day.png",
            ),
            (
                "slight night",
                make_weather(
                    timestamp=night,
                    code=71,
                    is_day=False,
                    snowfall_cm=0.79,
                ),
                "snowing-night.png",
            ),
            (
                "slight night upgraded to heavy",
                make_weather(
                    timestamp=night,
                    code=71,
                    is_day=False,
                    snowfall_cm=0.8,
                ),
                "heavy-snow-night.png",
            ),
            (
                "heavy WMO night minimum",
                make_weather(timestamp=night, code=75, is_day=False),
                "heavy-snow-night.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_unknown_wmo_uses_consistent_measured_snowfall_tiers(self) -> None:
        night = datetime.fromisoformat("2026-01-10T01:00+09:00")
        cases = [
            (
                "light boundary",
                make_weather(code=123, snowfall_cm=0.2),
                "light-snow-day.png",
            ),
            (
                "above light boundary",
                make_weather(code=123, snowfall_cm=0.2001),
                "bright-snowfall-day.png",
            ),
            (
                "heavy boundary",
                make_weather(code=123, snowfall_cm=0.8),
                "heavy-snow-day.png",
            ),
            (
                "night below heavy boundary",
                make_weather(
                    timestamp=night,
                    code=123,
                    is_day=False,
                    snowfall_cm=0.7999,
                ),
                "snowing-night.png",
            ),
            (
                "night heavy boundary",
                make_weather(
                    timestamp=night,
                    code=123,
                    is_day=False,
                    snowfall_cm=0.8,
                ),
                "heavy-snow-night.png",
            ),
        ]

        for label, weather, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(pick(weather), expected)

    def test_sunrise_defines_exact_three_hour_morning_window(self) -> None:
        sunrise = datetime.fromisoformat("2026-04-10T06:30+09:00")
        weather = make_weather(timestamp=sunrise, sunrise=sunrise)
        cases = [
            (datetime.fromisoformat("2026-04-10T06:29+09:00"), False),
            (datetime.fromisoformat("2026-04-10T06:30+09:00"), True),
            (datetime.fromisoformat("2026-04-10T09:29+09:00"), True),
            (datetime.fromisoformat("2026-04-10T09:30+09:00"), False),
        ]

        for selection_time, expected in cases:
            with self.subTest(selection_time=selection_time):
                context = SelectionContext.from_weather(weather, selection_time)
                self.assertIs(context.is_morning, expected)

    def test_morning_window_can_cross_midnight(self) -> None:
        sunrise = datetime.fromisoformat("2026-04-10T23:30+09:00")
        timestamp = datetime.fromisoformat("2026-04-11T00:15+09:00")
        context = SelectionContext.from_weather(
            make_weather(timestamp=timestamp, sunrise=sunrise)
        )

        self.assertTrue(context.is_morning)

    def test_missing_sunrise_disables_morning_selection(self) -> None:
        timestamp = datetime.fromisoformat("2026-04-10T08:00+09:00")
        context = SelectionContext.from_weather(make_weather(timestamp=timestamp))

        self.assertFalse(context.is_morning)

    def test_sunset_defines_exact_two_hour_golden_afternoon_window(self) -> None:
        sunset = datetime.fromisoformat("2026-09-10T20:00+09:00")
        weather = make_weather(timestamp=sunset, sunset=sunset)
        cases = [
            (datetime.fromisoformat("2026-09-10T16:59+09:00"), False),
            (datetime.fromisoformat("2026-09-10T17:00+09:00"), True),
            (datetime.fromisoformat("2026-09-10T18:59+09:00"), True),
            (datetime.fromisoformat("2026-09-10T19:00+09:00"), False),
        ]

        for selection_time, expected in cases:
            with self.subTest(selection_time=selection_time):
                context = SelectionContext.from_weather(weather, selection_time)
                self.assertIs(context.is_late_afternoon, expected)

        golden_context = SelectionContext.from_weather(
            weather, datetime.fromisoformat("2026-09-10T17:00+09:00")
        )
        self.assertEqual(select_wallpaper(golden_context), "maple-golden-hour.png")

    def test_golden_afternoon_window_can_cross_midnight(self) -> None:
        sunset = datetime.fromisoformat("2026-09-11T01:30+09:00")
        timestamp = datetime.fromisoformat("2026-09-10T23:00+09:00")
        context = SelectionContext.from_weather(
            make_weather(timestamp=timestamp, sunset=sunset)
        )

        self.assertTrue(context.is_late_afternoon)

    def test_sunset_defines_exact_dusk_window(self) -> None:
        sunset = datetime.fromisoformat("2026-04-10T18:30+09:00")
        weather = make_weather(timestamp=sunset, sunset=sunset)
        cases = [
            (datetime.fromisoformat("2026-04-10T17:29+09:00"), False),
            (datetime.fromisoformat("2026-04-10T17:30+09:00"), True),
            (datetime.fromisoformat("2026-04-10T19:29+09:00"), True),
            (datetime.fromisoformat("2026-04-10T19:30+09:00"), False),
        ]

        for selection_time, expected in cases:
            with self.subTest(selection_time=selection_time):
                context = SelectionContext.from_weather(weather, selection_time)
                self.assertIs(context.is_dusk, expected)

    def test_dusk_window_can_cross_midnight(self) -> None:
        sunset = datetime.fromisoformat("2026-04-10T23:30+09:00")
        timestamp = datetime.fromisoformat("2026-04-11T00:15+09:00")
        context = SelectionContext.from_weather(
            make_weather(timestamp=timestamp, sunset=sunset, is_day=False)
        )

        self.assertTrue(context.is_dusk)
        self.assertEqual(select_wallpaper(context), "warm-dusk.png")

    def test_missing_sunset_disables_dusk_selection(self) -> None:
        timestamp = datetime.fromisoformat("2026-04-10T18:30+09:00")
        context = SelectionContext.from_weather(make_weather(timestamp=timestamp))

        self.assertFalse(context.is_late_afternoon)
        self.assertFalse(context.is_dusk)

    def test_context_uses_weather_location_time_and_explicit_override(self) -> None:
        weather = make_weather(
            timestamp=datetime.fromisoformat("2026-12-31T23:30+09:00")
        )

        location_context = SelectionContext.from_weather(weather)
        override_context = SelectionContext.from_weather(
            weather, datetime.fromisoformat("2027-03-01T06:15-05:00")
        )

        self.assertEqual(
            (location_context.month, location_context.hour, location_context.doy),
            (12, 23, 365),
        )
        self.assertEqual(
            (override_context.month, override_context.hour, override_context.doy),
            (3, 6, 60),
        )
        self.assertEqual(
            override_context.selection_time.utcoffset(), timedelta(hours=-5)
        )

    def test_naive_override_uses_weather_location_timezone(self) -> None:
        timestamp = datetime.fromisoformat("2026-04-10T18:30+09:00")
        weather = make_weather(timestamp=timestamp, sunset=timestamp)

        context = SelectionContext.from_weather(weather, datetime(2026, 4, 10, 17, 30))

        self.assertEqual(context.selection_time.utcoffset(), timedelta(hours=9))
        self.assertTrue(context.is_dusk)

    def test_override_uses_nearest_available_solar_events(self) -> None:
        weather_time = datetime.fromisoformat("2026-04-10T12:00+09:00")
        first_sunrise = datetime.fromisoformat("2026-04-10T06:00+09:00")
        second_sunrise = datetime.fromisoformat("2026-04-11T06:02+09:00")
        first_sunset = datetime.fromisoformat("2026-04-10T18:00+09:00")
        second_sunset = datetime.fromisoformat("2026-04-11T18:02+09:00")
        weather = make_weather(
            timestamp=weather_time,
            sunrises=(first_sunrise, second_sunrise),
            sunsets=(first_sunset, second_sunset),
        )

        morning_context = SelectionContext.from_weather(weather, second_sunrise)
        dusk_context = SelectionContext.from_weather(weather, second_sunset)

        self.assertEqual(morning_context.sunrise, second_sunrise)
        self.assertTrue(morning_context.is_morning)
        self.assertEqual(dusk_context.sunset, second_sunset)
        self.assertTrue(dusk_context.is_dusk)
        self.assertEqual(select_wallpaper(dusk_context), "warm-dusk.png")

    def test_daylight_comes_from_weather_even_with_override(self) -> None:
        weather = make_weather(is_day=False)
        context = SelectionContext.from_weather(
            weather, datetime.fromisoformat("2027-07-01T12:00+00:00")
        )
        self.assertEqual(select_wallpaper(context), "clear-crescent-night.png")

    def test_dusk_uses_sunset_window_even_when_api_reports_night(self) -> None:
        timestamp = datetime.fromisoformat("2026-04-10T19:00+09:00")
        sunset = datetime.fromisoformat("2026-04-10T18:30+09:00")
        cases = [
            (
                make_weather(timestamp=timestamp, sunset=sunset, is_day=False),
                "warm-dusk.png",
            ),
            (
                make_weather(
                    timestamp=timestamp,
                    sunset=sunset,
                    code=61,
                    is_day=False,
                    precip=0.5,
                    rain=0.5,
                ),
                "rainy-dusk.png",
            ),
            (
                make_weather(
                    timestamp=timestamp,
                    sunset=sunset,
                    code=45,
                    is_day=False,
                    precip=0.2,
                ),
                "foggy-dusk.png",
            ),
        ]

        for weather, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(pick(weather), expected)


class WallpaperAssetTests(unittest.TestCase):
    def test_every_wallpaper_is_referenced_by_the_selector(self) -> None:
        actual = {path.name for path in WALLPAPER_DIR.glob("*.png")}
        referenced = referenced_png_literals()

        self.assertEqual(len(actual), 69)
        self.assertEqual(referenced, actual)

    def test_checksum_manifest_has_exact_asset_set_and_hashes(self) -> None:
        entries: dict[str, str] = {}
        for line in (
            (WALLPAPER_DIR / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        ):
            match = re.fullmatch(r"([0-9a-f]{64})  ([^/]+\.png)", line)
            self.assertIsNotNone(match)
            assert match is not None
            digest, name = match.groups()
            self.assertNotIn(name, entries)
            entries[name] = digest

        actual = {path.name for path in WALLPAPER_DIR.glob("*.png")}
        self.assertEqual(set(entries), actual)
        for name, expected in entries.items():
            with self.subTest(name=name):
                digest = hashlib.sha256((WALLPAPER_DIR / name).read_bytes()).hexdigest()
                self.assertEqual(digest, expected)

    def test_every_wallpaper_has_4k_png_ihdr(self) -> None:
        for path in WALLPAPER_DIR.glob("*.png"):
            with self.subTest(name=path.name), path.open("rb") as image:
                self.assertEqual(image.read(8), b"\x89PNG\r\n\x1a\n")
                length, chunk_type = struct.unpack(">I4s", image.read(8))
                self.assertEqual(chunk_type, b"IHDR")
                self.assertEqual(length, 13)
                width, height = struct.unpack(">II", image.read(8))
                self.assertEqual((width, height), (3840, 2160))


if __name__ == "__main__":
    unittest.main()
