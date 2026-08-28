# Kanagawa Cat

Kanagawa Cat selects a coordinated 4K wallpaper for the current weather, season, and time of day, then applies it through DankMaterialShell (DMS).

This is an experimental Linux project. It currently targets DMS 1.5.3, systemd user services, and Northern Hemisphere seasons.

## Setup

You need Python 3.12 or newer, DMS, systemd, network access, and GNU coreutils/findutils.

```sh
git clone --depth 1 https://github.com/schmidma/kanagawa-cat.git
cd kanagawa-cat
./install.sh
```

Set your coordinates in `~/.config/kanagawa-cat/config.toml`, using [`config.example.toml`](config.example.toml) as reference:

```toml
[location]
latitude = 53.5511
longitude = 9.9937
```

Check the result without changing your wallpaper:

```sh
kanagawa-cat --dry-run
```

Then enable automatic updates:

```sh
systemctl --user enable --now kanagawa-cat.timer
```

The timer runs every 15 minutes while the graphical session is active. If DMS or fresh weather data is unavailable, the current wallpaper is left unchanged.

## Usage

Run an update immediately:

```sh
kanagawa-cat
```

Inspect scheduled updates:

```sh
systemctl --user status kanagawa-cat.timer
journalctl --user -u kanagawa-cat.service -n 50
```

To update, pull a newer version and rerun `./install.sh`. Existing configuration and state are preserved.

To stop automatic updates:

```sh
systemctl --user disable --now kanagawa-cat.timer
```

Selection uses local time at the configured location. Seasonal variants currently follow Northern Hemisphere months. Coordinates are sent to Open-Meteo when weather is requested; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Remove

```sh
systemctl --user disable --now kanagawa-cat.timer
rm -f ~/.config/systemd/user/kanagawa-cat.service \
      ~/.config/systemd/user/kanagawa-cat.timer \
      ~/.local/bin/kanagawa-cat
rm -rf ~/.local/share/kanagawa-cat
systemctl --user daemon-reload
```

Configuration and state are kept in `~/.config/kanagawa-cat` and `~/.local/state/kanagawa-cat` until you remove them.

## Development

```sh
uv sync --locked
uv run python -m unittest discover -s tests
uv run ruff check .
uv run ruff format --check .
uv run basedpyright
```

The preview is installed from source with `install.sh`; wheel and package-index installation are not supported yet.

## Licenses

The software is available under the [MIT License](LICENSE). The wallpapers are offered under [CC BY 4.0](LICENSE-ARTWORK), to the extent applicable rights exist.

For reuse, credit `Kanagawa Cat by schmidma`, note that the images were generated with OpenAI image generation, and indicate modifications. See [`ARTWORK.md`](ARTWORK.md) for the generation process.
