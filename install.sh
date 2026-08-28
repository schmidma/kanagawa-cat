#!/bin/sh
set -eu

fail() {
    printf 'kanagawa-cat installer: %s\n' "$*" >&2
    exit 1
}

[ -n "${HOME:-}" ] || fail 'HOME is not set'
command -v python3 >/dev/null 2>&1 || fail 'python3 is required'
command -v sha256sum >/dev/null 2>&1 || fail 'sha256sum is required'
python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 12))' ||
    fail 'Python 3.12 or newer is required'
python_path=$(python3 -c '
import os, sys
path = sys.executable
if not os.path.isabs(path) or any(c.isspace() for c in path):
    raise SystemExit(1)
print(path)
') || fail 'Python sys.executable must be an absolute path without whitespace or newlines for the zipapp shebang'

case $0 in
    */*) installer=$0 ;;
    *)
        installer=
        old_ifs=$IFS
        IFS=:
        for directory in $PATH; do
            [ -n "$directory" ] || directory=.
            if [ -f "$directory/$0" ]; then
                installer=$directory/$0
                break
            fi
        done
        IFS=$old_ifs
        [ -n "$installer" ] || fail 'could not locate install.sh'
        ;;
esac
root_dir=$("$python_path" -c \
    'import os, sys; print(os.path.dirname(os.path.realpath(sys.argv[1])))' \
    "$installer") || fail 'could not locate the source root'

[ -d "$root_dir/src/kanagawa_cat" ] || fail 'src/kanagawa_cat is missing'
[ -f "$root_dir/wallpapers/SHA256SUMS" ] || fail 'wallpaper checksums are missing'
[ -f "$root_dir/config.example.toml" ] || fail 'config.example.toml is missing'
[ -f "$root_dir/systemd/kanagawa-cat.service" ] || fail 'service unit is missing'
[ -f "$root_dir/systemd/kanagawa-cat.timer" ] || fail 'timer unit is missing'

bin_dir=$HOME/.local/bin
wallpaper_parent=$HOME/.local/share/kanagawa-cat
wallpaper_dir=$wallpaper_parent/wallpapers
app_config_dir=$HOME/.config/kanagawa-cat
config_file=$app_config_dir/config.toml
state_dir=$HOME/.local/state/kanagawa-cat
user_unit_dir=$HOME/.config/systemd/user

active_temp=
stage_dir=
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
    [ -z "$stage_dir" ] || rm -rf -- "$stage_dir"
}
trap cleanup 0
trap 'exit 1' HUP INT TERM

reject_file_destination() {
    [ ! -d "$1" ] && [ ! -L "$1" ] ||
        fail "refusing file replacement at directory or symlink: $1"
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

# Stage every input before changing any installed file or asset.
mkdir -p "$wallpaper_parent" || fail "could not create $wallpaper_parent"
stage_dir=$(mktemp -d "$wallpaper_parent/.install.XXXXXX")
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
[ -f "$staged_sources/kanagawa_cat/cli.py" ] || fail 'application Python sources are incomplete'
"$python_path" -m zipapp "$staged_sources" \
    --compress \
    --main 'kanagawa_cat.cli:main' \
    --python "$python_path" \
    --output "$staged_zipapp"
chmod 755 "$staged_zipapp"
"$staged_zipapp" --help >/dev/null || fail 'staged application validation failed'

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
) || fail 'copied wallpaper checksum verification failed'

cp -- "$root_dir/systemd/kanagawa-cat.service" "$staged_service"
cp -- "$root_dir/systemd/kanagawa-cat.timer" "$staged_timer"
cp -- "$root_dir/config.example.toml" "$staged_config"
[ -s "$staged_service" ] && [ -s "$staged_timer" ] || fail 'staged systemd unit is empty'
"$python_path" -c 'import sys, tomllib; tomllib.load(open(sys.argv[1], "rb"))' \
    "$staged_config" || fail 'example configuration is invalid TOML'

# Create fixed conventional user locations only after all inputs validate.
mkdir -p "$bin_dir" "$app_config_dir" "$state_dir" "$user_unit_dir"
reject_file_destination "$bin_dir/kanagawa-cat"
reject_file_destination "$user_unit_dir/kanagawa-cat.service"
reject_file_destination "$user_unit_dir/kanagawa-cat.timer"
reject_file_destination "$config_file"

install_atomic "$staged_zipapp" "$bin_dir/kanagawa-cat" 755

wallpaper_backup=$stage_dir/wallpapers.previous
if [ -e "$wallpaper_dir" ] || [ -L "$wallpaper_dir" ]; then
    mv -T -- "$wallpaper_dir" "$wallpaper_backup"
fi
[ ! -e "$wallpaper_dir" ] && [ ! -L "$wallpaper_dir" ] ||
    fail "wallpaper destination was not cleared: $wallpaper_dir"
mv -T -- "$staged_wallpapers" "$wallpaper_dir"
if [ -e "$wallpaper_backup" ] || [ -L "$wallpaper_backup" ]; then
    rm -rf -- "$wallpaper_backup"
fi
wallpaper_backup=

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
printf '%s\n' "$reload_status"
printf '\nNext steps:\n'
printf '  Configure: %s %s\n' "${EDITOR:-editor}" "$config_file"
printf '  Test:      %s --dry-run\n' "$bin_dir/kanagawa-cat"
printf '  Enable:    systemctl --user enable --now kanagawa-cat.timer\n'
