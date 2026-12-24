"""Turns, walks and looks for the target's marker in the game window."""
from __future__ import annotations

from math import atan

import numpy as np

from .input_control import FocusLost, game_has_focus, hold_game_key

VERTICAL_VIEW = .466  # tangent of half WoW's vertical field of view


def find_marker(rgb: np.ndarray) -> float | None:
    """Horizontal centre (0 to 1) of the teal, pink and amber squares PriestBridge
    puts on the target's nameplate. None if they are not there exactly once."""
    height, width = rgb.shape[:2]
    r, g, b = (rgb[:, :, i] for i in range(3))
    ys, xs = np.nonzero((r > 195) & (g > 25) & (g < 110) & (b > 160))
    if not 4 <= len(xs) <= 20000:
        return None
    best = np.zeros(len(xs), dtype=int)
    for step in range(5, 48):
        inside = (xs >= step) & (xs + step < width)
        y, left, right = ys[inside], xs[inside] - step, xs[inside] + step
        teal, amber = rgb[y, left], rgb[y, right]
        hit = ((teal[:, 0] < 55) & (teal[:, 1] > 190) & (teal[:, 2] > 120) & (teal[:, 2] < 230)
               & (amber[:, 0] > 190) & (amber[:, 1] > 135) & (amber[:, 1] < 240) & (amber[:, 2] < 105))
        best[np.flatnonzero(inside)[hit]] += 1
    found = best > 0
    if found.sum() < 6:
        return None
    xs, ys = xs[found], ys[found]
    if np.ptp(xs) > 48 or np.ptp(ys) > 48:
        return None  # two markers, or something else
    return float((xs.min() + xs.max() + 1) / 2 / width)


def angle_of(x: float, width: int, height: int) -> float:
    """Angle from straight ahead in radians. Positive is left."""
    return -atan((2 * x - 1) * VERTICAL_VIEW * width / height)


def game_area() -> dict | None:
    """The inside of the active window, in screen pixels."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    window, rect, corner = user32.GetForegroundWindow(), wintypes.RECT(), wintypes.POINT()
    if (not window or not user32.GetClientRect(window, ctypes.byref(rect))
            or not user32.ClientToScreen(window, ctypes.byref(corner)) or rect.right < 300):
        return None
    return {"left": corner.x, "top": corner.y, "width": rect.right, "height": rect.bottom}


class Motor:
    def __init__(self, allowed: list[str], cancelled, sct):
        self.allowed, self.cancelled, self.sct = allowed, cancelled, sct

    def look(self) -> float | None:
        if not game_has_focus(self.allowed):
            raise FocusLost
        area = game_area()
        if area is None:
            return None
        x = find_marker(np.asarray(self.sct.grab(area))[:, :, [2, 1, 0]])
        return None if x is None else angle_of(x, area["width"], area["height"])

    def turn(self, key: str, seconds: float) -> None:
        if not self.cancelled():
            hold_game_key(key, self.allowed, seconds=seconds)

    def hold(self, key: str, down: bool) -> None:
        import pydirectinput
        if not down:
            pydirectinput.keyUp(key, _pause=False)  # always, even if WoW is not active any more
        elif game_has_focus(self.allowed):
            pydirectinput.keyDown(key, _pause=False)
        else:
            raise FocusLost
