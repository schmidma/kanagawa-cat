"""Verify project and runtime version metadata."""

from __future__ import annotations

import os
import subprocess
import sys
import tomllib
import unittest

from _support import PROJECT_ROOT, SRC_ROOT

from kanagawa_cat import __version__
from kanagawa_cat.cli import DEFAULT_USER_AGENT


class VersionTests(unittest.TestCase):
    def test_runtime_and_lock_versions_match_project_metadata(self) -> None:
        with (PROJECT_ROOT / "pyproject.toml").open("rb") as file:
            project_version = tomllib.load(file)["project"]["version"]
        with (PROJECT_ROOT / "uv.lock").open("rb") as file:
            packages = tomllib.load(file)["package"]
        locked_project = next(
            package for package in packages if package["name"] == "kanagawa-cat"
        )

        self.assertEqual(__version__, project_version)
        self.assertEqual(locked_project["version"], project_version)
        self.assertTrue(
            DEFAULT_USER_AGENT.startswith(f"kanagawa-cat/{project_version} ")
        )

    def test_module_reports_project_version(self) -> None:
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(SRC_ROOT)

        result = subprocess.run(
            [sys.executable, "-m", "kanagawa_cat", "--version"],
            check=False,
            capture_output=True,
            text=True,
            env=environment,
            timeout=10,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"kanagawa-cat {__version__}\n")


if __name__ == "__main__":
    unittest.main()
