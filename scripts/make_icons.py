"""Generate the dashboard favicon set into static/ from one shape list.

    uv run --with pillow python scripts/make_icons.py

Writes favicon.svg (the tab icon), apple-touch-icon.png (180x180) and
favicon.ico (16/32/48). The motif is three dashboard tiles on a Gruvbox
dark card, sized on a 32-unit grid so it stays crisp at 16px.
"""

from pathlib import Path

from PIL import Image, ImageDraw

STATIC = Path(__file__).resolve().parents[1] / "static"

BG = "#282828"  # --bg
# (x, y, w, h, rx, colour) on a 32x32 grid; every edge is even so the
# tiles land on whole pixels at 16px too.
SHAPES = [
    (0, 0, 32, 32, 6, BG),
    (4, 4, 10, 10, 2, "#fabd2f"),   # --yellow
    (18, 4, 10, 10, 2, "#8ec07c"),  # --aqua
    (4, 18, 24, 10, 2, "#fe8019"),  # --orange
]


def svg():
    rects = "".join(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{c}"/>'
        for x, y, w, h, rx, c in SHAPES
    )
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">{rects}</svg>\n'


def raster(size, full_bleed=False):
    """Draw at 8x then downsample for smooth edges. full_bleed squares the
    card's corners (iOS rounds apple-touch-icons itself)."""
    k = size * 8 / 32
    img = Image.new("RGBA", (size * 8, size * 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, (x, y, w, h, rx, c) in enumerate(SHAPES):
        r = 0 if (i == 0 and full_bleed) else rx * k
        d.rounded_rectangle((x * k, y * k, (x + w) * k - 1, (y + h) * k - 1), radius=r, fill=c)
    return img.resize((size, size), Image.LANCZOS)


def main():
    STATIC.mkdir(exist_ok=True)
    (STATIC / "favicon.svg").write_text(svg())
    raster(180, full_bleed=True).convert("RGB").save(
        STATIC / "apple-touch-icon.png", optimize=True)
    # Draw each ICO size natively rather than shrinking the 48px one.
    raster(48).save(STATIC / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)],
                    append_images=[raster(16), raster(32)])


if __name__ == "__main__":
    main()
