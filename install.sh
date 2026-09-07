#!/bin/sh
set -eu

fail() {
    printf 'kanagawa-cat installer: %s\n' "$*" >&2
    exit 1
}

[ -n "${HOME:-}" ] || fail 'HOME is not set'
command -v python3 >/dev/null 2>&1 || fail 'python3 is required'
command -v grep >/dev/null 2>&1 || fail 'grep is required'
command -v sed >/dev/null 2>&1 || fail 'sed is required'
command -v tr >/dev/null 2>&1 || fail 'tr is required'
command -v sha256sum >/dev/null 2>&1 || fail 'sha256sum is required'
python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 12))' ||
    fail 'Python 3.12 or newer is required'
python_path=$(python3 -c '
import os, sys
path = sys.executable
if not os.path.isabs(path) or any(c.isspace() for c in path):
    raise SystemExit(1)
print(path)
') || fail 'the zipapp shebang requires an absolute Python path without whitespace or newlines'

case $0 in
    */*) ;;
    *) fail 'run the installer by path, for example ./install.sh' ;;
esac
root_dir=$("$python_path" -c \
    'import os, sys; print(os.path.dirname(os.path.realpath(sys.argv[1])))' \
    "$0") || fail 'could not locate the source root'

[ -d "$root_dir/src/kanagawa_cat" ] || fail 'src/kanagawa_cat is missing'
[ -f "$root_dir/pyproject.toml" ] || fail 'pyproject.toml is missing'
[ -f "$root_dir/wallpapers/SHA256SUMS" ] || fail 'wallpaper checksums are missing'
project_version=$("$python_path" -c '
import sys, tomllib
with open(sys.argv[1], "rb") as file:
    version = tomllib.load(file).get("project", {}).get("version")
if not isinstance(version, str) or not version:
    raise SystemExit(1)
print(version)
' "$root_dir/pyproject.toml") || fail 'project version is missing or invalid'
[ -f "$root_dir/config.example.toml" ] || fail 'config.example.toml is missing'
[ -f "$root_dir/systemd/kanagawa-cat.service" ] || fail 'service unit is missing'
[ -f "$root_dir/systemd/kanagawa-cat.timer" ] || fail 'timer unit is missing'

bin_dir=$HOME/.local/bin
wallpaper_parent=$HOME/.local/share/kanagawa-cat
wallpaper_dir=$wallpaper_parent/wallpapers
app_config_dir=$HOME/.config/kanagawa-cat
config_file=$app_config_dir/config.toml
user_unit_dir=$HOME/.config/systemd/user

has_gnome_requirements() {
    command -v gsettings >/dev/null 2>&1 || return 1
    keys=$(gsettings list-keys org.gnome.desktop.background 2>/dev/null) || return 1
    printf '%s\n' "$keys" | grep -qx 'picture-uri' || return 1
    printf '%s\n' "$keys" | grep -qx 'picture-uri-dark'
}

has_active_gnome_backend() {
    has_gnome_requirements || return 1
    for key in picture-uri picture-uri-dark; do
        [ "$(gsettings writable org.gnome.desktop.background "$key" 2>/dev/null)" = true ] ||
            return 1
        gsettings get org.gnome.desktop.background "$key" >/dev/null 2>&1 || return 1
    done
}

has_active_dms_backend() {
    command -v dms >/dev/null 2>&1 || return 1
    "$python_path" - <<'PY'
import subprocess

try:
    result = subprocess.run(
        ["dms", "ipc", "call", "wallpaper", "get"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=10,
    )
except (OSError, subprocess.TimeoutExpired):
    raise SystemExit(1)
current = result.stdout.strip()
raise SystemExit(result.returncode != 0 or not current or current.startswith("ERROR:"))
PY
}

new_config_backend=
backend_source=
if [ ! -e "$config_file" ] && [ ! -L "$config_file" ]; then
    if [ -n "${KANAGAWA_CAT_BACKEND:-}" ]; then
        case $KANAGAWA_CAT_BACKEND in
            dms)
                command -v dms >/dev/null 2>&1 ||
                    fail 'KANAGAWA_CAT_BACKEND=dms requires the dms executable'
                ;;
            gnome)
                has_gnome_requirements ||
                    fail 'KANAGAWA_CAT_BACKEND=gnome requires gsettings with picture-uri and picture-uri-dark'
                ;;
            *) fail 'KANAGAWA_CAT_BACKEND must be "dms" or "gnome"' ;;
        esac
        new_config_backend=$KANAGAWA_CAT_BACKEND
        backend_source='environment override'
    else
        gnome_detected=false
        dms_detected=false
        desktop=$(printf '%s' "${XDG_CURRENT_DESKTOP:-}" | tr '[:upper:]' '[:lower:]')
        case :$desktop: in
            *:gnome:*) has_active_gnome_backend && gnome_detected=true ;;
        esac
        has_active_dms_backend && dms_detected=true

        if [ "$gnome_detected" = true ] && [ "$dms_detected" = true ]; then
            fail 'both GNOME and DMS wallpaper backends were detected; rerun with KANAGAWA_CAT_BACKEND=gnome or KANAGAWA_CAT_BACKEND=dms'
        elif [ "$gnome_detected" = true ]; then
            new_config_backend=gnome
            backend_source='GNOME session'
        elif [ "$dms_detected" = true ]; then
            new_config_backend=dms
            backend_source='DMS IPC'
        else
            fail 'could not detect a wallpaper backend; rerun with KANAGAWA_CAT_BACKEND=gnome or KANAGAWA_CAT_BACKEND=dms'
        fi
    fi
fi

active_temp=
stage_dir=
wallpaper_stage=
wallpaper_backup_root=
wallpaper_backup=
cleanup() {
    [ -z "$active_temp" ] || rm -f -- "$active_temp"
    if [ -n "$wallpaper_backup" ] &&
        { [ -e "$wallpaper_backup" ] || [ -L "$wallpaper_backup" ]; }; then
        if [ ! -e "$wallpaper_dir" ] && [ ! -L "$wallpaper_dir" ]; then
            mv -T -- "$wallpaper_backup" "$wallpaper_dir" 2>/dev/null || true
        else
            rm -rf -- "$wallpaper_backup"
        fi
    fi
    [ -z "$wallpaper_stage" ] || rm -rf -- "$wallpaper_stage"
    [ -z "$wallpaper_backup_root" ] || rm -rf -- "$wallpaper_backup_root"
    [ -z "$stage_dir" ] || rm -rf -- "$stage_dir"
}
trap cleanup 0
trap 'exit 1' HUP INT TERM

reject_file_destination() {
    [ ! -d "$1" ] && [ ! -L "$1" ] ||
        fail "cannot replace a directory or symlink with a file: $1"
}

install_atomic() {
    source_file=$1
    destination=$2
    mode=$3
    reject_file_destination "$destination"
    destination_dir=$(dirname "$destination")
    active_temp=$(mktemp "$destination_dir/.kanagawa-cat.XXXXXX")
    cp -- "$source_file" "$active_temp"
    chmod "$mode" "$active_temp"
    mv -fT -- "$active_temp" "$destination"
    active_temp=
}

# Stage and validate all inputs outside the installation directories.
stage_dir=$(mktemp -d "${TMPDIR:-/tmp}/kanagawa-cat.XXXXXX") ||
    fail 'could not create a temporary staging directory'
staged_sources=$stage_dir/app
staged_zipapp=$stage_dir/kanagawa-cat
staged_wallpapers=$stage_dir/wallpapers
staged_service=$stage_dir/kanagawa-cat.service
staged_timer=$stage_dir/kanagawa-cat.timer
staged_config=$stage_dir/config.toml
mkdir -p "$staged_sources" "$staged_wallpapers"
(
    cd "$root_dir/src"
    find kanagawa_cat -type f -name '*.py' \
        -exec cp --parents -- {} "$staged_sources" \;
)
cp -- "$root_dir/pyproject.toml" \
    "$staged_sources/kanagawa_cat/_project_metadata.toml"
[ -f "$staged_sources/kanagawa_cat/cli.py" ] || fail 'application source is incomplete'
"$python_path" -m zipapp "$staged_sources" \
    --compress \
    --main 'kanagawa_cat.cli:main' \
    --python "$python_path" \
    --output "$staged_zipapp"
chmod 755 "$staged_zipapp"
"$staged_zipapp" --help >/dev/null || fail 'staged application failed its --help check'
[ "$("$staged_zipapp" --version)" = "kanagawa-cat $project_version" ] ||
    fail 'staged application reported the wrong version'

find "$root_dir/wallpapers" -mindepth 1 -maxdepth 1 -name '*.png' \
    -exec cp -- {} "$staged_wallpapers/" \;
cp -- "$root_dir/wallpapers/SHA256SUMS" "$staged_wallpapers/"
if ! "$python_path" - "$staged_wallpapers" <<'PY'
from pathlib import Path
import re
import sys

root = Path(sys.argv[1])
lines = (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
names: list[str] = []
for line in lines:
    match = re.fullmatch(r"[0-9a-fA-F]{64}  ([^/]+\.png)", line)
    if match is None or match.group(1) in names:
        raise SystemExit("invalid or duplicate PNG entry in SHA256SUMS")
    names.append(match.group(1))
actual = sorted(path.name for path in root.iterdir() if path.suffix == ".png")
if not names or sorted(names) != actual:
    raise SystemExit("PNG filenames do not exactly match SHA256SUMS")
PY
then
    fail 'wallpaper filename validation failed'
fi
(
    cd "$staged_wallpapers"
    sha256sum --strict -c SHA256SUMS >/dev/null
) || fail 'wallpaper checksum verification failed'

cp -- "$root_dir/systemd/kanagawa-cat.service" "$staged_service"
cp -- "$root_dir/systemd/kanagawa-cat.timer" "$staged_timer"
if [ -n "$new_config_backend" ]; then
    default_backend='backend = "dms"'
    backend_matches=$(grep -cx "$default_backend" \
        "$root_dir/config.example.toml" || true)
    [ "$backend_matches" -eq 1 ] ||
        fail 'config.example.toml must contain exactly one default backend'
    sed "s/^backend = \"dms\"$/backend = \"$new_config_backend\"/" \
        "$root_dir/config.example.toml" >"$staged_config"
else
    cp -- "$root_dir/config.example.toml" "$staged_config"
fi
[ -s "$staged_service" ] && [ -s "$staged_timer" ] ||
    fail 'staged systemd service or timer is empty'
"$python_path" -c 'import sys, tomllib; tomllib.load(open(sys.argv[1], "rb"))' \
    "$staged_config" || fail 'example configuration is invalid TOML'

# Create standard user directories only after validating all inputs.
mkdir -p "$bin_dir" "$app_config_dir" "$user_unit_dir" "$wallpaper_parent"
reject_file_destination "$bin_dir/kanagawa-cat"
reject_file_destination "$user_unit_dir/kanagawa-cat.service"
reject_file_destination "$user_unit_dir/kanagawa-cat.timer"
reject_file_destination "$config_file"

# Copy validated wallpapers onto the destination filesystem for an atomic swap.
wallpaper_stage=$(mktemp -d "$wallpaper_parent/.install.XXXXXX")
cp -R -- "$staged_wallpapers/." "$wallpaper_stage/"

install_atomic "$staged_zipapp" "$bin_dir/kanagawa-cat" 755

if [ -e "$wallpaper_dir" ] || [ -L "$wallpaper_dir" ]; then
    wallpaper_backup_root=$(mktemp -d "$wallpaper_parent/.backup.XXXXXX")
    wallpaper_backup=$wallpaper_backup_root/wallpapers
    mv -T -- "$wallpaper_dir" "$wallpaper_backup"
fi
[ ! -e "$wallpaper_dir" ] && [ ! -L "$wallpaper_dir" ] ||
    fail "wallpaper destination was not cleared: $wallpaper_dir"
mv -T -- "$wallpaper_stage" "$wallpaper_dir"
wallpaper_stage=
if [ -n "$wallpaper_backup_root" ]; then
    rm -rf -- "$wallpaper_backup_root"
fi
wallpaper_backup=
wallpaper_backup_root=

install_atomic "$staged_service" "$user_unit_dir/kanagawa-cat.service" 644
install_atomic "$staged_timer" "$user_unit_dir/kanagawa-cat.timer" 644

if [ ! -e "$config_file" ]; then
    install_atomic "$staged_config" "$config_file" 644
    config_status=created
else
    config_status=preserved
fi

if command -v systemctl >/dev/null 2>&1 &&
    systemctl --user show-environment >/dev/null 2>&1; then
    if systemctl --user daemon-reload; then
        reload_status='systemd user manager reloaded'
    else
        reload_status='systemd user manager is available, but daemon-reload failed'
    fi
else
    reload_status='systemd user manager unavailable; daemon-reload skipped'
fi

printf '\nKanagawa Cat installed. Configuration %s: %s\n' \
    "$config_status" "$config_file"
if [ "$config_status" = created ]; then
    printf 'Wallpaper backend: %s (%s)\n' "$new_config_backend" "$backend_source"
fi
printf '%s\n' "$reload_status"
printf '\nNext steps:\n'
printf '  Configure: %s %s\n' "${EDITOR:-editor}" "$config_file"
printf '  Test:      %s --dry-run\n' "$bin_dir/kanagawa-cat"
printf '  Enable:    systemctl --user enable --now kanagawa-cat.timer\n'
