"""Verify weather parsing and recent-rain detection."""

from __future__ import annotations

import http.client
import ssl
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from _support import weather_payload

from kanagawa_cat.weather import (
    WMO_CONDITION_BY_CODE,
    WeatherCondition,
    WeatherResponseError,
    WeatherUnavailable,
    fetch_weather,
    open_meteo_query,
    parse_weather,
    weather_code_condition,
)

CURRENT_NUMERIC_FIELDS = (
    "temperature_2m",
    "relative_humidity_2m",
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


class WeatherParsingTests(unittest.TestCase):
    def test_every_recognized_wmo_code_maps_to_exact_condition(self) -> None:
        expected = {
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

        self.assertEqual(set(WMO_CONDITION_BY_CODE), set(expected))
        for code, condition in expected.items():
            with self.subTest(code=code):
                self.assertIs(weather_code_condition(code), condition)

    def test_unknown_wmo_codes_map_to_unknown_condition(self) -> None:
        for code in (-1, 4, 44, 100, 123):
            with self.subTest(code=code):
                self.assertIs(weather_code_condition(code), WeatherCondition.UNKNOWN)

    def test_local_timestamp_uses_location_offset(self) -> None:
        weather = parse_weather(
            weather_payload(current_time="2026-01-15T07:45", utc_offset_seconds=19_800)
        )

        self.assertEqual(weather.timestamp.utcoffset(), timedelta(hours=5.5))
        self.assertEqual(weather.timestamp.hour, 7)
        self.assertEqual(len(weather.sunrises), 1)
        self.assertEqual(weather.sunrises[0].utcoffset(), timedelta(hours=5.5))
        self.assertEqual(len(weather.sunsets), 1)
        self.assertEqual(weather.sunsets[0].utcoffset(), timedelta(hours=5.5))

    def test_current_time_must_be_a_canonical_local_timestamp(self) -> None:
        invalid_timestamps = [
            "2026-04-10",
            "2026-04-10T12:00:00",
            "2026-04-10T12:00+02:00",
            "2026-4-10T12:00",
        ]
        for value in invalid_timestamps:
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "current.time"),
            ):
                payload = weather_payload()
                current = payload["current"]
                assert isinstance(current, dict)
                current["time"] = value
                parse_weather(payload)

    def test_utc_offset_must_be_a_valid_json_integer(self) -> None:
        invalid_offsets: list[object] = [None, True, 7200.0, "7200", -50_401, 50_401]
        for value in invalid_offsets:
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "utc_offset_seconds"),
            ):
                payload = weather_payload()
                if value is None:
                    del payload["utc_offset_seconds"]
                else:
                    payload["utc_offset_seconds"] = value
                parse_weather(payload)

    def test_all_available_daily_solar_events_are_preserved(self) -> None:
        payload = weather_payload()
        payload["daily"] = {
            "time": ["2026-04-09", "2026-04-10", "2026-04-11"],
            "sunrise": [
                "2026-04-09T06:02",
                "2026-04-10T06:00",
                "2026-04-11T05:58",
            ],
            "sunset": [
                "2026-04-09T17:58",
                "2026-04-10T18:00",
                "2026-04-11T18:02",
            ],
            "daylight_duration": [42_960.0, 43_200.0, 43_440.0],
        }

        weather = parse_weather(payload)

        self.assertEqual(
            tuple(sunrise.isoformat() for sunrise in weather.sunrises),
            (
                "2026-04-09T06:02:00+02:00",
                "2026-04-10T06:00:00+02:00",
                "2026-04-11T05:58:00+02:00",
            ),
        )
        self.assertEqual(
            tuple(sunset.isoformat() for sunset in weather.sunsets),
            (
                "2026-04-09T17:58:00+02:00",
                "2026-04-10T18:00:00+02:00",
                "2026-04-11T18:02:00+02:00",
            ),
        )

    def test_previous_day_solar_events_are_available_just_after_midnight(self) -> None:
        payload = weather_payload(current_time="2026-04-11T00:15")
        payload["daily"] = {
            "time": ["2026-04-10", "2026-04-11"],
            "sunrise": ["2026-04-10T23:30", "2026-04-11T23:31"],
            "sunset": ["2026-04-11T00:00", "2026-04-12T00:01"],
            "daylight_duration": [1_800.0, 1_800.0],
        }

        weather = parse_weather(payload)

        self.assertEqual(weather.sunrises[0].isoformat(), "2026-04-10T23:30:00+02:00")
        self.assertEqual(weather.sunsets[0].isoformat(), "2026-04-11T00:00:00+02:00")

    def test_polar_solar_event_sentinels_are_suppressed(self) -> None:
        for daylight_duration in (0.0, 86_400.0):
            with self.subTest(daylight_duration=daylight_duration):
                payload = weather_payload()
                payload["daily"] = {
                    "time": ["2026-04-10"],
                    "sunrise": ["2026-04-10T00:00"],
                    "sunset": ["2026-04-11T00:00"],
                    "daylight_duration": [daylight_duration],
                }

                weather = parse_weather(payload)

                self.assertEqual(weather.sunrises, ())
                self.assertEqual(weather.sunsets, ())

    def test_mixed_missing_solar_events_are_supported(self) -> None:
        payload = weather_payload()
        payload["daily"] = {
            "time": ["2026-04-09", "2026-04-10"],
            "sunrise": [None, "2026-04-10T06:00"],
            "sunset": ["2026-04-09T18:00", None],
            "daylight_duration": [43_200.0, 43_200.0],
        }

        weather = parse_weather(payload)

        self.assertEqual(len(weather.sunrises), 1)
        self.assertEqual(len(weather.sunsets), 1)

    def test_solar_event_data_must_be_complete_and_valid(self) -> None:
        invalid_daily_values = [
            {},
            {
                "time": ["2026-04-10"],
                "sunset": ["2026-04-10T18:00"],
                "daylight_duration": [43_200.0],
            },
            {
                "time": ["2026-04-10"],
                "sunrise": [],
                "sunset": ["2026-04-10T18:00"],
                "daylight_duration": [43_200.0],
            },
            {
                "time": ["2026-04-10"],
                "sunrise": ["invalid"],
                "sunset": ["2026-04-10T18:00"],
                "daylight_duration": [43_200.0],
            },
            {
                "time": ["2026-04-10"],
                "sunrise": ["2026-04-12T06:00"],
                "sunset": ["2026-04-10T18:00"],
                "daylight_duration": [43_200.0],
            },
            {
                "time": ["2026-04-10"],
                "sunrise": ["2026-04-10T06:00"],
                "sunset": [],
                "daylight_duration": [43_200.0],
            },
            {
                "time": ["2026-04-10"],
                "sunrise": ["2026-04-10T06:00"],
                "sunset": ["invalid"],
                "daylight_duration": [43_200.0],
            },
            {
                "time": ["2026-04-10"],
                "sunrise": ["2026-04-10T06:00"],
                "sunset": ["2026-04-10T18:00"],
                "daylight_duration": [],
            },
            {
                "time": ["2026-04-10"],
                "sunrise": ["2026-04-10T06:00"],
                "sunset": ["2026-04-10T18:00"],
                "daylight_duration": [-0.01],
            },
            {
                "time": ["2026-04-10"],
                "sunrise": ["2026-04-10T06:00"],
                "sunset": ["2026-04-10T18:00"],
                "daylight_duration": [86_400.01],
            },
            {
                "time": ["2026-04-09"],
                "sunrise": ["2026-04-09T06:00"],
                "sunset": ["2026-04-09T18:00"],
                "daylight_duration": [43_200.0],
            },
        ]

        for daily in invalid_daily_values:
            with self.subTest(daily=daily), self.assertRaises(ValueError):
                payload = weather_payload()
                payload["daily"] = daily
                parse_weather(payload)

    def test_query_requests_daily_solar_events(self) -> None:
        query = open_meteo_query("1", "2", None, 3.0)

        self.assertIn("daily=sunrise%2Csunset%2Cdaylight_duration", query)
        self.assertIn("past_days=1", query)

    def test_rain_and_showers_inside_trailing_window_are_recent(self) -> None:
        for field in ("rain", "showers"):
            with self.subTest(field=field):
                hourly = {
                    "time": [
                        "2026-04-10T09:30",
                        "2026-04-10T10:00",
                        "2026-04-10T12:00",
                    ],
                    "weather_code": [0, 0, 0],
                    "rain": [0.0, 0.0, 0.0],
                    "showers": [0.0, 0.0, 0.0],
                    "cloud_cover_low": [5.0, 5.0, 5.0],
                    "visibility": [100000.0, 100000.0, 100000.0],
                }
                hourly[field][1] = 0.4
                weather = parse_weather(weather_payload(hourly=hourly), 3.0)
                self.assertTrue(weather.rain_recently)

    def test_rainy_wmo_condition_without_reported_rain_is_not_recent(self) -> None:
        hourly = {
            "time": ["2026-04-10T09:30", "2026-04-10T11:00"],
            "weather_code": [0, 95],
            "rain": [0.0, 0.0],
            "showers": [0.0, 0.0],
            "cloud_cover_low": [5.0, 5.0],
            "visibility": [100000.0, 100000.0],
        }

        self.assertFalse(
            parse_weather(weather_payload(hourly=hourly), 3.0).rain_recently
        )

    def test_rain_and_showers_are_combined_for_recent_rain_threshold(self) -> None:
        hourly = {
            "time": ["2026-04-10T09:30", "2026-04-10T11:00"],
            "rain": [0.0, 0.06],
            "showers": [0.0, 0.06],
            "cloud_cover_low": [5.0, 5.0],
            "visibility": [100000.0, 100000.0],
        }

        self.assertTrue(
            parse_weather(weather_payload(hourly=hourly), 3.0).rain_recently
        )

    def test_snow_only_generic_precipitation_is_not_recent_rain(self) -> None:
        hourly = {
            "time": ["2026-04-10T09:30", "2026-04-10T11:00"],
            "weather_code": [0, 75],
            "precipitation": [0.0, 2.0],
            "rain": [0.0, 0.0],
            "showers": [0.0, 0.0],
            "snowfall": [0.0, 1.0],
            "cloud_cover_low": [5.0, 5.0],
            "visibility": [100000.0, 100000.0],
        }

        self.assertFalse(
            parse_weather(weather_payload(hourly=hourly), 3.0).rain_recently
        )

    def test_rain_outside_trailing_window_is_ignored(self) -> None:
        hourly = {
            "time": ["2026-04-10T09:29", "2026-04-10T12:31"],
            "weather_code": [63, 63],
            "rain": [1.0, 1.0],
            "showers": [0.0, 0.0],
            "cloud_cover_low": [5.0, 5.0],
            "visibility": [100000.0, 100000.0],
        }

        self.assertFalse(
            parse_weather(weather_payload(hourly=hourly), 3.0).rain_recently
        )

    def test_recent_rain_window_requires_history_through_its_start(self) -> None:
        payload = weather_payload(
            hourly={
                "time": ["2026-04-10T12:30"],
                "weather_code": [0],
                "rain": [0.0],
                "showers": [0.0],
                "cloud_cover_low": [5.0],
                "visibility": [100000.0],
            }
        )

        with self.assertRaisesRegex(ValueError, "does not cover.*09:30"):
            parse_weather(payload, 3.0)

    def test_hourly_times_are_strict_and_report_the_bad_index(self) -> None:
        for invalid in (None, 123, "", "not-a-timestamp", "2026-04-10T10:00+02:00"):
            with self.subTest(invalid=invalid):
                payload = weather_payload()
                payload["hourly"]["time"].insert(1, invalid)
                with self.assertRaisesRegex(ValueError, r"hourly\.time\[1\]"):
                    parse_weather(payload, 3.0)

    def test_timestamp_at_window_boundary_provides_valid_coverage(self) -> None:
        hourly = {
            "time": ["2026-04-10T09:30", "2026-04-10T12:30"],
            "weather_code": [0, 0],
            "rain": [0.0, 0.0],
            "showers": [0.0, 0.0],
            "cloud_cover_low": [5.0, 5.0],
            "visibility": [100000.0, 100000.0],
            "temperature_2m": [None, "unrelated malformed forecast value"],
        }

        self.assertFalse(
            parse_weather(weather_payload(hourly=hourly), 3.0).rain_recently
        )

    def test_zero_hour_window_needs_no_history_or_hourly_rain_fields(self) -> None:
        hourly = {
            "time": ["2026-04-10T12:30"],
            "cloud_cover_low": [5.0],
            "visibility": [100000.0],
        }

        weather = parse_weather(weather_payload(hourly=hourly), 0.0)

        self.assertFalse(weather.rain_recently)
        self.assertEqual(weather.low_cloud, 5.0)
        self.assertEqual(weather.visibility_m, 100000.0)

    def test_malformed_required_current_data_fails(self) -> None:
        malformed_payloads = [
            {},
            {"current": []},
            {"current": {}},
            {"current": {"time": "not-a-timestamp"}},
            {"current": {"time": "2026-04-10T12:30", "is_day": 1}},
        ]
        for payload in malformed_payloads:
            with (
                self.subTest(payload=payload),
                self.assertRaises((TypeError, ValueError)),
            ):
                parse_weather(payload)

    def test_every_selection_current_number_is_required(self) -> None:
        for field in CURRENT_NUMERIC_FIELDS:
            with self.subTest(field=field):
                payload = weather_payload()
                del payload["current"][field]
                with self.assertRaises(ValueError):
                    parse_weather(payload)

    def test_current_numbers_reject_booleans_and_nonfinite_values(self) -> None:
        for field in CURRENT_NUMERIC_FIELDS:
            for invalid in (True, float("nan"), float("inf"), "not-a-number"):
                with (
                    self.subTest(field=field, invalid=invalid),
                    self.assertRaises(ValueError),
                ):
                    parse_weather(weather_payload(**{field: invalid}))

    def test_weather_code_must_be_integral_but_unknown_integers_are_valid(self) -> None:
        with self.assertRaises(ValueError):
            parse_weather(weather_payload(weather_code=2.5))

        weather = parse_weather(weather_payload(weather_code=123))
        self.assertEqual(weather.raw_code, 123)
        self.assertIs(weather.condition, WeatherCondition.UNKNOWN)

    def test_is_day_is_required_and_invalid_values_fail(self) -> None:
        payload = weather_payload()
        del payload["current"]["is_day"]
        with self.assertRaises(ValueError):
            parse_weather(payload)

        for invalid in (None, 2, float("nan"), "day"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_weather(weather_payload(is_day=invalid))

    def test_matching_hourly_record_is_required(self) -> None:
        payload = weather_payload(
            hourly={
                "time": ["2026-04-10T06:00"],
                "weather_code": [0],
                "rain": [0.0],
                "showers": [0.0],
                "cloud_cover_low": [5.0],
                "visibility": [100000.0],
            }
        )
        with self.assertRaises(ValueError):
            parse_weather(payload)

    def test_matching_hourly_cloud_and_visibility_must_be_valid(self) -> None:
        missing = object()
        for field in ("cloud_cover_low", "visibility"):
            for invalid in (missing, None, True, float("inf"), "invalid"):
                with self.subTest(field=field, invalid=invalid):
                    hourly = weather_payload()["hourly"]
                    if invalid is missing:
                        del hourly[field]
                    else:
                        hourly[field] = [invalid]
                    with self.assertRaises(ValueError):
                        parse_weather(weather_payload(hourly=hourly))

    def test_recent_rain_fields_are_required_for_each_in_window_hour(self) -> None:
        missing = object()
        for field in ("rain", "showers"):
            for invalid in (missing, None, True, float("nan"), "invalid"):
                with self.subTest(field=field, invalid=invalid):
                    hourly = weather_payload()["hourly"]
                    if invalid is missing:
                        del hourly[field]
                    else:
                        hourly[field] = [invalid]
                    with self.assertRaises(ValueError):
                        parse_weather(weather_payload(hourly=hourly), 3.0)


class WeatherTransportTests(unittest.TestCase):
    @staticmethod
    def _response(body: bytes) -> MagicMock:
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = body
        response.headers.get.return_value = ""
        return response

    @staticmethod
    def _fetch(
        *, timeout_seconds: float = 12.0, attempts: int = 3
    ) -> dict[str, object]:
        return fetch_weather(
            latitude="1",
            longitude="2",
            altitude=None,
            recent_rain_hours=3.0,
            user_agent="test",
            request_timeout_seconds=timeout_seconds,
            request_attempts=attempts,
        )

    def test_retryable_fetch_failure_retries(self) -> None:
        response = self._response(b'{"ok": true}')
        with patch(
            "kanagawa_cat.weather.urlopen",
            side_effect=[URLError("temporary"), response],
        ) as open_url:
            payload = self._fetch()

        self.assertEqual(payload, {"ok": True})
        self.assertEqual(open_url.call_count, 2)

    def test_exhausted_connection_failures_are_weather_unavailability(self) -> None:
        with (
            patch(
                "kanagawa_cat.weather.urlopen",
                side_effect=URLError("network unreachable"),
            ) as open_url,
            self.assertRaisesRegex(WeatherUnavailable, "after 3 attempts"),
        ):
            self._fetch()

        self.assertEqual(open_url.call_count, 3)

    def test_malformed_json_is_a_response_error_after_retries(self) -> None:
        response = self._response(b"not json")
        with (
            patch("kanagawa_cat.weather.urlopen", return_value=response) as open_url,
            self.assertRaisesRegex(WeatherResponseError, "after 3 attempts"),
        ):
            self._fetch()

        self.assertEqual(open_url.call_count, 3)

    def test_malformed_gzip_is_a_response_error_after_retries(self) -> None:
        response = self._response(b"not gzip")
        response.headers.get.return_value = "gzip"
        with (
            patch("kanagawa_cat.weather.urlopen", return_value=response) as open_url,
            self.assertRaisesRegex(WeatherResponseError, "after 3 attempts"),
        ):
            self._fetch()

        self.assertEqual(open_url.call_count, 3)

    def test_response_error_is_not_masked_by_later_connection_failures(self) -> None:
        malformed = self._response(b"not json")
        with (
            patch(
                "kanagawa_cat.weather.urlopen",
                side_effect=[
                    malformed,
                    URLError("network unreachable"),
                    URLError("network unreachable"),
                ],
            ),
            self.assertRaisesRegex(WeatherResponseError, "after 3 attempts") as raised,
        ):
            self._fetch()

        self.assertIn("Expecting value", str(raised.exception))
        self.assertNotIn("network unreachable", str(raised.exception))

    def test_protocol_error_is_a_response_error_after_retries(self) -> None:
        with (
            patch(
                "kanagawa_cat.weather.urlopen",
                side_effect=http.client.RemoteDisconnected("connection closed"),
            ),
            self.assertRaisesRegex(WeatherResponseError, "connection closed"),
        ):
            self._fetch()

    def test_ssl_error_is_a_response_error_after_retries(self) -> None:
        certificate_error = ssl.SSLCertVerificationError(
            1, "certificate verification failed"
        )
        with (
            patch(
                "kanagawa_cat.weather.urlopen",
                side_effect=URLError(certificate_error),
            ),
            self.assertRaisesRegex(
                WeatherResponseError, "certificate verification failed"
            ),
        ):
            self._fetch()

    def test_http_error_is_a_response_error_after_retries(self) -> None:
        error = HTTPError("https://api.open-meteo.com", 503, "unavailable", None, None)
        with (
            patch("kanagawa_cat.weather.urlopen", side_effect=error) as open_url,
            self.assertRaisesRegex(WeatherResponseError, "after 3 attempts"),
        ):
            self._fetch()

        self.assertEqual(open_url.call_count, 3)

    def test_configured_timeout_and_attempt_count_are_used(self) -> None:
        response = self._response(b"not json")
        with (
            patch("kanagawa_cat.weather.urlopen", return_value=response) as open_url,
            self.assertRaisesRegex(RuntimeError, "after 2 attempts"),
        ):
            self._fetch(timeout_seconds=7.5, attempts=2)

        self.assertEqual(open_url.call_count, 2)
        self.assertEqual(
            [call.kwargs["timeout"] for call in open_url.call_args_list], [7.5, 7.5]
        )

    def test_diagnostic_write_failure_is_not_retried(self) -> None:
        response = self._response(b'{"ok": true}')
        with (
            patch("kanagawa_cat.weather.urlopen", return_value=response) as open_url,
            patch(
                "kanagawa_cat.weather._write_text_atomic",
                side_effect=OSError("disk full"),
            ) as write_diagnostic,
            self.assertRaisesRegex(OSError, "disk full"),
        ):
            fetch_weather(
                latitude="1",
                longitude="2",
                altitude=None,
                recent_rain_hours=3.0,
                user_agent="test",
                request_timeout_seconds=12.0,
                request_attempts=3,
                diagnostic_file=Path("diagnostic.json"),
            )

        open_url.assert_called_once()
        write_diagnostic.assert_called_once()


if __name__ == "__main__":
    unittest.main()
