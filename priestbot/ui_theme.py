"""Visual-only Tk/ttk components for the PriestBot desktop console.

No game input, configuration, or engine behavior belongs in this module.
Pillow is already a dependency for the original program; custom-drawn Tk
controls require no additional packages on installed Windows clients.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageTk
from .ui_icons import icon_image


COLORS = {
    "background": "#101823",
    "panel": "#1B2736",
    "inset": "#141F2E",
    "raised": "#263549",
    "border": "#35475C",
    "text": "#F5F0E6",
    "muted": "#ABBACB",
    "gold": "#E2BA6A",
    "gold_hover": "#F0CA84",
    "red": "#BB4A52",
    "red_hover": "#D45C64",
    "green": "#80D49A",
    "blue": "#73B4F4",
}


def install_theme(root: tk.Tk) -> None:
    """Apply an accessible dark theme using only standard Tk controls."""
    c = COLORS
    root.configure(background=c["background"])
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Segoe UI", 10), background=c["background"], foreground=c["text"])
    style.configure("TFrame", background=c["background"])
    style.configure("Panel.TFrame", background=c["panel"], relief="solid", borderwidth=1,
                    bordercolor=c["border"])
    style.configure("Surface.TFrame", background=c["panel"])
    style.configure("Surface.TSeparator", background=c["border"])
    style.configure("Inset.TFrame", background=c["inset"])
    style.configure("Panel.TLabel", background=c["panel"], foreground=c["text"])
    style.configure("PanelMuted.TLabel", background=c["panel"], foreground=c["muted"])
    style.configure("Header.TLabel", font=("Georgia", 24, "bold"),
                    background=c["background"], foreground=c["gold"])
    style.configure("Subtitle.TLabel", font=("Segoe UI", 11),
                    background=c["background"], foreground=c["muted"])
    style.configure("Tagline.TLabel", font=("Georgia", 12, "italic"),
                    background=c["background"], foreground=c["text"])
    style.configure("Footer.TLabel", font=("Segoe UI", 10),
                    background=c["background"], foreground=c["gold"])
    style.configure("Title.TLabel", font=("Segoe UI Semibold", 12),
                    background=c["panel"], foreground=c["text"])
    style.configure("Decision.TLabel", font=("Segoe UI Semibold", 11),
                    background=c["panel"], foreground=c["gold"])
    style.configure("Section.TLabel", font=("Segoe UI Semibold", 13),
                    background=c["panel"], foreground=c["text"])
    style.configure("MetricName.TLabel", font=("Segoe UI Semibold", 10),
                    background=c["panel"], foreground=c["muted"])
    style.configure("MetricValue.TLabel", font=("Segoe UI Semibold", 17),
                    background=c["panel"], foreground=c["gold"])
    for name, color in (("Health", c["green"]), ("Mana", c["blue"]),
                        ("Target", c["gold"])):
        style.configure(f"{name}Value.TLabel", font=("Segoe UI Semibold", 17),
                        background=c["panel"], foreground=color)
    style.configure("Ready.TLabel", font=("Segoe UI Semibold", 10),
                    background=c["background"], foreground=c["green"])
    style.configure("Warning.TLabel", font=("Segoe UI Semibold", 10),
                    background=c["background"], foreground=c["gold"])
    style.configure("Danger.TLabel", font=("Segoe UI Semibold", 10),
                    background=c["background"], foreground=c["red_hover"])
    style.configure("TLabel", background=c["background"], foreground=c["text"])
    style.configure("TButton", padding=(13, 8), font=("Segoe UI Semibold", 10),
                    foreground=c["text"], background=c["raised"],
                    bordercolor=c["border"], focuscolor=c["gold"])
    style.map("TButton", background=[("active", "#34465D"), ("pressed", c["inset"])],
              foreground=[("disabled", c["muted"])])
    style.configure("Accent.TButton", background=c["gold"], foreground=c["background"],
                    bordercolor=c["gold"], padding=(17, 10))
    style.map("Accent.TButton", background=[("active", c["gold_hover"]),
                                            ("pressed", "#CE9A4E")])
    style.configure("Stop.TButton", background=c["red"], foreground="#FFFFFF",
                    bordercolor=c["red"], padding=(17, 10))
    style.map("Stop.TButton", background=[("active", c["red_hover"]),
                                          ("pressed", "#8E303A")])
    style.configure("TCheckbutton", background=c["panel"], foreground=c["text"], padding=(1, 5))
    style.map("TCheckbutton", background=[("active", c["panel"])],
              foreground=[("disabled", c["muted"])],
              indicatorcolor=[("selected", c["gold"]), ("!selected", c["raised"])])
    style.configure("TLabelFrame", background=c["panel"], bordercolor=c["border"],
                    relief="solid", borderwidth=1, padding=11)
    style.configure("TLabelFrame.Label", background=c["panel"], foreground=c["gold"],
                    font=("Segoe UI Semibold", 11))
    style.configure("TEntry", fieldbackground=c["inset"], foreground=c["text"],
                    bordercolor=c["border"], padding=5)
    style.configure("TCombobox", fieldbackground=c["inset"], foreground=c["text"],
                    background=c["raised"], arrowcolor=c["gold"],
                    selectforeground=c["text"], selectbackground=c["raised"], padding=5)
    style.map("TCombobox", fieldbackground=[("readonly", c["inset"])],
              foreground=[("readonly", c["text"])])
    style.configure("TNotebook", background=c["background"], borderwidth=0, tabmargins=(0, 3, 0, 0))
    style.configure("TNotebook.Tab", background=c["panel"], foreground=c["muted"],
                    font=("Segoe UI Semibold", 10), padding=(17, 10),
                    bordercolor=c["border"])
    style.map("TNotebook.Tab", background=[("selected", c["gold"]),
                                           ("active", c["raised"])],
              foreground=[("selected", c["background"]), ("active", c["text"])])
    style.configure("TScrollbar", background=c["raised"], troughcolor=c["inset"],
                    bordercolor=c["border"], arrowcolor=c["muted"])
    style.configure("TSeparator", background=c["border"])
    for name, color in (("Health", c["green"]), ("Mana", c["blue"]),
                        ("Target", c["gold"])):
        style.configure(f"{name}.Horizontal.TProgressbar", background=color,
                        troughcolor=c["raised"], borderwidth=0, thickness=8)


def rounded_image(width: int, height: int, *, background: str, fill: str,
                  outline: str, radius: int = 12) -> Image.Image:
    """Rasterize a softly rounded surface with antialiased corners."""
    width, height = max(2, int(width)), max(2, int(height))
    scale = 3
    artwork = Image.new("RGB", (width * scale, height * scale), background)
    draw = ImageDraw.Draw(artwork)
    draw.rounded_rectangle((scale, scale, width * scale - scale - 1,
                            height * scale - scale - 1),
                           radius=max(0, radius) * scale,
                           fill=fill, outline=outline, width=scale)
    return artwork.resize((width, height), Image.Resampling.LANCZOS)


class RoundedPanel(tk.Frame):
    """A normal Tk layout container with a rounded, antialiased background."""

    def __init__(self, parent, padding=(11, 9), radius=12):
        super().__init__(parent, background=COLORS["background"],
                         highlightthickness=0, borderwidth=0)
        self.radius = radius
        self._canvas = tk.Canvas(self, background=COLORS["background"],
                                 highlightthickness=0, borderwidth=0)
        self._canvas.place(x=0, y=0, relwidth=1, relheight=1)
        # This inset stays entirely inside the rounded corners, so the
        # rectangular Tk child cannot obscure the visible corner arcs.
        self.content = ttk.Frame(self, style="Surface.TFrame", padding=padding)
        self.content.pack(fill="both", expand=True, padx=7, pady=7)
        self._background_photo = None
        self.bind("<Configure>", self._redraw)

    def _redraw(self, event):
        if event.width < 2 or event.height < 2:
            return
        art = rounded_image(event.width, event.height,
                            background=COLORS["background"], fill=COLORS["panel"],
                            outline=COLORS["border"], radius=self.radius)
        self._background_photo = ImageTk.PhotoImage(art, master=self)
        self._canvas.delete("surface")
        self._canvas.create_image(0, 0, anchor="nw", image=self._background_photo,
                                  tags="surface")


class IconGlyph(tk.Canvas):
    """Native, transparent icon with a reliably retained Tk image reference."""

    def __init__(self, parent, kind: str, *, size=26, color=None, on_panel=False):
        background = COLORS["panel"] if on_panel else COLORS["background"]
        super().__init__(parent, width=size, height=size, background=background,
                         highlightthickness=0, borderwidth=0)
        art = icon_image(kind, size=size, color=color or COLORS["gold"])
        self._photo = ImageTk.PhotoImage(art, master=self)
        self.create_image(0, 0, anchor="nw", image=self._photo)


class RoundedSection(RoundedPanel):
    """Rounded card with a prominent section heading and an ordinary Tk body."""

    def __init__(self, parent, title: str, icon="sun"):
        super().__init__(parent, padding=(12, 9))
        heading = ttk.Frame(self.content, style="Surface.TFrame")
        heading.pack(fill="x", pady=(0, 6))
        IconGlyph(heading, icon, size=26, on_panel=True).pack(side="left", padx=(0, 9))
        ttk.Label(heading, text=title, style="Section.TLabel").pack(side="left")
        ttk.Separator(self.content, style="Surface.TSeparator").pack(
            fill="x", pady=(0, 9))
        self.body = ttk.Frame(self.content, style="Surface.TFrame")
        self.body.pack(fill="both", expand=True)


class RoundedButton(tk.Canvas):
    """Keyboard-operable button with true rounded corners; invokes the old callback."""

    def __init__(self, parent, text: str, command, *, variant="outline",
                 width=168, height=43, background=None, icon=None, selected=False):
        self.surface_background = background or COLORS["background"]
        super().__init__(parent, width=width, height=height,
                         background=self.surface_background, highlightthickness=0,
                         borderwidth=0, cursor="hand2", takefocus=1)
        self.label = text
        self.command = command
        self.variant = variant
        self.icon = icon
        self.selected = selected
        self._hover = False
        self._photo = None
        self._icon_photo = None
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._activate)
        self.bind("<Return>", self._activate)
        self.bind("<space>", self._activate)
        self.bind("<FocusIn>", lambda _: self._draw())
        self.bind("<FocusOut>", lambda _: self._draw())
        self._draw()

    def _draw(self):
        c = COLORS
        if self.variant == "accent":
            fill, border, foreground = (c["gold_hover"] if self._hover else c["gold"]), c["gold"], c["background"]
        elif self.variant == "danger":
            fill, border, foreground = (c["red_hover"] if self._hover else c["red"]), c["red_hover"], "#FFFFFF"
        elif self.variant == "tab":
            fill = c["gold"] if self.selected else (c["raised"] if self._hover else c["panel"])
            border = c["gold"] if self.selected else c["border"]
            foreground = c["background"] if self.selected else c["text"]
        else:
            fill, border, foreground = (c["raised"] if self._hover else c["panel"]), c["muted"], c["text"]
        width, height = int(self["width"]), int(self["height"])
        self._photo = ImageTk.PhotoImage(
            rounded_image(width, height, background=self.surface_background, fill=fill,
                          outline=border, radius=8 if self.variant == "tab" else 9), master=self)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)
        if self.icon:
            self._icon_photo = ImageTk.PhotoImage(
                icon_image(self.icon, size=23, color=foreground), master=self)
            self.create_image(18, height / 2, anchor="w", image=self._icon_photo)
        self.create_text(54 if self.icon else width / 2, height / 2, text=self.label,
                         anchor="w" if self.icon else "center",
                         fill=foreground, font=("Segoe UI", 10, "bold"))

    def set_selected(self, selected: bool):
        self.selected = selected
        self._draw()

    def _enter(self, _event):
        self._hover = True
        self._draw()

    def _leave(self, _event):
        self._hover = False
        self._draw()

    def _activate(self, _event):
        self.focus_set()
        self.command()


class StatusPill(tk.Canvas):
    """Rounded runtime status, with the color chosen by the existing state logic."""

    def __init__(self, parent, variable):
        super().__init__(parent, width=115, height=35,
                         background=COLORS["background"], highlightthickness=0,
                         borderwidth=0)
        self.variable = variable
        self.visual_style = "Ready.TLabel"
        self._photo = None
        self.variable.trace_add("write", self._redraw)
        self._redraw()

    def update_style(self, style):
        self.visual_style = style
        self._redraw()

    def _redraw(self, *_args):
        accent = (COLORS["red_hover"] if self.visual_style == "Danger.TLabel"
                  else COLORS["gold"] if self.visual_style == "Warning.TLabel"
                  else COLORS["green"])
        artwork = rounded_image(115, 35, background=COLORS["background"],
                                fill=COLORS["background"], outline=accent,
                                radius=10)
        self._photo = ImageTk.PhotoImage(artwork, master=self)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)
        self.create_text(57, 17, text=self.variable.get(), fill=accent,
                         font=("Segoe UI", 10, "bold"))


class LiveSwitch(tk.Canvas):
    """Accessible rounded toggle bound to the original live-input BooleanVar."""

    def __init__(self, parent, variable, command):
        super().__init__(parent, width=52, height=28,
                         background=COLORS["background"], highlightthickness=0,
                         borderwidth=0, cursor="hand2", takefocus=1)
        self.variable = variable
        self.command = command
        self._photo = None
        self.bind("<Button-1>", self._toggle)
        self.bind("<space>", self._toggle)
        self.bind("<Return>", self._toggle)
        self.variable.trace_add("write", self._redraw)
        self._redraw()

    def _redraw(self, *_args):
        enabled = bool(self.variable.get())
        image = rounded_image(52, 28, background=COLORS["background"],
                              fill=COLORS["gold"] if enabled else COLORS["raised"],
                              outline=COLORS["gold"] if enabled else COLORS["muted"],
                              radius=14)
        draw = ImageDraw.Draw(image)
        x = 37 if enabled else 15
        draw.ellipse((x - 9, 5, x + 9, 23), fill=COLORS["background"] if enabled else "#D6DCE3")
        self._photo = ImageTk.PhotoImage(image, master=self)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)

    def _toggle(self, _event):
        self.focus_set()
        self.variable.set(not bool(self.variable.get()))
        self.command()


class GoldCheck(tk.Frame):
    """Mockup-style gold checkbox, preserving Tk variables and saved callbacks."""

    def __init__(self, parent, text, variable, command, *, on_panel=False,
                 wraplength=0):
        self.background_color = COLORS["panel"] if on_panel else COLORS["background"]
        super().__init__(parent, background=self.background_color, borderwidth=0,
                         highlightthickness=0)
        self.variable = variable
        self.command = command
        self.box = tk.Canvas(self, width=23, height=23,
                             background=self.background_color, borderwidth=0,
                             highlightthickness=0, cursor="hand2", takefocus=1)
        self.box.pack(side="left", padx=(0, 9))
        self.label = tk.Label(self, text=text, font=("Segoe UI", 10),
                              anchor="w", justify="left", wraplength=wraplength,
                              foreground=COLORS["text"], background=self.background_color,
                              cursor="hand2")
        self.label.pack(side="left", fill="x")
        for widget in (self.box, self.label):
            widget.bind("<Button-1>", self._toggle)
        for key in ("<space>", "<Return>"):
            self.box.bind(key, self._toggle)
        self.variable.trace_add("write", self._redraw)
        self._photo = None
        self._redraw()

    def _redraw(self, *_args):
        checked = bool(self.variable.get())
        image = rounded_image(23, 23, background=self.background_color,
                              fill=COLORS["gold"] if checked else COLORS["raised"],
                              outline=COLORS["gold"] if checked else COLORS["border"],
                              radius=5)
        if checked:
            draw = ImageDraw.Draw(image)
            draw.line([(6, 12), (10, 16), (18, 8)],
                      fill=COLORS["background"], width=3, joint="curve")
        self._photo = ImageTk.PhotoImage(image, master=self)
        self.box.delete("all")
        self.box.create_image(0, 0, anchor="nw", image=self._photo)

    def _toggle(self, _event):
        self.box.focus_set()
        self.variable.set(not bool(self.variable.get()))
        self.command()


class ModernNotebook(ttk.Frame):
    """Rounded visual tabs with the same add/select behavior used by the app.

    Pages remain real Tk frames, including their scrollbars and keyboard input.
    Ctrl+Tab / Ctrl+Shift+Tab and left/right arrows navigate the four pages.
    """

    def __init__(self, parent):
        super().__init__(parent)
        self._pages = []
        self._buttons = []
        self._selected = -1
        self._tabbar = ttk.Frame(self)
        self._tabbar.pack(fill="x", pady=(0, 5))
        ttk.Separator(self).pack(fill="x", pady=(0, 5))
        self.bind_all("<Control-Tab>", lambda event: self._window_step(event, 1), add="+")
        self.bind_all("<Control-Shift-Tab>", lambda event: self._window_step(event, -1), add="+")

    def add(self, page, *, text):
        index = len(self._pages)
        width = {"Farm": 93, "Looting": 112, "Record & Review": 181,
                 "Setup & Tools": 161}.get(text, max(100, len(text) * 11 + 30))
        button = RoundedButton(self._tabbar, text=text, variant="tab", height=39,
                               width=width, command=lambda: self.select(index))
        button.pack(side="left", padx=(0, 4))
        button.bind("<Left>", lambda _: self._step(-1))
        button.bind("<Right>", lambda _: self._step(1))
        self._pages.append(page)
        self._buttons.append(button)
        if index == 0:
            self.select(0)

    def select(self, index=None):
        if index is None:
            return self._pages[self._selected] if self._selected >= 0 else None
        if index in self._pages:
            index = self._pages.index(index)
        index = int(index)
        if not 0 <= index < len(self._pages):
            raise IndexError("Notebook page out of range")
        if index != self._selected:
            if self._selected >= 0:
                self._pages[self._selected].pack_forget()
            self._pages[index].pack(fill="both", expand=True)
            self._selected = index
        for position, button in enumerate(self._buttons):
            button.set_selected(position == index)

    def _step(self, direction):
        if self._pages:
            self.select((self._selected + direction) % len(self._pages))
        return "break"

    def _window_step(self, event, direction):
        # Do not hijack keyboard traversal in separate configuration dialogs.
        if event.widget.winfo_toplevel() is self.winfo_toplevel():
            return self._step(direction)
        return None


class RoundedProgress(tk.Canvas):
    """Read-only, rounded telemetry bar."""

    def __init__(self, parent, fill):
        super().__init__(parent, height=12, background=COLORS["panel"],
                         highlightthickness=0, borderwidth=0)
        self.fill = fill
        self.value = 0
        self.bind("<Configure>", self._redraw)

    def update_value(self, value):
        self.value = max(0, min(100, int(value)))
        self._redraw()

    def _redraw(self, _event=None):
        width = max(14, self.winfo_width())
        self.delete("all")
        self.create_line(7, 6, width - 7, 6, width=10,
                         fill=COLORS["raised"], capstyle="round")
        if self.value:
            end = 7 + (width - 14) * self.value / 100
            self.create_line(7, 6, max(7, end), 6, width=10,
                             fill=self.fill, capstyle="round")


class MetricCard:
    """Read-only stat card fed from the app's existing telemetry string."""

    def __init__(self, parent, name: str, progress_style: str):
        self.frame = RoundedPanel(parent, padding=(13, 10))
        top = ttk.Frame(self.frame.content, style="Surface.TFrame")
        top.pack(fill="x")
        color_key = {"Health": "green", "Mana": "blue", "Target": "gold"}.get(name, "gold")
        IconGlyph(top, name.lower(), size=27, color=COLORS[color_key],
                  on_panel=True).pack(side="left", padx=(0, 8))
        ttk.Label(top, text=name.upper(), style="MetricName.TLabel").pack(side="left")
        self.value = ttk.Label(top, text="--", style=f"{name}Value.TLabel")
        self.value.pack(side="right")
        color = COLORS[{"Health.Horizontal.TProgressbar": "green",
                        "Mana.Horizontal.TProgressbar": "blue",
                        "Target.Horizontal.TProgressbar": "gold"}.get(progress_style, "gold")]
        self.progress = RoundedProgress(self.frame.content, color)
        self.progress.pack(fill="x", pady=(10, 0))

    def update(self, percentage: int | None) -> None:
        if percentage is None:
            self.value.configure(text="--")
            self.progress.update_value(0)
        else:
            number = max(0, min(100, int(percentage)))
            self.value.configure(text=f"{number}%")
            self.progress.update_value(number)


class ScrollPage(ttk.Frame):
    """Notebook page with a permanent scrollbar for dense configuration tabs."""

    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, background=COLORS["background"],
                                highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.content = ttk.Frame(self.canvas, padding=(13, 13, 16, 16))
        self.window = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.content.bind("<Configure>", self._size_content)
        self.canvas.bind("<Configure>", self._size_canvas)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Button-4>", lambda _: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind("<Button-5>", lambda _: self.canvas.yview_scroll(3, "units"))

    def _size_content(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _size_canvas(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)

    def _wheel(self, event):
        if event.delta:
            self.canvas.yview_scroll(-int(event.delta / 120) or (-1 if event.delta > 0 else 1), "units")


def style_text(widget: tk.Text) -> None:
    c = COLORS
    widget.configure(background=c["inset"], foreground=c["text"],
                     insertbackground=c["gold"], selectbackground=c["raised"],
                     relief="flat", borderwidth=0, padx=11, pady=8,
                     highlightthickness=1, highlightbackground=c["border"],
                     highlightcolor=c["gold"])
