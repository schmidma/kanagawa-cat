"""Read the application version from project metadata."""

from __future__ import annotations

import tomllib
from importlib.resources import files
from pathlib import Path
from typing import cast

_EMBEDDED_METADATA = "_project_metadata.toml"


def _version_from_toml(text: str) -> str:
    data = cast(dict[str, object], tomllib.loads(text))
    project_value = data.get("project")
    if not isinstance(project_value, dict):
        raise RuntimeError("project metadata has no [project] table")
    project = cast(dict[str, object], project_value)
    version = project.get("version")
    if not isinstance(version, str) or not version:
        raise RuntimeError("project metadata has no version")
    return version


def _load_version() -> str:
    embedded = files("kanagawa_cat").joinpath(_EMBEDDED_METADATA)
    if embedded.is_file():
        return _version_from_toml(embedded.read_text(encoding="utf-8"))

    source_metadata = Path(__file__).resolve().parents[2] / "pyproject.toml"
    try:
        return _version_from_toml(source_metadata.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RuntimeError("kanagawa-cat version metadata is unavailable") from exc


__version__ = _load_version()
