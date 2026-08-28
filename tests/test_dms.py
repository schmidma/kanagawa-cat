"""DMS subprocess boundary tests."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from _support import PROJECT_ROOT  # noqa: F401 - bootstraps source imports

from kanagawa_cat import dms


class DmsTests(unittest.TestCase):
    @patch("kanagawa_cat.dms.subprocess.run")
    def test_get_success_constructs_expected_command(self, run) -> None:  # type: ignore[no-untyped-def]
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="/wallpapers/current.png\n", stderr=""
        )

        self.assertEqual(dms.get_wallpaper(), "/wallpapers/current.png")
        run.assert_called_once_with(
            ["dms", "ipc", "call", "wallpaper", "get"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )

    @patch("kanagawa_cat.dms.subprocess.run")
    def test_set_success_constructs_expected_command(self, run) -> None:  # type: ignore[no-untyped-def]
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="OK\n", stderr=""
        )
        path = Path("/wallpapers/selected.png")

        dms.set_wallpaper(path)

        run.assert_called_once_with(
            ["dms", "ipc", "call", "wallpaper", "set", str(path)],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )

    def test_get_reports_absent_error_and_timeout_as_unavailable(self) -> None:
        failures = [
            FileNotFoundError("dms"),
            OSError("cannot execute"),
            subprocess.TimeoutExpired(cmd="dms", timeout=10),
        ]
        for failure in failures:
            with (
                self.subTest(failure=type(failure).__name__),
                patch("kanagawa_cat.dms.subprocess.run", side_effect=failure),
                self.assertRaises(dms.DmsUnavailable),
            ):
                dms.get_wallpaper()

    def test_get_rejects_unsuccessful_or_incompatible_results(self) -> None:
        results = [
            subprocess.CompletedProcess([], 1, stdout="", stderr="failed"),
            subprocess.CompletedProcess([], 0, stdout="", stderr=""),
            subprocess.CompletedProcess([], 0, stdout="ERROR: unsupported", stderr=""),
        ]
        for result in results:
            with (
                self.subTest(returncode=result.returncode, stdout=result.stdout),
                patch("kanagawa_cat.dms.subprocess.run", return_value=result),
                self.assertRaises(dms.DmsUnavailable),
            ):
                dms.get_wallpaper()

    def test_set_reports_absence_os_error_and_timeout(self) -> None:
        failures = [
            FileNotFoundError("dms"),
            OSError("cannot execute"),
            subprocess.TimeoutExpired(cmd="dms", timeout=20),
        ]
        for failure in failures:
            with (
                self.subTest(failure=type(failure).__name__),
                patch("kanagawa_cat.dms.subprocess.run", side_effect=failure),
                self.assertRaises(RuntimeError),
            ):
                dms.set_wallpaper(Path("selected.png"))

    def test_set_rejects_command_error(self) -> None:
        results = [
            subprocess.CompletedProcess([], 1, stdout="", stderr="failed"),
            subprocess.CompletedProcess([], 0, stdout="ERROR: unsupported", stderr=""),
        ]
        for result in results:
            with (
                self.subTest(returncode=result.returncode, stdout=result.stdout),
                patch("kanagawa_cat.dms.subprocess.run", return_value=result),
                self.assertRaises(RuntimeError),
            ):
                dms.set_wallpaper(Path("selected.png"))


if __name__ == "__main__":
    unittest.main()
