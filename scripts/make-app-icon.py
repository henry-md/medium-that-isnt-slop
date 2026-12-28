"""Run with uv run --no-project --with pillow==11.1.0 scripts/make-app-icon.py [preview-dir]."""

import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "ios/App/App/Assets.xcassets/AppIcon.appiconset"
PAPER, CREAM, ACCENT = "#fffefb", "#f7f1e5", "#12604c"
LANCZOS = Image.Resampling.LANCZOS


def icon():
    # Coordinates from .brand i and i:after. Skew both leaves about the parent's center.
    size = 4096
    ramp = Image.linear_gradient("L").resize((size, size))
    image = ImageOps.colorize(ramp, black=PAPER, white=CREAM)
    draw = ImageDraw.Draw(image)
    # Shrink the original mark by 5% around its optical center, including the skew.
    scale = size * 0.63 * 0.95 / 19
    skew = math.tan(math.radians(-17))

    def project(x, y):
        # Raise the baseline slightly to compensate for the shorter right leaf.
        return (size / 2 + scale * (x - 7.9 + skew * (y - 9.5)), size / 2 + scale * (y - 9))

    for x, top in [(0, 0), (10, 4)]:
        points = [(x, top)]
        for i in range(257):
            a = math.pi / 2 * i / 256
            points.append((x + 2 + 6 * math.sin(a), top + 6 - 6 * math.cos(a)))
        points.extend([(x + 8, 19), (x, 19)])
        draw.polygon([project(*pt) for pt in points], ACCENT)
    return image.resize((1024, 1024), LANCZOS)


def mask(size):
    # Continuous corners with straight sides. The tangent extends past the nominal radius.
    n = size * 4
    r = n * 0.2237
    points = []
    for corner in range(4):
        for i in reversed(range(257)):
            angle = math.pi * i / 512
            x = 1.53 * r * (1 - math.sin(angle) ** 0.72)
            y = 1.53 * r * (1 - math.cos(angle) ** 0.72)
            for _ in range(corner):
                x, y = n - y, x
            points.append((x, y))
    alpha = Image.new("L", (n, n))
    ImageDraw.Draw(alpha).polygon(points, 255)
    return alpha.resize((size, size), LANCZOS)


def preview(image, folder):
    folder.mkdir(parents=True, exist_ok=True)
    image.save(folder / "05-app-icon-1024.png")
    sheet = Image.new("RGB", (1360, 1000))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=26)
    for y, bg, fg in [(0, "#eeeee9", "#515957"), (500, "#161918", "#c0c8c5")]:
        draw.rectangle((0, y, sheet.width, y + 499), fill=bg)
        for x, width in [(250, 180), (664, 120), (960, 60), (1190, 40)]:
            size = width * 2
            small = image.resize((size, size), LANCZOS)
            sheet.paste(small, (x - width, y + 220 - width), mask(size))
            draw.text((x, y + 448), f"{width} px", fill=fg, font=font, anchor="mm")
    sheet.save(folder / "06-app-icon-preview.png")


if __name__ == "__main__":
    entry, = json.loads((CATALOG / "Contents.json").read_text())["images"]
    image = icon()
    image.save(CATALOG / entry["filename"])
    if len(sys.argv) == 2:
        preview(image, Path(sys.argv[1]).expanduser())
