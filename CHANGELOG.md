# Changelog

This changelog records user-visible changes to Kanagawa Cat. Its format is based on
[Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and the project
follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Snow-covered daytime, dusk, and cloudy-night scenes selected from reported snow depth.
- A chaotic indeterminate-weather wallpaper for unknown weather codes and local pre-application or weather-response errors.
- A missing-cat unavailable-weather wallpaper for connection-level weather failures.
- A `kanagawa-cat --version` command.
- A `kanagawa-cat --show-grid-cell` command that prints an OpenStreetMap link for the Open-Meteo grid cell selected for the current configuration or a supplied response.
- Configuration for the Open-Meteo request timeout and total attempt count.

### Changed

- Current rain, snowfall, rain-shower, cloud, fog, and mist selection now combines WMO conditions with direct measurements without downgrading reported severity.
- Post-rain scenes now require more than 0.1 mm of combined hourly rain and showers; historical WMO codes alone no longer mark the ground as wet.
- Morning, golden-afternoon, and dusk periods now follow the configured location's sunrise and sunset.
- Connection-level weather failures now preserve the current wallpaper for one hour after the last successful live update, then apply the unavailable-weather fallback and return success.
- HTTP, decoding, and weather-response parsing errors apply the indeterminate wallpaper and return a nonzero status.
- An unavailable wallpaper backend now returns a nonzero status while leaving the current wallpaper unchanged.
