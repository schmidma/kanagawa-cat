"""Verify installation in an isolated user environment."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import struct
import subprocess
import tempfile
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
        shutil.copy2(
            PROJECT_ROOT / "config.example.toml",
            self.project / "config.example.toml",
        )
        shutil.copytree(PROJECT_ROOT / "src", self.project / "src")
        shutil.copytree(PROJECT_ROOT / "systemd", self.project / "systemd")
        (self.project / "wallpapers").mkdir()
        self._replace_source_assets("tiny.png", tiny_png(10))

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
                "PATH": f"{self.fake_bin}:{os.environ['PATH']}",
                "SYSTEMCTL_LOG": str(self.systemctl_log),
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

    def test_invalid_source_creates_no_installation_paths(self) -> None:
        (self.project / "wallpapers/undeclared.png").write_bytes(tiny_png(90))

        failed = self._run_installer()

        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(list(self.home.iterdir()), [])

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
        with zipfile.ZipFile(app) as archive:
            self.assertFalse(any("__pycache__" in name for name in archive.namelist()))
            self.assertIn("kanagawa_cat/cli.py", archive.namelist())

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
