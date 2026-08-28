"""Verify wallpaper selection and bundled assets."""

from __future__ import annotations

import ast
import hashlib
import re
import struct
import unittest
from datetime import datetime

from _support import PROJECT_ROOT

from kanagawa_cat.selection import SelectionContext, select_wallpaper
from kanagawa_cat.weather import Weather, weather_code_family

WALLPAPER_DIR = PROJECT_ROOT / "wallpapers"
SELECTION_SOURCE = PROJECT_ROOT / "src/kanagawa_cat/selection.py"


def make_weather(
    *,
    timestamp: datetime | None = None,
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
    rain_recently: bool = False,
) -> Weather:
    return Weather(
        timestamp=timestamp or datetime.fromisoformat("2026-04-10T12:00+09:00"),
        raw_code=code,
        family=weather_code_family(code),
        is_day=is_day,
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
        and node.name in ("select_wallpaper", "_select_day", "_select_night")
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
                    timestamp=datetime.fromisoformat("2026-04-10T08:00+09:00")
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
                    timestamp=datetime.fromisoformat("2026-09-10T17:00+09:00")
                ),
                "maple-golden-hour.png",
            ),
            (
                "clear winter day with snowy ground",
                make_weather(
                    timestamp=datetime.fromisoformat("2026-01-10T12:00+09:00"),
                    temp=0.0,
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

    def test_daylight_comes_from_weather_even_with_override(self) -> None:
        weather = make_weather(is_day=False)
        context = SelectionContext.from_weather(
            weather, datetime.fromisoformat("2027-07-01T12:00+00:00")
        )
        self.assertEqual(select_wallpaper(context), "clear-crescent-night.png")

    def test_dusk_uses_clock_window_even_when_api_reports_night(self) -> None:
        timestamp = datetime.fromisoformat("2026-04-10T19:00+09:00")
        cases = [
            (make_weather(timestamp=timestamp, is_day=False), "warm-dusk.png"),
            (
                make_weather(
                    timestamp=timestamp,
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

        self.assertEqual(len(actual), 62)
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
