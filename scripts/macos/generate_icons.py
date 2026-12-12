#!/usr/bin/env python3
"""Generate the TradeCraft start/stop .icns files."""
from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SIZE = 1024


def rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size - 1, size - 1), radius=radius, fill=255
    )
    return mask


def gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    image = Image.new("RGBA", (size, size))
    pixels = image.load()
    for y in range(size):
        t = y / max(1, size - 1)
        color = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        for x in range(size):
            pixels[x, y] = (*color, 255)
    return image


def base_icon(stop: bool) -> Image.Image:
    if stop:
        image = gradient(SIZE, (30, 10, 16), (7, 4, 8))
    else:
        image = gradient(SIZE, (7, 24, 38), (2, 7, 13))

    overlay = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Subtle grid.
    grid = (255, 255, 255, 18)
    for y in (280, 430, 580, 730):
        draw.line((140, y, 884, y), fill=grid, width=2)
    for x in (270, 430, 590, 750):
        draw.line((x, 180, x, 840), fill=(255, 255, 255, 10), width=2)

    # Candlesticks.
    bars = [
        (250, 650, 705, (16, 185, 129, 90)),
        (350, 575, 700, (16, 185, 129, 110)),
        (450, 610, 690, (244, 63, 94, 90)),
        (550, 470, 680, (16, 185, 129, 140)),
        (650, 390, 670, (16, 185, 129, 165)),
        (750, 300, 660, (16, 185, 129, 195)),
    ]
    for x, top, bottom, color in bars:
        draw.rounded_rectangle((x, top, x + 58, bottom), radius=14, fill=color)
        draw.line((x + 29, top - 34, x + 29, bottom + 28), fill=color, width=8)

    # Trend line with a soft glow.
    points = [(190, 735), (320, 650), (450, 675), (585, 505), (715, 430), (845, 300)]
    line_color = (16, 185, 129, 255) if not stop else (120, 120, 130, 170)
    glow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(glow).line(points, fill=(16, 185, 129, 90), width=52, joint="curve")
    glow = glow.filter(ImageFilter.GaussianBlur(22))
    overlay.alpha_composite(glow)
    draw.line(points, fill=line_color, width=28, joint="curve")
    for x, y in points:
        draw.ellipse((x - 12, y - 12, x + 12, y + 12), fill=(245, 250, 255, 245))

    if stop:
        # Red stop badge.
        badge = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(badge)
        bdraw.ellipse((560, 560, 920, 920), fill=(220, 38, 38, 245), outline=(255, 255, 255, 235), width=14)
        bdraw.rounded_rectangle((668, 668, 812, 812), radius=22, fill=(255, 255, 255, 245))
        overlay.alpha_composite(badge)
    else:
        # Small gold accent.
        draw.ellipse((790, 240, 858, 308), fill=(245, 190, 80, 245))
        draw.ellipse((806, 256, 842, 292), fill=(255, 245, 215, 255))

    image.alpha_composite(overlay)
    image.putalpha(rounded_mask(SIZE, 218))

    border = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle(
        (4, 4, SIZE - 5, SIZE - 5), radius=214, outline=(255, 255, 255, 35), width=4
    )
    image.alpha_composite(border)
    return image


def write_icns(image: Image.Image, output: Path) -> None:
    entries = {
        "icon_16x16.png": 16,
        "icon_16x16@2x.png": 32,
        "icon_32x32.png": 32,
        "icon_32x32@2x.png": 64,
        "icon_128x128.png": 128,
        "icon_128x128@2x.png": 256,
        "icon_256x256.png": 256,
        "icon_256x256@2x.png": 512,
        "icon_512x512.png": 512,
        "icon_512x512@2x.png": 1024,
    }
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / f"{output.stem}.iconset"
        iconset.mkdir()
        for name, size in entries.items():
            image.resize((size, size), Image.Resampling.LANCZOS).save(iconset / name)
        subprocess.run(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(output)],
            check=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    write_icns(base_icon(stop=False), args.out_dir / "TradeCraft.icns")
    write_icns(base_icon(stop=True), args.out_dir / "TradeCraftStop.icns")


if __name__ == "__main__":
    main()
