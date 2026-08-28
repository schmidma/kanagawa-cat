#!/usr/bin/env fish

set model_dir "/usr/share/waifu2x-ncnn-vulkan/models-cunet"

if test (count $argv) -ne 2
    echo "Usage: "(status filename)" <input-image> <output-path>"
    echo
    echo "Example:"
    echo "  "(status filename)" ~/Downloads/input.png ~/Pictures/wallpaper/kanagawa-cat-rainy-overcast.png"
    exit 1
end

set input $argv[1]
set final $argv[2]

if not test -f "$input"
    echo "Error: input image not found: $input"
    exit 1
end

if not command -q waifu2x-ncnn-vulkan
    echo "Error: waifu2x-ncnn-vulkan not found on PATH"
    exit 1
end

if not command -q magick
    echo "Error: ImageMagick 'magick' not found on PATH"
    exit 1
end

set out_dir (dirname "$final")
mkdir -p "$out_dir"

set base (basename "$final")
set tmp "$out_dir/.$base.upscale.png"

echo
echo "Upscaling:"
echo "  Input:     $input"
echo "  Temporary: $tmp"
echo "  Output:    $final"

waifu2x-ncnn-vulkan \
    -i "$input" \
    -o "$tmp" \
    -m "$model_dir" \
    -n 0 \
    -s 4 \
    -f png

if test $status -ne 0
    echo "Error: waifu2x failed for $input"
    exit 1
end

magick "$tmp" \
    -filter Lanczos \
    -resize 3840x2160^ \
    -gravity center \
    -extent 3840x2160 \
    -strip \
    "$final"

if test $status -ne 0
    echo "Error: magick failed for $tmp"
    exit 1
end

rm -f "$tmp"

echo
echo "Done: $final"
