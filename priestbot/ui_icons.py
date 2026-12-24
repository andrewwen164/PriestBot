"""Original, resolution-independent icons for the PriestBot desktop UI.

The symbols are hand-drawn with Pillow rather than copied from any game.
They are visual-only assets: they never interpret telemetry or invoke input.
"""
from __future__ import annotations

from math import cos, pi, sin

from PIL import Image, ImageDraw, ImageFilter


def icon_image(kind: str, size: int = 28, color: str = "#E2BA6A") -> Image.Image:
    """Render a transparent, antialiased icon at the requested logical size."""
    if not 12 <= size <= 256:
        raise ValueError("Icon size must be between 12 and 256 pixels")
    scale = 4
    full = size * scale
    image = Image.new("RGBA", (full, full), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def point(x, y):
        return round(x * full / 100), round(y * full / 100)

    def bounds(x0, y0, x1, y1):
        return (*point(x0, y0), *point(x1, y1))

    def line(coords, width=6, fill=None):
        draw.line([point(x, y) for x, y in coords], fill=fill or color,
                  width=max(1, round(full * width / 100)), joint="curve")

    def poly(coords, fill=None):
        draw.polygon([point(x, y) for x, y in coords], fill=fill or color)

    def ellipse(b, *, fill=None, outline=None, width=5):
        draw.ellipse(bounds(*b), fill=fill, outline=outline,
                     width=max(1, round(full * width / 100)))

    if kind == "halo":
        # Soft golden aura behind the priest's floating halo.
        glow = Image.new("RGBA", (full, full), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.ellipse(bounds(13, 46, 87, 66), outline=(244, 194, 91, 210),
                   width=max(2, full // 18))
        image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(full / 30)))
        draw = ImageDraw.Draw(image)
        line([(50, 12), (50, 29)], width=5)
        line([(21, 24), (32, 37)], width=5)
        line([(79, 24), (68, 37)], width=5)
        line([(7, 44), (23, 49)], width=4)
        line([(93, 44), (77, 49)], width=4)
        ellipse((13, 48, 87, 70), outline=color, width=8)
        ellipse((17, 50, 83, 66), outline="#FFF0B0", width=2)
    elif kind == "health":
        poly([(41, 16), (59, 16), (59, 40), (84, 40), (84, 59),
              (59, 59), (59, 84), (41, 84), (41, 59), (16, 59),
              (16, 40), (41, 40)])
        line([(45, 26), (45, 45), (27, 45)], width=4, fill="#DCFFE2")
    elif kind == "mana":
        poly([(50, 8), (75, 44), (84, 59), (82, 73), (73, 86),
              (62, 91), (44, 90), (31, 84), (20, 70), (19, 57),
              (27, 42)])
        line([(39, 59), (35, 72), (47, 82)], width=6, fill="#BEE4FF")
    elif kind == "target":
        ellipse((22, 22, 78, 78), outline=color, width=8)
        ellipse((43, 43, 57, 57), fill=color, width=1)
        line([(50, 6), (50, 33)], width=7)
        line([(50, 67), (50, 94)], width=7)
        line([(6, 50), (33, 50)], width=7)
        line([(67, 50), (94, 50)], width=7)
    elif kind == "play":
        poly([(30, 17), (77, 50), (30, 83)])
    elif kind == "stop":
        draw.rounded_rectangle(bounds(24, 24, 76, 76), radius=full // 14, fill=color)
    elif kind == "verify":
        ellipse((15, 15, 85, 85), outline=color, width=7)
        line([(31, 50), (45, 64), (70, 36)], width=8)
    elif kind == "download":
        line([(50, 14), (50, 65)], width=8)
        poly([(27, 52), (50, 77), (73, 52), (63, 52), (50, 65), (37, 52)])
        line([(19, 78), (19, 86), (81, 86), (81, 78)], width=8)
    elif kind == "keyboard":
        draw.rounded_rectangle(bounds(10, 22, 90, 79), radius=full // 15,
                               outline=color, width=max(2, full // 17))
        for x in (27, 43, 59, 75):
            for y in (39, 54):
                ellipse((x - 4, y - 4, x + 4, y + 4), fill=color, width=1)
        line([(32, 68), (69, 68)], width=5)
    elif kind == "gear":
        for index in range(8):
            angle = 2 * pi * index / 8
            inner = (50 + 31 * cos(angle), 50 + 31 * sin(angle))
            outer = (50 + 44 * cos(angle), 50 + 44 * sin(angle))
            line([inner, outer], width=12)
        ellipse((21, 21, 79, 79), fill=color, width=1)
        ellipse((39, 39, 61, 61), fill="#1B2736", width=1)
    elif kind == "sun":
        line([(17, 78), (83, 78)], width=6)
        ellipse((32, 54, 68, 90), outline=color, width=7)
        for angle in (pi, 5*pi/4, 3*pi/2, 7*pi/4, 2*pi):
            line([(50 + 36*cos(angle), 78 + 36*sin(angle)),
                  (50 + 46*cos(angle), 78 + 46*sin(angle))], width=6)
    elif kind == "session":
        line([(14, 84), (87, 84)], width=6)
        for left, top, right in ((20, 62, 35), (43, 45, 58), (66, 25, 81)):
            draw.rounded_rectangle(bounds(left, top, right, 80),
                                   radius=full // 60, fill=color)
    elif kind == "document":
        poly([(22, 9), (62, 9), (82, 29), (82, 91), (22, 91)])
        poly([(30, 17), (57, 17), (74, 34), (74, 83), (30, 83)], fill="#1B2736")
        poly([(62, 9), (62, 29), (82, 29)], fill="#FFF0C4")
        for y in (47, 60, 73):
            line([(39, y), (64, y)], width=5)
    elif kind == "check":
        line([(24, 51), (43, 70), (77, 31)], width=10)
    else:
        raise ValueError(f"Unknown UI icon: {kind}")
    return image.resize((size, size), Image.Resampling.LANCZOS)
