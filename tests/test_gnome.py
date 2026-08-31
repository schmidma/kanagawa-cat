"""Verify the GNOME GSettings subprocess boundary."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from unittest.mock import call, patch

from _support import PROJECT_ROOT  # noqa: F401 - bootstraps source imports

from kanagawa_cat import gnome


def completed(
    stdout: str = "", stderr: str = "", returncode: int = 0
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


def state(light: str, dark: str) -> gnome.WallpaperState:
    return gnome.WallpaperState(
        light=gnome.SettingValue(light, repr(light)),
        dark=gnome.SettingValue(dark, repr(dark)),
    )


class GnomeTests(unittest.TestCase):
    @patch("kanagawa_cat.gnome.subprocess.run")
    def test_get_checks_schema_writability_and_values(self, run) -> None:  # type: ignore[no-untyped-def]
        run.side_effect = [
            completed("picture-options\npicture-uri\npicture-uri-dark\n"),
            completed("true\n"),
            completed("true\n"),
            completed("'file:///light.png'\n"),
            completed("'file:///dark.png'\n"),
        ]

        wallpaper = gnome.get_wallpaper()

        self.assertEqual(wallpaper.light.value, "file:///light.png")
        self.assertEqual(wallpaper.dark.value, "file:///dark.png")
        self.assertEqual(
            [entry.args[0] for entry in run.call_args_list],
            [
                ["gsettings", "list-keys", gnome.SCHEMA],
                ["gsettings", "writable", gnome.SCHEMA, gnome.LIGHT_KEY],
                ["gsettings", "writable", gnome.SCHEMA, gnome.DARK_KEY],
                ["gsettings", "get", gnome.SCHEMA, gnome.LIGHT_KEY],
                ["gsettings", "get", gnome.SCHEMA, gnome.DARK_KEY],
            ],
        )

    def test_get_treats_process_failures_as_unavailable(self) -> None:
        failures = [
            FileNotFoundError("gsettings"),
            OSError("cannot execute"),
            subprocess.TimeoutExpired(cmd="gsettings", timeout=10),
        ]
        for failure in failures:
            with (
                self.subTest(failure=type(failure).__name__),
                patch("kanagawa_cat.gnome.subprocess.run", side_effect=failure),
                self.assertRaises(gnome.GnomeUnavailable),
            ):
                gnome.get_wallpaper()

    def test_get_rejects_missing_or_unwritable_keys(self) -> None:
        cases = [
            [completed("picture-uri\n")],
            [
                completed("picture-uri\npicture-uri-dark\n"),
                completed("false\n"),
            ],
            [
                completed("picture-uri\npicture-uri-dark\n"),
                completed("not-a-boolean\n"),
            ],
        ]
        for results in cases:
            with (
                self.subTest(results=results),
                patch("kanagawa_cat.gnome.subprocess.run", side_effect=results),
                self.assertRaises(gnome.GnomeUnavailable),
            ):
                gnome.get_wallpaper()

    @patch("kanagawa_cat.gnome.subprocess.run")
    def test_get_rejects_non_string_setting(self, run) -> None:  # type: ignore[no-untyped-def]
        run.side_effect = [
            completed("picture-uri\npicture-uri-dark\n"),
            completed("true\n"),
            completed("true\n"),
            completed("42\n"),
        ]

        with self.assertRaises(gnome.GnomeUnavailable):
            gnome.get_wallpaper()

    def test_is_selected_requires_both_appearance_variants(self) -> None:
        selected = Path("/wallpapers/Kanagawa Cat.png")
        uri = selected.resolve().as_uri()

        self.assertTrue(gnome.is_selected(state(uri, uri), selected))
        self.assertFalse(gnome.is_selected(state(uri, "file:///other.png"), selected))

    @patch("kanagawa_cat.gnome.subprocess.run", return_value=completed())
    def test_set_writes_only_differing_keys(self, run) -> None:  # type: ignore[no-untyped-def]
        selected = Path("/wallpapers/cat's-night.png")
        uri = selected.resolve().as_uri()
        previous = state(uri, "file:///old-dark.png")

        gnome.set_wallpaper(selected, previous)

        run.assert_called_once_with(
            ["gsettings", "set", gnome.SCHEMA, gnome.DARK_KEY, repr(uri)],
            check=False,
            capture_output=True,
            text=True,
            timeout=gnome.COMMAND_TIMEOUT_SECONDS,
        )

    @patch("kanagawa_cat.gnome.subprocess.run")
    def test_set_rolls_back_attempted_changes_in_reverse_order(self, run) -> None:  # type: ignore[no-untyped-def]
        run.side_effect = [
            completed(),
            completed(stderr="dark failed", returncode=1),
            completed(),
            completed(),
        ]
        previous = state("file:///old-light.png", "file:///old-dark.png")
        selected = Path("/wallpapers/new.png")
        expected = repr(selected.resolve().as_uri())

        with self.assertRaisesRegex(RuntimeError, "settings were restored"):
            gnome.set_wallpaper(selected, previous)

        self.assertEqual(
            run.call_args_list,
            [
                call(
                    ["gsettings", "set", gnome.SCHEMA, gnome.LIGHT_KEY, expected],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=gnome.COMMAND_TIMEOUT_SECONDS,
                ),
                call(
                    ["gsettings", "set", gnome.SCHEMA, gnome.DARK_KEY, expected],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=gnome.COMMAND_TIMEOUT_SECONDS,
                ),
                call(
                    [
                        "gsettings",
                        "set",
                        gnome.SCHEMA,
                        gnome.DARK_KEY,
                        previous.dark.serialized,
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=gnome.COMMAND_TIMEOUT_SECONDS,
                ),
                call(
                    [
                        "gsettings",
                        "set",
                        gnome.SCHEMA,
                        gnome.LIGHT_KEY,
                        previous.light.serialized,
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=gnome.COMMAND_TIMEOUT_SECONDS,
                ),
            ],
        )

    @patch("kanagawa_cat.gnome.subprocess.run")
    def test_set_reports_primary_and_rollback_failures(self, run) -> None:  # type: ignore[no-untyped-def]
        run.side_effect = [
            completed(stderr="write failed", returncode=1),
            completed(stderr="restore failed", returncode=1),
        ]

        with self.assertRaisesRegex(RuntimeError, "rollback also failed"):
            gnome.set_wallpaper(
                Path("/wallpapers/new.png"),
                state("file:///old-light.png", "file:///old-dark.png"),
            )


if __name__ == "__main__":
    unittest.main()
