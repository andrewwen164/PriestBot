"""A small window on top of WoW with the main controls.

It never becomes the active window, so WoW keeps the keyboard when you click it.
It is an ordinary window: screenshots and recordings show it.
"""
from __future__ import annotations

import sys
import tkinter as tk

from . import widgets as ui

WIDTH = 250


def never_activate(window: tk.Toplevel) -> None:
    """Tell Windows that clicks on this window do not take the focus from WoW."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    handle = user32.GetAncestor(window.winfo_id(), 2)  # GA_ROOT
    style = user32.GetWindowLongPtrW(handle, -20)  # GWL_EXSTYLE
    user32.SetWindowLongPtrW(handle, -20, style | 0x08000000 | 0x80)  # NOACTIVATE, TOOLWINDOW


class Overlay:
    def __init__(self, root: tk.Tk, position: list[int], moved, start, mode, record, patrol, hide):
        """`moved(x, y)` is called after the player dragged the overlay somewhere else."""
        self.moved = moved
        self.window = window = tk.Toplevel(root, bg=ui.LINE)
        window.withdraw()
        window.overrideredirect(True)
        window.attributes("-topmost", True)
        page = tk.Frame(window, bg=ui.BG, padx=ui.px(10), pady=ui.px(8))
        page.pack(fill="both", expand=True, padx=1, pady=1)

        top = tk.Frame(page, bg=ui.BG)
        top.pack(fill="x")
        ui.Button(top, "Hide  F7", hide, ui.CARD, 8, 24).pack(side="right")
        name = ui.label(top, "PriestBot", 9, ui.MUTED, True)
        name.pack(side="left", fill="x", expand=True)
        self.start = ui.Button(page, "", start, ui.GREEN, 11, 38)
        self.mode = ui.Button(page, "", mode, ui.CARD, 9, 28)
        self.record = ui.Button(page, "", record, ui.PURPLE, 9, 30)
        self.patrol = ui.Button(page, "", patrol, ui.CARD, 9, 30)
        for button in (self.start, self.mode, self.record, self.patrol):
            button.pack(fill="x", pady=(ui.px(3), 0))
        # Below the buttons, so that longer text never moves them under the mouse.
        self.status = ui.label(page, "", 10, bold=True, wrap=WIDTH - 24)
        self.status.pack(fill="x", pady=(ui.px(6), 0))
        self.hint = ui.label(page, "", 9, ui.MUTED, wrap=WIDTH - 24)
        self.hint.pack(fill="x")
        tk.Frame(page, bg=ui.BG, width=ui.px(WIDTH - 20)).pack()  # keeps the width the same
        for widget in (page, top, name, self.status, self.hint):
            widget.configure(cursor="fleur")
            widget.bind("<Button-1>", self._grab)
            widget.bind("<B1-Motion>", self._drag)
            widget.bind("<ButtonRelease-1>", self._drop)
        self.grabbed: tuple[int, int] | None = None
        window.update_idletasks()
        if sys.platform == "win32":
            never_activate(window)
        self.place(*(position or (root.winfo_screenwidth() // 2 - ui.px(WIDTH) // 2, ui.px(12))))

    @property
    def visible(self) -> bool:
        return self.window.state() != "withdrawn"

    def show(self, on: bool) -> None:
        if on and not self.visible:
            self.window.deiconify()
            self.window.attributes("-topmost", True)
        elif not on:
            self.window.withdraw()

    def place(self, x: int, y: int) -> None:
        """Move there, but never completely off the screen."""
        w = self.window
        left, top = w.winfo_vrootx(), w.winfo_vrooty()
        x = min(max(x, left), left + w.winfo_vrootwidth() - ui.px(WIDTH))
        y = min(max(y, top), top + w.winfo_vrootheight() - ui.px(60))
        self.at = (x, y)
        w.geometry(f"+{x}+{y}")

    def update(self, title: str, hint: str, color: str, start: tuple[str, str], mode: str, running: bool,
               recording: bool, patrolling: bool) -> None:
        self.status.configure(text=title, fg=color)
        self.hint.configure(text=hint)
        self.start.set(f"{start[0]}   F8", start[1])
        self.mode.set("Pressing your keys" if running and mode == "live" else "Practice, no keys pressed" if running
                      else "Mode: Play for me" if mode == "live" else "Mode: Practice")
        self.record.set(f"{'Finish route' if recording else 'Record a route'}   F6",
                        ui.RED if recording else ui.LINE if running else ui.PURPLE)
        self.patrol.set(f"Patrol: {'on' if patrolling else 'off'}   Shift+F6", ui.GREEN if patrolling else ui.LINE)

    # ---------------------------------------------------------------- dragging
    def _grab(self, event) -> None:
        self.grabbed = (event.x_root - self.at[0], event.y_root - self.at[1])

    def _drag(self, event) -> None:
        if self.grabbed:
            self.place(event.x_root - self.grabbed[0], event.y_root - self.grabbed[1])

    def _drop(self, _event) -> None:
        if self.grabbed:
            self.grabbed = None
            self.moved(*self.at)


class HotkeyFilter:
    """Turns raw key events into one signal per press, although Windows repeats held keys."""

    REPEAT_S = .6

    def __init__(self, clock):
        self.clock, self.last, self.shift = clock, {}, False

    def pressed(self, name: str) -> str | None:
        """The hotkey that was pressed, for example "f8" or "shift+f6"."""
        if name.startswith("shift"):
            self.shift = True
            return None
        now, before = self.clock(), self.last.get(name, float("-inf"))
        self.last[name] = now
        if now - before < self.REPEAT_S:
            return None
        return f"shift+{name}" if self.shift else name

    def released(self, name: str) -> None:
        if name.startswith("shift"):
            self.shift = False
