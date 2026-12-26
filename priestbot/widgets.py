"""The few custom controls the window uses, drawn on tk canvases."""
from __future__ import annotations

import tkinter as tk

BG, CARD, LINE = "#16141d", "#221f2d", "#3a3549"
TEXT, MUTED = "#f4f1fb", "#b3abc4"
PURPLE, GREEN, RED, AMBER = "#7c4ddb", "#1f9d55", "#cf3a3a", "#f0a92e"
BRIGHT_GREEN = "#4ade80"
FONT = "Segoe UI"

_scale = 1.0


def set_scale(root: tk.Misc) -> None:
    """Match the Windows display scaling, so sizes in pixels grow with the text."""
    global _scale
    _scale = max(1.0, root.winfo_fpixels("1i") / 96)


def px(value: float) -> int:
    return round(value * _scale)


def lighter(color: str, amount: float = .14) -> str:
    parts = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(p + (255 - p) * amount):02x}" for p in parts)


def rounded(canvas: tk.Canvas, x0, y0, x1, y1, r, **options) -> int:
    points = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
              x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return canvas.create_polygon(points, smooth=True, **options)


class Clickable(tk.Canvas):
    """Shared mouse, keyboard and focus behaviour."""

    def __init__(self, parent, width, height, command):
        super().__init__(parent, width=width, height=height, bg=parent["bg"], bd=0,
                         highlightthickness=px(2), highlightbackground=parent["bg"],
                         highlightcolor=TEXT, cursor="hand2", takefocus=True)
        self.command, self.hover = command, False
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Enter>", lambda _: self._hover(True))
        self.bind("<Leave>", lambda _: self._hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Return>", lambda _: self.press())
        self.bind("<space>", lambda _: self.press())

    def _hover(self, on: bool) -> None:
        self.hover = on
        self.draw()

    def _click(self, event) -> None:
        if 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.press()

    def press(self) -> None:
        if self.command:
            self.command()

    def draw(self) -> None:
        raise NotImplementedError


class Button(Clickable):
    def __init__(self, parent, text, command, color=LINE, size=10, height=34, width=None):
        self.text, self.color = text, color
        self.font = (FONT, size, "bold")
        if width is None:
            from tkinter.font import Font
            width = Font(font=self.font).measure(text) + px(30)
        else:
            width = px(width)
        super().__init__(parent, width, px(height), command)

    def set(self, text: str, color: str | None = None) -> None:
        if (text, color or self.color) != (self.text, self.color):
            self.text, self.color = text, color or self.color
            self.draw()

    def draw(self) -> None:
        self.delete("all")
        w, h, m = self.winfo_width(), self.winfo_height(), px(2)
        fill = lighter(self.color) if self.hover else self.color
        rounded(self, m, m, w - m, h - m, px(9), fill=fill)
        self.create_text(w / 2, h / 2, text=self.text, fill=TEXT, font=self.font)


class Choice(Clickable):
    """A large option with a title and a sentence. One of a group is selected."""

    def __init__(self, parent, title, detail, value, variable, color):
        self.title, self.detail, self.value, self.variable, self.color = title, detail, value, variable, color
        super().__init__(parent, px(100), px(74), lambda: variable.set(value))
        variable.trace_add("write", lambda *_: self.draw())

    def draw(self) -> None:
        self.delete("all")
        w, h, m = self.winfo_width(), self.winfo_height(), px(3)
        on = self.variable.get() == self.value
        rounded(self, m, m, w - m, h - m, px(10), width=px(2), outline=self.color if on else LINE,
                fill=lighter(CARD, .06) if on or self.hover else CARD)
        x, y, r = px(22), px(24), px(7)
        self.create_oval(x - r, y - r, x + r, y + r, outline=self.color if on else MUTED, width=px(2))
        if on:
            self.create_oval(x - r / 2, y - r / 2, x + r / 2, y + r / 2, fill=self.color, outline="")
        self.create_text(px(38), y, anchor="w", text=self.title, fill=TEXT, font=(FONT, 11, "bold"))
        self.create_text(px(38), px(38), anchor="nw", text=self.detail, fill=MUTED, font=(FONT, 9),
                         width=w - px(50))


class Switch(Clickable):
    def __init__(self, parent, value: bool, command):
        self.value, self.changed = value, command
        super().__init__(parent, px(40), px(22), self._flip)

    def set(self, value: bool) -> None:
        if value != self.value:
            self.value = value
            self.draw()

    def _flip(self) -> None:
        self.value = not self.value
        self.draw()
        self.changed(self.value)

    def draw(self) -> None:
        self.delete("all")
        w, h, m = self.winfo_width(), self.winfo_height(), px(3)
        rounded(self, m, m, w - m, h - m, (h - 2 * m) / 2, fill=GREEN if self.value else LINE)
        d = h - 2 * m - px(4)
        x = w - m - px(2) - d if self.value else m + px(2)
        self.create_oval(x, m + px(2), x + d, m + px(2) + d, fill=TEXT, outline="")


class Meter(tk.Canvas):
    def __init__(self, parent, label, color):
        super().__init__(parent, width=px(100), height=px(26), bg=parent["bg"], bd=0, highlightthickness=0)
        self.label, self.color, self.value = label, color, None
        self.bind("<Configure>", lambda _: self.draw())

    def set(self, value: float | None) -> None:
        if value != self.value:
            self.value = value
            self.draw()

    def draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        self.create_rectangle(0, 0, w, h, fill=LINE, outline="")
        if self.value:
            self.create_rectangle(0, 0, w * self.value, h, fill=self.color, outline="")
        shown = "--" if self.value is None else f"{self.value:.0%}"
        self.create_text(px(9), h / 2, anchor="w", text=self.label, fill=TEXT, font=(FONT, 9, "bold"))
        self.create_text(w - px(9), h / 2, anchor="e", text=shown, fill=TEXT, font=(FONT, 9, "bold"))


class Scrolling(tk.Frame):
    """A frame that scrolls when its contents (`inside`) are taller than the window."""

    def __init__(self, parent):
        super().__init__(parent, bg=BG)
        self.canvas = tk.Canvas(self, bg=BG, bd=0, highlightthickness=0, height=px(100))
        bar = tk.Scrollbar(self, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inside = tk.Frame(self.canvas, bg=BG)
        window = self.canvas.create_window(0, 0, anchor="nw", window=self.inside)
        self.inside.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(window, width=e.width))

    def wheel(self, event) -> None:
        if self.inside.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")


def label(parent, text="", size=10, color=TEXT, bold=False, wrap=None, **options) -> tk.Label:
    if wrap:
        options["wraplength"] = px(wrap)
    return tk.Label(parent, text=text, bg=parent["bg"], fg=color, justify="left", anchor="w",
                    font=(FONT, size, "bold") if bold else (FONT, size), **options)


def card(parent, **pack) -> tk.Frame:
    frame = tk.Frame(parent, bg=CARD, padx=px(14), pady=px(11))
    frame.pack(fill="x", **({"pady": (0, px(10))} | pack))
    return frame
