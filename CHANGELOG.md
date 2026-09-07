# Changelog

This changelog records user-visible changes to Kanagawa Cat. Its format is based on
[Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and the project
follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Snow-covered daytime, dusk, and cloudy-night scenes selected from reported snow depth.
- An indeterminate-weather wallpaper for unknown weather codes and recoverable pre-application failures.
- A `kanagawa-cat --version` command.
- Configuration for the Open-Meteo request timeout and total attempt count.

### Changed

- Rain, snowfall, rain-shower, cloud, fog, and mist selection now combines WMO conditions with direct measurements without downgrading reported severity.
- Morning, golden-afternoon, and dusk periods now follow the configured location's sunrise and sunset.
- Weather acquisition, parsing, or selection failures now apply the indeterminate wallpaper when the backend is available and return a nonzero status.
- An unavailable wallpaper backend now returns a nonzero status while leaving the current wallpaper unchanged.
