"""Verify installation in an isolated user environment."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
import zlib
from pathlib import Path

from _support import PROJECT_ROOT


def png_chunk(kind: bytes, data: bytes) -> bytes:
    checksum = zlib.crc32(kind + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)


def tiny_png(red: int) -> bytes:
    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    scanline = bytes((0, red, 20, 30))
    return (
        signature
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", zlib.compress(scanline))
        + png_chunk(b"IEND", b"")
    )


class InstallerIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.project = self.root / "project"
        self.home = self.root / "home"
        self.fake_bin = self.root / "fake-bin"
        self.systemctl_log = self.root / "systemctl.log"
        self.project.mkdir()
        self.home.mkdir()
        self.fake_bin.mkdir()

        shutil.copy2(PROJECT_ROOT / "install.sh", self.project / "install.sh")
        shutil.copy2(PROJECT_ROOT / "pyproject.toml", self.project / "pyproject.toml")
        shutil.copy2(
            PROJECT_ROOT / "config.example.toml",
            self.project / "config.example.toml",
        )
        shutil.copytree(PROJECT_ROOT / "src", self.project / "src")
        shutil.copytree(PROJECT_ROOT / "systemd", self.project / "systemd")
        (self.project / "wallpapers").mkdir()
        self._replace_source_assets("tiny.png", tiny_png(10))

        (self.fake_bin / "python3").symlink_to(sys.executable)
        for executable in (
            "chmod",
            "cp",
            "dirname",
            "find",
            "grep",
            "mkdir",
            "mktemp",
            "mv",
            "rm",
            "sed",
            "sha256sum",
            "tr",
        ):
            source = shutil.which(executable)
            if source is None:
                self.fail(f"test prerequisite not found: {executable}")
            (self.fake_bin / executable).symlink_to(source)

        dms = self.fake_bin / "dms"
        dms.write_text(
            "#!/bin/sh\n"
            '[ "$#" -eq 4 ] && [ "$1" = ipc ] && [ "$2" = call ] &&\n'
            '  [ "$3" = wallpaper ] && [ "$4" = get ] || exit 64\n'
            "case ${DMS_DETECT_MODE:-success} in\n"
            "  success) printf '/wallpapers/current.png\\n' ;;\n"
            "  empty) exit 0 ;;\n"
            "  error) printf 'ERROR: incompatible\\n' ;;\n"
            "  failure) exit 1 ;;\n"
            "  *) exit 65 ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        dms.chmod(0o755)
        gsettings = self.fake_bin / "gsettings"
        gsettings.write_text(
            "#!/bin/sh\n"
            '[ "${GNOME_KEYS_AVAILABLE:-0}" = 1 ] || exit 1\n'
            "schema=org.gnome.desktop.background\n"
            "case ${1:-} in\n"
            "  list-keys)\n"
            '    [ "$#" -eq 2 ] && [ "$2" = "$schema" ] || exit 64\n'
            "    printf 'picture-options\\n'\n"
            "    [ \"${GNOME_MISSING_KEY:-}\" = picture-uri ] || printf 'picture-uri\\n'\n"
            "    [ \"${GNOME_MISSING_KEY:-}\" = picture-uri-dark ] || printf 'picture-uri-dark\\n' ;;\n"
            "  writable)\n"
            '    [ "$#" -eq 3 ] && [ "$2" = "$schema" ] || exit 64\n'
            '    if [ "${GNOME_UNWRITABLE_KEY:-}" = "${3:-}" ]; then\n'
            "      printf 'false\\n'\n"
            "    else\n"
            "      printf 'true\\n'\n"
            "    fi ;;\n"
            "  get)\n"
            '    [ "$#" -eq 3 ] && [ "$2" = "$schema" ] || exit 64\n'
            '    [ "${GNOME_UNREADABLE_KEY:-}" != "${3:-}" ] || exit 1\n'
            "    printf \"'file:///wallpapers/current.png'\\n\" ;;\n"
            "  *) exit 1 ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        gsettings.chmod(0o755)

        systemctl = self.fake_bin / "systemctl"
        systemctl.write_text(
            '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$SYSTEMCTL_LOG"\nexit 0\n',
            encoding="utf-8",
        )
        systemctl.chmod(0o755)
        self.environment = os.environ.copy()
        self.environment.update(
            {
                "HOME": str(self.home),
                "PATH": str(self.fake_bin),
                "SYSTEMCTL_LOG": str(self.systemctl_log),
                "DMS_DETECT_MODE": "success",
                "GNOME_KEYS_AVAILABLE": "1",
                "XDG_CURRENT_DESKTOP": "Hyprland",
            }
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _replace_source_assets(self, name: str, content: bytes) -> None:
        wallpapers = self.project / "wallpapers"
        for path in wallpapers.iterdir():
            path.unlink()
        (wallpapers / name).write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        (wallpapers / "SHA256SUMS").write_text(f"{digest}  {name}\n", encoding="utf-8")

    def _run_installer(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.project / "install.sh")],
            check=False,
            capture_output=True,
            text=True,
            env=self.environment,
            timeout=30,
        )

    def _installed_snapshot(self) -> dict[str, tuple[int, bytes]]:
        snapshot: dict[str, tuple[int, bytes]] = {}
        for path in self.home.rglob("*"):
            if path.is_file():
                snapshot[str(path.relative_to(self.home))] = (
                    stat.S_IMODE(path.stat().st_mode),
                    path.read_bytes(),
                )
        return snapshot

    def _installed_backend(self) -> str:
        config = self.home / ".config/kanagawa-cat/config.toml"
        with config.open("rb") as config_file:
            data = tomllib.load(config_file)
        return data["wallpaper"]["backend"]

    def test_detects_dms_for_new_configuration(self) -> None:
        result = self._run_installer()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._installed_backend(), "dms")
        self.assertIn("Wallpaper backend: dms (DMS IPC)", result.stdout)

    def test_dms_detection_rejects_invalid_responses(self) -> None:
        self.environment["XDG_CURRENT_DESKTOP"] = "Hyprland"
        for mode in ("empty", "error", "failure"):
            with self.subTest(mode=mode):
                self.environment["DMS_DETECT_MODE"] = mode

                failed = self._run_installer()

                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("could not detect", failed.stderr)
                self.assertEqual(list(self.home.iterdir()), [])

    def test_detects_gnome_for_new_configuration(self) -> None:
        self.environment["DMS_DETECT_MODE"] = "failure"
        self.environment["XDG_CURRENT_DESKTOP"] = "ubuntu:GNOME"

        result = self._run_installer()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._installed_backend(), "gnome")
        self.assertIn("Wallpaper backend: gnome (GNOME session)", result.stdout)

    def test_explicit_backend_bypasses_session_detection(self) -> None:
        for backend in ("dms", "gnome"):
            with self.subTest(backend=backend):
                shutil.rmtree(self.home)
                self.home.mkdir()
                self.environment["KANAGAWA_CAT_BACKEND"] = backend
                self.environment["DMS_DETECT_MODE"] = "failure"
                self.environment["XDG_CURRENT_DESKTOP"] = ""
                self.environment["GNOME_KEYS_AVAILABLE"] = "1"

                result = self._run_installer()

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self._installed_backend(), backend)
                self.assertIn("environment override", result.stdout)

    def test_no_or_ambiguous_detection_creates_no_installation_paths(self) -> None:
        cases = [
            {"DMS_DETECT_MODE": "failure", "XDG_CURRENT_DESKTOP": "Hyprland"},
            {"DMS_DETECT_MODE": "success", "XDG_CURRENT_DESKTOP": "GNOME"},
        ]
        for environment in cases:
            with self.subTest(environment=environment):
                self.environment.update(environment)
                failed = self._run_installer()

                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("KANAGAWA_CAT_BACKEND", failed.stderr)
                self.assertEqual(list(self.home.iterdir()), [])

    def test_gnome_detection_rejects_unusable_keys(self) -> None:
        self.environment["DMS_DETECT_MODE"] = "failure"
        self.environment["XDG_CURRENT_DESKTOP"] = "GNOME"
        cases = [
            ("GNOME_MISSING_KEY", "picture-uri"),
            ("GNOME_MISSING_KEY", "picture-uri-dark"),
            ("GNOME_UNWRITABLE_KEY", "picture-uri"),
            ("GNOME_UNWRITABLE_KEY", "picture-uri-dark"),
            ("GNOME_UNREADABLE_KEY", "picture-uri"),
            ("GNOME_UNREADABLE_KEY", "picture-uri-dark"),
        ]
        for variable, key in cases:
            with self.subTest(variable=variable, key=key):
                self.environment[variable] = key

                failed = self._run_installer()

                self.assertNotEqual(failed.returncode, 0)
                self.assertIn("could not detect", failed.stderr)
                self.assertEqual(list(self.home.iterdir()), [])
                self.environment.pop(variable)

    def test_explicit_dms_requires_executable(self) -> None:
        (self.fake_bin / "dms").unlink()
        self.environment["KANAGAWA_CAT_BACKEND"] = "dms"

        failed = self._run_installer()

        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("requires the dms executable", failed.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_invalid_or_unsupported_override_creates_no_installation_paths(
        self,
    ) -> None:
        cases = [
            {"KANAGAWA_CAT_BACKEND": "automatic"},
            {
                "KANAGAWA_CAT_BACKEND": "gnome",
                "GNOME_KEYS_AVAILABLE": "0",
            },
        ]
        for environment in cases:
            with self.subTest(environment=environment):
                self.environment.update(environment)
                failed = self._run_installer()

                self.assertNotEqual(failed.returncode, 0)
                self.assertEqual(list(self.home.iterdir()), [])
                self.environment.pop("KANAGAWA_CAT_BACKEND", None)
                self.environment["GNOME_KEYS_AVAILABLE"] = "1"

    def test_invalid_source_creates_no_installation_paths(self) -> None:
        (self.project / "wallpapers/undeclared.png").write_bytes(tiny_png(90))

        failed = self._run_installer()

        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_missing_project_version_creates_no_installation_paths(self) -> None:
        (self.project / "pyproject.toml").write_text(
            '[project]\nname = "kanagawa-cat"\n', encoding="utf-8"
        )

        failed = self._run_installer()

        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_malformed_project_metadata_preserves_existing_installation(self) -> None:
        first = self._run_installer()
        self.assertEqual(first.returncode, 0, first.stderr)
        before_failure = self._installed_snapshot()
        (self.project / "pyproject.toml").write_text("[project\n", encoding="utf-8")

        failed = self._run_installer()

        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(self._installed_snapshot(), before_failure)

    def test_rerun_preserves_config_and_invalid_source_changes_nothing(self) -> None:
        first = self._run_installer()
        self.assertEqual(first.returncode, 0, first.stderr)

        app = self.home / ".local/bin/kanagawa-cat"
        installed_wallpapers = self.home / ".local/share/kanagawa-cat/wallpapers"
        config = self.home / ".config/kanagawa-cat/config.toml"
        service = self.home / ".config/systemd/user/kanagawa-cat.service"
        timer = self.home / ".config/systemd/user/kanagawa-cat.timer"

        expected_files = {
            ".local/bin/kanagawa-cat",
            ".local/share/kanagawa-cat/wallpapers/tiny.png",
            ".local/share/kanagawa-cat/wallpapers/SHA256SUMS",
            ".config/kanagawa-cat/config.toml",
            ".config/systemd/user/kanagawa-cat.service",
            ".config/systemd/user/kanagawa-cat.timer",
        }
        self.assertEqual(set(self._installed_snapshot()), expected_files)
        self.assertTrue(os.access(app, os.X_OK))
        help_result = subprocess.run(
            [str(app), "--help"],
            check=False,
            capture_output=True,
            text=True,
            env=self.environment,
            timeout=10,
        )
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("--dry-run", help_result.stdout)
        with (self.project / "pyproject.toml").open("rb") as file:
            project_version = tomllib.load(file)["project"]["version"]
        version_result = subprocess.run(
            [str(app), "--version"],
            check=False,
            capture_output=True,
            text=True,
            env=self.environment,
            timeout=10,
        )
        self.assertEqual(version_result.returncode, 0, version_result.stderr)
        self.assertEqual(version_result.stdout, f"kanagawa-cat {project_version}\n")
        with zipfile.ZipFile(app) as archive:
            self.assertFalse(any("__pycache__" in name for name in archive.namelist()))
            self.assertIn("kanagawa_cat/cli.py", archive.namelist())
            self.assertIn("kanagawa_cat/gnome.py", archive.namelist())
            self.assertIn("kanagawa_cat/_project_metadata.toml", archive.namelist())

        service_text = service.read_text(encoding="utf-8")
        self.assertIn(
            "ExecStart=%h/.local/bin/kanagawa-cat "
            "--config %h/.config/kanagawa-cat/config.toml "
            "--wallpaper-dir %h/.local/share/kanagawa-cat/wallpapers "
            "--state-dir %h/.local/state/kanagawa-cat",
            service_text,
        )
        self.assertTrue(timer.is_file())

        custom_config = "[location]\nlatitude = 12.5\nlongitude = 34.5\n"
        config.write_text(custom_config, encoding="utf-8")
        self.environment["DMS_DETECT_MODE"] = "failure"
        self.environment["KANAGAWA_CAT_BACKEND"] = "invalid-but-ignored"
        replacement = tiny_png(200)
        self._replace_source_assets("replacement.png", replacement)

        second = self._run_installer()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(config.read_text(encoding="utf-8"), custom_config)
        self.assertEqual(
            {path.name for path in installed_wallpapers.iterdir()},
            {"replacement.png", "SHA256SUMS"},
        )
        self.assertEqual(
            (installed_wallpapers / "replacement.png").read_bytes(), replacement
        )

        before_failure = self._installed_snapshot()
        (self.project / "wallpapers/undeclared.png").write_bytes(tiny_png(90))
        failed = self._run_installer()
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(self._installed_snapshot(), before_failure)

        calls = self.systemctl_log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            calls,
            [
                "--user show-environment",
                "--user daemon-reload",
                "--user show-environment",
                "--user daemon-reload",
            ],
        )
        self.assertFalse(
            any(
                forbidden in call.split()
                for call in calls
                for forbidden in ("enable", "start", "stop")
            )
        )


if __name__ == "__main__":
    unittest.main()
