# Kanagawa Cat

Kanagawa Cat selects a 4K wallpaper based on the current weather, season, and time of day. It supports DankMaterialShell (DMS) and GNOME on Linux, with an experimental native menu-bar app for macOS.

- **Linux:** DMS 1.5.3 or GNOME 42+, with systemd user services. Setup is below.
- **macOS:** macOS 14+, built with Xcode. See the [macOS guide](macos/README.md).

Seasonal variants currently follow Northern Hemisphere months.

## Linux setup

You need Python 3.12 or newer, systemd, network access, GNU coreutils, findutils, grep, sed, and either DMS or GNOME. The GNOME backend requires `gsettings` and the `picture-uri` and `picture-uri-dark` background settings.

```sh
git clone --depth 1 https://github.com/schmidma/kanagawa-cat.git
cd kanagawa-cat
./install.sh
```

For a new configuration, the installer detects an active DMS or GNOME backend. It stops without installing if detection fails or is ambiguous. To select the backend explicitly, including when installing outside a graphical session, run one of:

```sh
KANAGAWA_CAT_BACKEND=dms ./install.sh
KANAGAWA_CAT_BACKEND=gnome ./install.sh
```

Existing configuration is preserved and is never redetected during an update.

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

The timer runs every 15 minutes while the graphical session is active. After a successful live update, connection-level weather failures leave the current wallpaper unchanged for a configurable one-hour grace period. Once that period expires, or when no successful update has been recorded, Kanagawa Cat applies its missing-cat unavailable-weather wallpaper. These expected no-connection outcomes return success. HTTP, decoding, and weather-response parsing errors instead apply the chaotic indeterminate-weather wallpaper and return a nonzero status. If the backend itself is unavailable, the current wallpaper is left unchanged.

On GNOME, Kanagawa Cat assigns the selected image to both the light and dark wallpaper settings. GNOME therefore keeps the same weather wallpaper when the appearance changes. Image placement and the lock-screen background are not modified.

## Usage

Run an update immediately:

```sh
kanagawa-cat
```

Show the installed version:

```sh
kanagawa-cat --version
```

Open-Meteo may use a nearby weather-model grid cell instead of the exact requested coordinates. Make a fresh, read-only request using the current configuration and print an OpenStreetMap link for the selected grid cell:

```sh
kanagawa-cat --show-grid-cell
```

To inspect a saved response without making a request instead:

```sh
kanagawa-cat --show-grid-cell --json-file response.json
```

Check the timer and recent update logs:

```sh
systemctl --user status kanagawa-cat.timer
journalctl --user -u kanagawa-cat.service -n 50
```

To update, pull a newer version and rerun `./install.sh`. Existing configuration and state are preserved. See [`CHANGELOG.md`](CHANGELOG.md) for user-visible changes.

To stop automatic updates:

```sh
systemctl --user disable --now kanagawa-cat.timer
```

Selection uses local time at the configured location. Seasonal variants currently follow Northern Hemisphere months. Coordinates are sent to Open-Meteo when weather is requested; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Remove

Disable automatic updates first:

```sh
systemctl --user disable --now kanagawa-cat.timer
```

On GNOME, select another background before deleting the installed wallpapers, or reset both background settings to their defaults:

```sh
gsettings reset org.gnome.desktop.background picture-uri
gsettings reset org.gnome.desktop.background picture-uri-dark
```

Then remove the installed files:

```sh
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

Set a Linux release version with `uv version VERSION`; uv updates `pyproject.toml` and `uv.lock`, and the installer embeds that metadata into the application. `install.sh` installs the Linux application directly from the source checkout. Wheel and package-index installation are not supported yet. For native macOS development, see the [macOS guide](macos/README.md#development).

## Licenses

The software is available under the [MIT License](LICENSE). The wallpapers are offered under [CC BY 4.0](LICENSE-ARTWORK), to the extent applicable rights exist.

For reuse, credit `Kanagawa Cat by schmidma`, note the use of OpenAI image generation, and indicate any modifications. See [`ARTWORK.md`](ARTWORK.md) for details.
