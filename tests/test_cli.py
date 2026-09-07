"""Verify CLI configuration and side-effect ordering."""

from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from _support import PROJECT_ROOT

from kanagawa_cat import cli, dms, gnome

FIXTURE = PROJECT_ROOT / "tests/fixtures/clear-day.json"


class ConfigTests(unittest.TestCase):
    def test_toml_values_and_namespaced_environment_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config_path = root / "config.toml"
            config_path.write_text(
                """
[wallpaper]
backend = "gnome"
[location]
latitude = 1.25
longitude = 2.5
altitude = 30
[weather]
recent_rain_hours = 4.5
failure_grace_hours = 2
request_timeout_seconds = 20
request_attempts = 4
[paths]
wallpaper_dir = "~/from-toml/wallpapers"
state_dir = "~/from-toml/state"
""",
                encoding="utf-8",
            )
            args = cli.CliArgs(
                dry_run=True,
                json_file=None,
                now=None,
                config=config_path,
                state_dir=None,
                wallpaper_dir=None,
            )
            environment = {
                "HOME": str(root),
                "LATITUDE": "99",
                "KANAGAWA_CAT_BACKEND": "dms",
                "KANAGAWA_CAT_LATITUDE": "3.75",
                "KANAGAWA_CAT_ALTITUDE": "40",
                "KANAGAWA_CAT_RECENT_RAIN_HOURS": "6",
                "KANAGAWA_CAT_FAILURE_GRACE_HOURS": "0.5",
                "KANAGAWA_CAT_REQUEST_TIMEOUT_SECONDS": "7.5",
                "KANAGAWA_CAT_REQUEST_ATTEMPTS": "2",
                "KANAGAWA_CAT_WALLPAPER_DIR": str(root / "env-wallpapers"),
                "KANAGAWA_CAT_STATE_DIR": str(root / "env-state"),
                "KANAGAWA_CAT_OPEN_METEO_USER_AGENT": "test-agent",
            }
            with patch.dict(os.environ, environment, clear=True):
                config = cli.load_config(args)

        self.assertEqual(config.wallpaper_backend, "dms")
        self.assertEqual(config.latitude, "3.75")
        self.assertEqual(config.longitude, "2.5")
        self.assertEqual(config.altitude, "40")
        self.assertEqual(config.recent_rain_hours, 6.0)
        self.assertEqual(config.failure_grace_hours, 0.5)
        self.assertEqual(config.request_timeout_seconds, 7.5)
        self.assertEqual(config.request_attempts, 2)
        self.assertEqual(config.wallpaper_dir, root / "env-wallpapers")
        self.assertEqual(config.state_dir, root / "env-state")
        self.assertEqual(config.user_agent, "test-agent")

    def test_invalid_backend_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            config_path = Path(temporary) / "config.toml"
            config_path.write_text(
                '[wallpaper]\nbackend = "automatic"\n', encoding="utf-8"
            )
            args = cli.CliArgs(
                dry_run=True,
                json_file=None,
                now=None,
                config=config_path,
                state_dir=None,
                wallpaper_dir=None,
            )

            with self.assertRaisesRegex(ValueError, 'must be "dms" or "gnome"'):
                cli.load_config(args)

    def test_weather_transport_defaults_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            config_path = Path(temporary) / "config.toml"
            args = cli.CliArgs(
                dry_run=True,
                json_file=None,
                now=None,
                config=config_path,
                state_dir=None,
                wallpaper_dir=None,
            )
            config_path.write_text("", encoding="utf-8")
            with patch.dict(os.environ, {}, clear=True):
                config = cli.load_config(args)
            self.assertEqual(config.failure_grace_hours, 1.0)
            self.assertEqual(config.request_timeout_seconds, 12.0)
            self.assertEqual(config.request_attempts, 3)

            cases = (
                ("failure_grace_hours = -1", "non-negative"),
                ("failure_grace_hours = 25", "at most 24"),
                ("failure_grace_hours = nan", "finite"),
                ("request_timeout_seconds = 0", "greater than 0"),
                ("request_timeout_seconds = 61", "at most 60"),
                ("request_timeout_seconds = nan", "finite"),
                ("request_attempts = 0", "between 1 and 10"),
                ("request_attempts = 11", "between 1 and 10"),
                ("request_attempts = 1.0", "must be an integer"),
                ("request_attempts = true", "must be an integer"),
            )
            for setting, message in cases:
                with self.subTest(setting=setting):
                    config_path.write_text(f"[weather]\n{setting}\n", encoding="utf-8")
                    with (
                        patch.dict(os.environ, {}, clear=True),
                        self.assertRaisesRegex((TypeError, ValueError), message),
                    ):
                        cli.load_config(args)

    def test_grid_coordinate_validation(self) -> None:
        cases = (
            ("latitude", -90, 90, None),
            ("latitude", -90, 90, True),
            ("latitude", -90, 90, "53.46"),
            ("latitude", -90, 90, float("nan")),
            ("latitude", -90, 90, 91),
            ("longitude", -180, 180, -181),
        )
        for field, minimum, maximum, value in cases:
            with self.subTest(field=field, value=value):
                payload = {} if value is None else {field: value}
                with self.assertRaisesRegex(ValueError, f"valid {field}"):
                    cli._grid_coordinate(payload, field, minimum, maximum)

        self.assertEqual(
            cli._grid_coordinate({"latitude": -90}, "latitude", -90, 90), -90
        )
        self.assertEqual(
            cli._grid_coordinate({"longitude": 180}, "longitude", -180, 180), 180
        )

    def test_live_payload_requires_location(self) -> None:
        config = cli.Config(
            wallpaper_backend="dms",
            latitude=None,
            longitude=None,
            altitude=None,
            recent_rain_hours=3.0,
            failure_grace_hours=1.0,
            request_timeout_seconds=12.0,
            request_attempts=3,
            wallpaper_dir=Path("wallpapers"),
            state_dir=Path("state"),
            user_agent="test",
        )
        args = cli.CliArgs(
            dry_run=True,
            json_file=None,
            now=None,
            config=None,
            state_dir=None,
            wallpaper_dir=None,
        )

        with (
            self.assertRaises(ValueError),
            patch("kanagawa_cat.cli.fetch_weather") as fetch,
        ):
            cli._load_payload(args, config)
        fetch.assert_not_called()

    def test_live_payload_passes_weather_transport_settings(self) -> None:
        config = cli.Config(
            wallpaper_backend="dms",
            latitude="1",
            longitude="2",
            altitude=None,
            recent_rain_hours=3.0,
            failure_grace_hours=1.0,
            request_timeout_seconds=7.5,
            request_attempts=2,
            wallpaper_dir=Path("wallpapers"),
            state_dir=Path("state"),
            user_agent="test",
        )
        args = cli.CliArgs(
            dry_run=True,
            json_file=None,
            now=None,
            config=None,
            state_dir=None,
            wallpaper_dir=None,
        )

        with patch("kanagawa_cat.cli.fetch_weather", return_value={}) as fetch:
            cli._load_payload(args, config)

        fetch.assert_called_once_with(
            latitude="1",
            longitude="2",
            altitude=None,
            recent_rain_hours=3.0,
            user_agent="test",
            request_timeout_seconds=7.5,
            request_attempts=2,
            diagnostic_file=None,
        )


class CliExecutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.wallpapers = self.root / "wallpapers"
        self.wallpapers.mkdir()
        (self.wallpapers / cli.INDETERMINATE_WALLPAPER).write_bytes(b"error")
        (self.wallpapers / cli.WEATHER_UNAVAILABLE_WALLPAPER).write_bytes(
            b"unavailable"
        )
        self.state = self.root / "state"
        self.config = self.root / "config.toml"
        self.config.write_text(
            "[location]\nlatitude = 1\nlongitude = 2\n", encoding="utf-8"
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _main(self, arguments: list[str]) -> int:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            return cli.main(arguments)

    def _mark_success(self, timestamp: datetime) -> None:
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / "last-successful-update").write_text(
            timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z") + "\n",
            encoding="utf-8",
        )

    def test_show_grid_cell_fetches_current_config_without_side_effects(self) -> None:
        output = io.StringIO()
        with (
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                return_value={"latitude": 53.46, "longitude": 9.959999},
            ) as fetch,
            patch("kanagawa_cat.cli.dms.get_wallpaper") as get_dms,
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_dms,
            patch("kanagawa_cat.cli.gnome.get_wallpaper") as get_gnome,
            patch("kanagawa_cat.cli.gnome.set_wallpaper") as set_gnome,
        ):
            result = cli.main(
                [
                    "--show-grid-cell",
                    "--config",
                    str(self.config),
                    "--state-dir",
                    str(self.state),
                ]
            )

        self.assertEqual(result, 0)
        self.assertEqual(
            output.getvalue(),
            "https://www.openstreetmap.org/"
            "?mlat=53.46&mlon=9.959999#map=12/53.46/9.959999\n",
        )
        fetch.assert_called_once_with(
            latitude="1",
            longitude="2",
            altitude=None,
            recent_rain_hours=3.0,
            user_agent=cli.DEFAULT_USER_AGENT,
            request_timeout_seconds=12.0,
            request_attempts=3,
            diagnostic_file=None,
        )
        self.assertFalse(self.state.exists())
        get_dms.assert_not_called()
        set_dms.assert_not_called()
        get_gnome.assert_not_called()
        set_gnome.assert_not_called()

    def test_show_grid_cell_explicit_file_ignores_unrelated_config(self) -> None:
        response = self.root / "response.json"
        response.write_text(
            '{"latitude": 53.46, "longitude": 9.959999}\n', encoding="utf-8"
        )
        self.config.write_text('[wallpaper]\nbackend = "invalid"\n', encoding="utf-8")
        output = io.StringIO()
        with (
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
            patch("kanagawa_cat.cli.fetch_weather") as fetch,
            patch("kanagawa_cat.cli.dms.get_wallpaper") as get_dms,
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_dms,
        ):
            result = cli.main(
                [
                    "--show-grid-cell",
                    "--json-file",
                    str(response),
                    "--config",
                    str(self.config),
                ]
            )

        self.assertEqual(result, 0)
        self.assertEqual(
            output.getvalue(),
            "https://www.openstreetmap.org/"
            "?mlat=53.46&mlon=9.959999#map=12/53.46/9.959999\n",
        )
        fetch.assert_not_called()
        get_dms.assert_not_called()
        set_dms.assert_not_called()

    def test_show_grid_cell_rejects_invalid_explicit_coordinates(self) -> None:
        response = self.root / "response.json"
        response.write_text(
            '{"latitude": 91, "longitude": 9.959999}\n', encoding="utf-8"
        )
        with (
            patch("kanagawa_cat.cli.fetch_weather") as fetch,
            patch("kanagawa_cat.cli.dms.get_wallpaper") as get_dms,
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_dms,
        ):
            result = self._main(["--show-grid-cell", "--json-file", str(response)])

        self.assertNotEqual(result, 0)
        fetch.assert_not_called()
        get_dms.assert_not_called()
        set_dms.assert_not_called()

    def test_dry_run_fixture_makes_no_state_or_dms_writes(self) -> None:
        (self.wallpapers / "pick.png").write_bytes(b"fixture")
        arguments = [
            "--dry-run",
            "--json-file",
            str(FIXTURE),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.select_wallpaper", return_value="pick.png"),
            patch("kanagawa_cat.cli.dms.get_wallpaper") as get_wallpaper,
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
            patch("kanagawa_cat.cli.gnome.get_wallpaper") as get_gnome,
            patch("kanagawa_cat.cli.gnome.set_wallpaper") as set_gnome,
        ):
            result = self._main(arguments)

        self.assertEqual(result, 0)
        self.assertFalse(self.state.exists())
        get_wallpaper.assert_not_called()
        set_wallpaper.assert_not_called()
        get_gnome.assert_not_called()
        set_gnome.assert_not_called()

    def test_dms_unavailable_exits_before_live_weather_fetch(self) -> None:
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch(
                "kanagawa_cat.cli.dms.get_wallpaper",
                side_effect=dms.DmsUnavailable("unavailable"),
            ),
            patch("kanagawa_cat.cli.fetch_weather") as fetch,
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        fetch.assert_not_called()
        set_wallpaper.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_gnome_unavailable_exits_before_live_weather_fetch(self) -> None:
        self.config.write_text(
            '[wallpaper]\nbackend = "gnome"\n[location]\nlatitude = 1\nlongitude = 2\n',
            encoding="utf-8",
        )
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch(
                "kanagawa_cat.cli.gnome.get_wallpaper",
                side_effect=gnome.GnomeUnavailable("unavailable"),
            ),
            patch("kanagawa_cat.cli.fetch_weather") as fetch,
            patch("kanagawa_cat.cli.gnome.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        fetch.assert_not_called()
        set_wallpaper.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_connection_unavailability_applies_distinct_fallback(self) -> None:
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=cli.WeatherUnavailable("fresh request failed"),
            ),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertEqual(result, 0)
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.WEATHER_UNAVAILABLE_WALLPAPER
        )
        self.assertFalse(self.state.exists())

    def test_missing_unavailable_fallback_uses_error_wallpaper(self) -> None:
        (self.wallpapers / cli.WEATHER_UNAVAILABLE_WALLPAPER).unlink()
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=cli.WeatherUnavailable("fresh request failed"),
            ),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.INDETERMINATE_WALLPAPER
        )

    def test_failed_unavailable_fallback_application_is_not_retried(self) -> None:
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=cli.WeatherUnavailable("fresh request failed"),
            ),
            patch(
                "kanagawa_cat.cli.dms.set_wallpaper",
                side_effect=RuntimeError("set failed"),
            ) as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.WEATHER_UNAVAILABLE_WALLPAPER
        )

    def test_recent_success_graces_transient_fetch_failure(self) -> None:
        now = datetime(2026, 4, 10, 12, 0, tzinfo=UTC)
        self._mark_success(now - timedelta(minutes=30))
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli._utc_now", return_value=now),
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=cli.WeatherUnavailable("fresh request failed"),
            ),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertEqual(result, 0)
        set_wallpaper.assert_not_called()

    def test_expired_grace_applies_fallback(self) -> None:
        now = datetime(2026, 4, 10, 12, 0, tzinfo=UTC)
        self._mark_success(now - timedelta(hours=1))
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli._utc_now", return_value=now),
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=cli.WeatherUnavailable("fresh request failed"),
            ),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertEqual(result, 0)
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.WEATHER_UNAVAILABLE_WALLPAPER
        )

    def test_disabled_grace_applies_fallback_immediately(self) -> None:
        self.config.write_text(
            "[location]\nlatitude = 1\nlongitude = 2\n"
            "[weather]\nfailure_grace_hours = 0\n",
            encoding="utf-8",
        )
        now = datetime(2026, 4, 10, 12, 0, tzinfo=UTC)
        self._mark_success(now)
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli._utc_now", return_value=now),
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=cli.WeatherUnavailable("fresh request failed"),
            ),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertEqual(result, 0)
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.WEATHER_UNAVAILABLE_WALLPAPER
        )

    def test_invalid_or_future_success_marker_does_not_activate_grace(self) -> None:
        now = datetime(2026, 4, 10, 12, 0, tzinfo=UTC)
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        marker = self.state / "last-successful-update"
        for marker_text in ("invalid\n", "2026-04-10T12:01:00Z\n"):
            with self.subTest(marker=marker_text.strip()):
                self.state.mkdir(parents=True, exist_ok=True)
                marker.write_text(marker_text, encoding="utf-8")
                with (
                    patch("kanagawa_cat.cli._utc_now", return_value=now),
                    patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
                    patch(
                        "kanagawa_cat.cli.fetch_weather",
                        side_effect=cli.WeatherUnavailable("fresh request failed"),
                    ),
                    patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
                ):
                    result = self._main(arguments)

                self.assertEqual(result, 0)
                set_wallpaper.assert_called_once_with(
                    self.wallpapers / cli.WEATHER_UNAVAILABLE_WALLPAPER
                )

    def test_incomplete_fresh_data_bypasses_unavailability_grace(self) -> None:
        now = datetime(2026, 4, 10, 12, 0, tzinfo=UTC)
        self._mark_success(now - timedelta(minutes=30))
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        incomplete = {"current": {"time": "2026-04-10T12:30", "is_day": 1}}
        with (
            patch("kanagawa_cat.cli._utc_now", return_value=now),
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch("kanagawa_cat.cli.fetch_weather", return_value=incomplete),
            patch("kanagawa_cat.cli.select_wallpaper") as select_wallpaper,
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        select_wallpaper.assert_not_called()
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.INDETERMINATE_WALLPAPER
        )

    def test_incomplete_fresh_data_applies_fallback_and_is_nonzero(self) -> None:
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        incomplete = {"current": {"time": "2026-04-10T12:30", "is_day": 1}}
        with (
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch("kanagawa_cat.cli.fetch_weather", return_value=incomplete),
            patch("kanagawa_cat.cli.select_wallpaper") as select_wallpaper,
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        select_wallpaper.assert_not_called()
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.INDETERMINATE_WALLPAPER
        )
        self.assertFalse(self.state.exists())

    def test_selected_missing_asset_fails_without_applying(self) -> None:
        arguments = [
            "--dry-run",
            "--json-file",
            str(FIXTURE),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.select_wallpaper", return_value="missing.png"),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_missing_selected_asset_applies_fallback_before_mutation(self) -> None:
        self._mark_success(datetime(2026, 4, 10, 12, 0, tzinfo=UTC))
        arguments = [
            "--json-file",
            str(FIXTURE),
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.select_wallpaper", return_value="missing.png"),
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.INDETERMINATE_WALLPAPER
        )

    def test_indeterminate_selection_applies_fallback_and_is_nonzero(self) -> None:
        self._mark_success(datetime(2026, 4, 10, 12, 0, tzinfo=UTC))
        fallback_path = self.wallpapers / cli.INDETERMINATE_WALLPAPER
        arguments = [
            "--json-file",
            str(FIXTURE),
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch(
                "kanagawa_cat.cli.select_wallpaper",
                return_value=cli.INDETERMINATE_WALLPAPER,
            ),
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_called_once_with(fallback_path)

    def test_dry_run_indeterminate_selection_has_no_backend_side_effects(self) -> None:
        arguments = [
            "--dry-run",
            "--json-file",
            str(FIXTURE),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch(
                "kanagawa_cat.cli.select_wallpaper",
                return_value=cli.INDETERMINATE_WALLPAPER,
            ),
            patch("kanagawa_cat.cli.dms.get_wallpaper") as get_wallpaper,
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
            patch("kanagawa_cat.cli.gnome.get_wallpaper") as get_gnome,
            patch("kanagawa_cat.cli.gnome.set_wallpaper") as set_gnome,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        get_wallpaper.assert_not_called()
        set_wallpaper.assert_not_called()
        get_gnome.assert_not_called()
        set_gnome.assert_not_called()

    def test_gnome_applies_fallback_for_preapply_failure(self) -> None:
        self.config.write_text(
            '[wallpaper]\nbackend = "gnome"\n[location]\nlatitude = 1\nlongitude = 2\n',
            encoding="utf-8",
        )
        previous = gnome.WallpaperState(
            light=gnome.SettingValue(
                "file:///old-light.png", "'file:///old-light.png'"
            ),
            dark=gnome.SettingValue("file:///old-dark.png", "'file:///old-dark.png'"),
        )
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.gnome.get_wallpaper", return_value=previous),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=RuntimeError("fresh request failed"),
            ),
            patch("kanagawa_cat.cli.gnome.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.INDETERMINATE_WALLPAPER,
            previous,
        )

    def test_failed_gnome_fallback_application_is_not_retried(self) -> None:
        self.config.write_text(
            '[wallpaper]\nbackend = "gnome"\n[location]\nlatitude = 1\nlongitude = 2\n',
            encoding="utf-8",
        )
        previous = gnome.WallpaperState(
            light=gnome.SettingValue(
                "file:///old-light.png", "'file:///old-light.png'"
            ),
            dark=gnome.SettingValue("file:///old-dark.png", "'file:///old-dark.png'"),
        )
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.gnome.get_wallpaper", return_value=previous),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=RuntimeError("fresh request failed"),
            ),
            patch(
                "kanagawa_cat.cli.gnome.set_wallpaper",
                side_effect=RuntimeError("set failed"),
            ) as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.INDETERMINATE_WALLPAPER,
            previous,
        )

    def test_missing_fallback_asset_leaves_wallpaper_unchanged(self) -> None:
        (self.wallpapers / cli.INDETERMINATE_WALLPAPER).unlink()
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=RuntimeError("fresh request failed"),
            ),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_not_called()

    def test_failed_fallback_application_is_not_retried(self) -> None:
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch(
                "kanagawa_cat.cli.fetch_weather",
                side_effect=RuntimeError("fresh request failed"),
            ),
            patch(
                "kanagawa_cat.cli.dms.set_wallpaper",
                side_effect=RuntimeError("set failed"),
            ) as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_called_once_with(
            self.wallpapers / cli.INDETERMINATE_WALLPAPER
        )

    def test_failed_normal_application_does_not_attempt_fallback(self) -> None:
        selected_path = self.wallpapers / "pick.png"
        selected_path.write_bytes(b"fixture")
        arguments = [
            "--json-file",
            str(FIXTURE),
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.select_wallpaper", return_value="pick.png"),
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch(
                "kanagawa_cat.cli.dms.set_wallpaper",
                side_effect=RuntimeError("set failed"),
            ) as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_called_once_with(selected_path)

    def test_successful_live_update_records_grace_marker(self) -> None:
        selected_path = self.wallpapers / "pick.png"
        selected_path.write_bytes(b"fixture")
        now = datetime(2026, 4, 10, 12, 0, tzinfo=UTC)
        payload = cli.read_json_object(FIXTURE, "invalid fixture")
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli._utc_now", return_value=now),
            patch("kanagawa_cat.cli.fetch_weather", return_value=payload),
            patch("kanagawa_cat.cli.select_wallpaper", return_value="pick.png"),
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertEqual(result, 0)
        set_wallpaper.assert_called_once_with(selected_path)
        self.assertEqual(
            (self.state / "last-successful-update").read_text(encoding="utf-8"),
            "2026-04-10T12:00:00Z\n",
        )

    def test_success_marker_failure_does_not_apply_fallback(self) -> None:
        selected_path = self.wallpapers / "pick.png"
        selected_path.write_bytes(b"fixture")
        payload = cli.read_json_object(FIXTURE, "invalid fixture")
        arguments = [
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.fetch_weather", return_value=payload),
            patch("kanagawa_cat.cli.select_wallpaper", return_value="pick.png"),
            patch("kanagawa_cat.cli.dms.get_wallpaper", return_value="old.png"),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
            patch(
                "kanagawa_cat.cli._record_success",
                side_effect=OSError("state unavailable"),
            ),
        ):
            result = self._main(arguments)

        self.assertNotEqual(result, 0)
        set_wallpaper.assert_called_once_with(selected_path)

    def test_atomic_marker_failure_preserves_previous_success(self) -> None:
        marker = self.state / "last-successful-update"
        self._mark_success(datetime(2026, 4, 10, 11, 0, tzinfo=UTC))

        with (
            patch.object(Path, "replace", side_effect=OSError("replace failed")),
            self.assertRaisesRegex(OSError, "replace failed"),
        ):
            cli._record_success(marker, datetime(2026, 4, 10, 12, 0, tzinfo=UTC))

        self.assertEqual(marker.read_text(encoding="utf-8"), "2026-04-10T11:00:00Z\n")
        self.assertEqual(list(self.state.iterdir()), [marker])

    def test_gnome_applies_selected_wallpaper(self) -> None:
        self.config.write_text(
            '[wallpaper]\nbackend = "gnome"\n[location]\nlatitude = 1\nlongitude = 2\n',
            encoding="utf-8",
        )
        selected_path = self.wallpapers / "pick.png"
        selected_path.write_bytes(b"fixture")
        previous = gnome.WallpaperState(
            light=gnome.SettingValue(
                "file:///old-light.png", "'file:///old-light.png'"
            ),
            dark=gnome.SettingValue("file:///old-dark.png", "'file:///old-dark.png'"),
        )
        arguments = [
            "--json-file",
            str(FIXTURE),
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.select_wallpaper", return_value="pick.png"),
            patch("kanagawa_cat.cli.gnome.get_wallpaper", return_value=previous),
            patch("kanagawa_cat.cli.gnome.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertEqual(result, 0)
        set_wallpaper.assert_called_once_with(selected_path, previous)
        self.assertFalse(self.state.exists())

    def test_gnome_already_selected_wallpaper_is_not_set_again(self) -> None:
        self.config.write_text(
            '[wallpaper]\nbackend = "gnome"\n[location]\nlatitude = 1\nlongitude = 2\n',
            encoding="utf-8",
        )
        selected_path = self.wallpapers / "pick.png"
        selected_path.write_bytes(b"fixture")
        uri = selected_path.resolve().as_uri()
        current = gnome.WallpaperState(
            light=gnome.SettingValue(uri, repr(uri)),
            dark=gnome.SettingValue(uri, repr(uri)),
        )
        arguments = [
            "--json-file",
            str(FIXTURE),
            "--config",
            str(self.config),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.select_wallpaper", return_value="pick.png"),
            patch("kanagawa_cat.cli.gnome.get_wallpaper", return_value=current),
            patch("kanagawa_cat.cli.gnome.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertEqual(result, 0)
        set_wallpaper.assert_not_called()
        self.assertFalse(self.state.exists())

    def test_already_selected_wallpaper_is_not_set_again(self) -> None:
        selected_path = self.wallpapers / "pick.png"
        selected_path.write_bytes(b"fixture")
        arguments = [
            "--json-file",
            str(FIXTURE),
            "--wallpaper-dir",
            str(self.wallpapers),
            "--state-dir",
            str(self.state),
        ]
        with (
            patch("kanagawa_cat.cli.select_wallpaper", return_value="pick.png"),
            patch(
                "kanagawa_cat.cli.dms.get_wallpaper", return_value=str(selected_path)
            ),
            patch("kanagawa_cat.cli.dms.set_wallpaper") as set_wallpaper,
        ):
            result = self._main(arguments)

        self.assertEqual(result, 0)
        set_wallpaper.assert_not_called()
        self.assertFalse(self.state.exists())


if __name__ == "__main__":
    unittest.main()
