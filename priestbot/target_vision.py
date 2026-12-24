"""Read the *selected* nameplate marker that PriestBridge paints in the game.

Only screenshot pixels from the verified WoW client area are accepted by callers.
This is a visual bearing, NOT a distance estimate or an identity detector.
There is no movement if the marker is missing, duplicated, or clipped.
"""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class TargetBearing:
    x: float  # normalized horizontal position of the selected nameplate [0, 1]
    y: float
    confidence: float
    candidates: int = 1


def find_selected_nameplate(image: Image.Image) -> TargetBearing | None:
    """Detect a unique teal-pink-amber three-tile marker (12 UI-unit spacing).

    Uses color + geometry rather than red-nameplate guessing. Tolerates UI
    scales and fractional resizing; a duplicate match fails closed.
    """
    if image is None or image.width < 320 or image.height < 240:
        return None
    factor = min(1.0, 1600.0 / image.width)
    w, h = max(1, round(image.width * factor)), max(1, round(image.height * factor))
    rgb = np.asarray(image.convert('RGB').resize((w, h), Image.Resampling.NEAREST), dtype=np.uint8)
    # int16 avoids uint8 wrap in image handling; thresholds are generously away
    # from normal UI colors but require the three-tile spatial signature.
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    teal = (r < 55) & (g > 190) & (120 < b) & (b < 230)
    pink = (r > 195) & (25 < g) & (g < 110) & (b > 160)
    amber = (r > 190) & (135 < g) & (g < 240) & (b < 105)
    # Nameplate marker only in gameplay area (exclude HUD/bottom bars).
    for a in (teal, pink, amber):
        a[:max(2, round(h * .04)), :] = False
        a[round(h * .82):, :] = False
    matches = []
    # Distances between tile centers at typical WoW UI scale after downsampling.
    for step in range(4, 32):
        hit = teal[:, :-2*step] & pink[:, step:-step] & amber[:, 2*step:]
        ys, xs = np.nonzero(hit)
        if len(xs) < 4:
            continue
        # More than 300 matched pixels for this combination probably means an
        # obstructing visual effect or an unexpected UI layout: no motor action.
        if len(xs) > 300:
            return None
        # Every true pixel is inside the same short marker at one of the steps.
        matches.extend((int(x) + step, int(y)) for x, y in zip(xs[::2], ys[::2]))
    if not matches:
        return None
    # Merge detections of the same 8-unit marker across scale hypotheses.
    groups = []
    for x, y in sorted(matches, key=lambda p: (p[0], p[1])):
        found = None
        for group in groups:
            if abs(x - group[0][0]) <= 15 and abs(y - group[0][1]) <= 12:
                found = group
                break
        if found is None:
            groups.append([(x, y)])
        else:
            found.append((x, y))
    strong = [group for group in groups if len(group) >= 3]
    if len(strong) != 1:
        return None
    group = strong[0]
    # Avoid treating a wide particle streak as a tiny marker.
    xs, ys = zip(*group)
    if max(xs)-min(xs) > 26 or max(ys)-min(ys) > 22:
        return None
    return TargetBearing(float(np.median(xs))/w, float(np.median(ys))/h,
                         confidence=.96 if len(group) >= 9 else .88)
