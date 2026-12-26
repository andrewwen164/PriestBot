"""The PriestBot window. F8 starts or stops, F9 stops at once, F7 shows the overlay."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

from . import __version__, flight, notify, patrol, widgets as ui
from .bot import Bot, Watcher
from .config import Config
from .keybindings import ACTION_LABELS, binding_from_event, normalize_binding
from .loot import QUALITIES, USEFUL_ITEMS, parse_items, signature
from .scorecard import describe
from .overlay import HotkeyFilter, Overlay
from .protocol import State
from .setup_check import DONE, TODO, WARNING, Setup, addon_is_current, next_step, steps

ROOT_DIR = Path(__file__).resolve().parents[1]
LOG_PATH = ROOT_DIR / "priestbot.log"
RECORDINGS = ROOT_DIR / "recordings"
SHOWN_SESSIONS = 10
WINDOWS = sys.platform == "win32"
TURN_S = .3  # when turning without the walking support, in background mode
NOTICE_S = 6.0  # how long the overlay shows an answer about the route
HOTKEYS = {"f8": "toggle", "f6": "record", "shift+f6": "patrol", "f7": "overlay", "shift+f7": "mark"}
SCREENS = ("Play", "Spells", "Moving", "Looting", "Sessions", "Settings", "Help")

SPELL_GROUPS = (
    ("Attacks", (
        ("mind_blast", "Your main attack, used whenever it is ready"),
        ("pain", "Damage over time, renewed when it runs out"),
        ("mind_flay", "Fills the time between the others"),
        ("devouring_plague", "Extra damage over time, Undead priests only"),
        ("sw_death", "Finishes a target that is almost dead"),
        ("vampiric_embrace", "Your damage heals you"),
        ("wand", "Saves mana and finishes weak targets"))),
    ("Protection and buffs", (
        ("shield", "Before a pull, and again when Weakened Soul is gone"),
        ("heal", "Leaves Shadowform to heal in an emergency"),
        ("shadowform", "Turned on again when it is missing"),
        ("inner_fire", "Renewed between fights"),
        ("fortitude", "Renewed between fights"),
        ("psychic_scream", "Fears when several enemies attack and your health is low"))),
    ("Resting", (
        ("drink", "Your water, between fights"),
        ("food", "Your food, between fights"))),
    ("Targeting and movement", (
        ("next_target", "Finds the next enemy"),
        ("turn", "Used to look around and face the enemy"),
        ("turn_left", "Used to look around and face the enemy"),
        ("forward", "Walks to enemies and along your route"),
        ("jump", "Gets over small obstacles"),
        ("last_target", "Selects the body to loot"),
        ("interact", "Walks to the body and opens it"))),
)
SLIDERS = (  # config field, title, sentence
    ("shield_below", "Emergency shield", "Cast Power Word: Shield in a fight when health drops below"),
    ("heal_below", "Emergency heal", "Leave Shadowform and cast Flash Heal when health drops below"),
    ("conserve_mana", "Save mana", "Use only Shadow Word: Pain and the wand when mana is below"),
    ("wand_finish_below", "Finish with the wand", "Switch to the wand when the target's health is below"),
    ("rest_mana_below", "Drink", "Rest after a fight when mana is below"),
    ("rest_health_below", "Eat", "Rest after a fight when health is below"),
)
QUALITY_COLORS = ("#9d9d9d", "#ffffff", "#1eff00", "#4a9bff", "#c069ff", "#ff8000")
ICONS = {DONE: ("✓", ui.BRIGHT_GREEN), WARNING: ("!", ui.AMBER), TODO: ("➜", ui.AMBER)}


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title(f"PriestBot {__version__}")
        root.configure(bg=ui.BG)
        ui.set_scale(root)
        height = min(ui.px(790), root.winfo_screenheight() - ui.px(90))
        root.geometry(f"{ui.px(740)}x{height}")
        root.minsize(ui.px(720), ui.px(520))
        self.cfg = Config.load()
        self.cfg.save()
        self.events: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.closed = threading.Event()
        self.worker: threading.Thread | None = None
        self.listener = None
        self.watcher: Watcher | None = None
        # Real key presses are off at every launch, on purpose.
        self.mode = tk.StringVar(value="practice")
        self.setup = Setup()
        self.keys: dict[str, str] | None = None
        self.shown_steps = None
        self.last_line, self.repeats = "", 0
        self.capturing: str | None = None
        self.live = False  # the current run presses keys
        self.recorder: patrol.Recorder | None = None
        self.flight: flight.Flight | None = None  # records the current run
        self.outcome = ""  # why the last run ended
        self.notice, self.notice_until = "", 0.0
        self._build()
        self.overlay = Overlay(root, self.cfg.overlay_at, lambda x, y: self._save(overlay_at=[x, y]),
                               lambda: self.toggle(from_game=True), self.switch_mode, self.toggle_recording,
                               self.toggle_patrol, self.toggle_overlay)
        self._update_overlay()
        self.overlay.show(self.cfg.overlay)
        self._show_update_result()
        if WINDOWS:
            self._windows_icon()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind_all("<MouseWheel>", self._wheel)
        root.bind("<KeyPress>", self._captured)
        self._start_hotkeys()
        self._refresh()
        root.after(100, self._poll)

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        nav = tk.Frame(self.root, bg=ui.BG, padx=ui.px(14), pady=ui.px(10))
        nav.pack(fill="x")
        self.tabs, self.screens = {}, {}
        for name in SCREENS:
            self.tabs[name] = ui.Button(nav, name, lambda n=name: self.show(n), ui.CARD)
            self.tabs[name].pack(side="left", padx=(0, ui.px(4)))
        ui.label(nav, f"Version {__version__}", 9, ui.MUTED).pack(side="right")
        self.body = tk.Frame(self.root, bg=ui.BG, padx=ui.px(16))
        self.body.pack(fill="both", expand=True)
        for name in SCREENS:
            if name == "Play":
                self.screens[name] = tk.Frame(self.body, bg=ui.BG)
                self._build_play(self.screens[name])
            else:
                self.screens[name] = ui.Scrolling(self.body)
                getattr(self, "_build_" + name.lower())(self.screens[name].inside)
        self.show("Play")

    def show(self, name: str) -> None:
        self._end_capture()
        self.screen = name
        for other, frame in self.screens.items():
            self.tabs[other].set(other, ui.PURPLE if other == name else ui.CARD)
            frame.pack_forget()
        self.screens[name].pack(fill="both", expand=True)
        if name == "Sessions":
            self._list_sessions()

    def show_spells(self) -> None:
        self.show("Spells")

    def show_moving(self) -> None:
        self.show("Moving")

    def _build_play(self, page) -> None:
        self.banner = tk.Frame(page, bg=ui.CARD, padx=ui.px(14), pady=ui.px(11))
        self.banner.pack(fill="x", pady=(0, ui.px(10)))
        self.status = ui.label(self.banner, "", 15, bold=True, wrap=560)
        self.status.pack(fill="x")
        self.hint = ui.label(self.banner, "", 10, ui.MUTED, wrap=560)
        self.hint.pack(fill="x")

        self.checklist = ui.card(page)

        choices = tk.Frame(page, bg=ui.BG)
        choices.pack(fill="x", pady=(0, ui.px(10)))
        choices.columnconfigure((0, 1), weight=1, uniform="half")
        ui.Choice(choices, "Practice", "Only shows what it would press. Nothing is pressed.",
                  "practice", self.mode, ui.PURPLE).grid(row=0, column=0, sticky="ew", padx=(0, ui.px(5)))
        ui.Choice(choices, "Play for me", "Presses your keys in WoW and fights for you.",
                  "live", self.mode, ui.GREEN).grid(row=0, column=1, sticky="ew", padx=(ui.px(5), 0))
        self.mode.trace_add("write", lambda *_: self._refresh())

        self.start_button = ui.Button(page, "Start", self.toggle, ui.GREEN, size=15, height=58)
        self.start_button.pack(fill="x")
        keys = tk.Frame(page, bg=ui.BG)
        keys.pack(fill="x", pady=(ui.px(4), ui.px(10)))
        self.overlay_button = ui.Button(keys, "Show overlay in WoW   F7", self.toggle_overlay, ui.LINE, 9, 30, 200)
        self.overlay_button.pack(side="right")
        ui.label(keys, "In the game: F8 starts and stops. F9 always stops at once.", 9,
                 ui.MUTED, wrap=340).pack(side="left")

        meters = tk.Frame(page, bg=ui.BG)
        meters.pack(fill="x", pady=(0, ui.px(10)))
        self.meters = {}
        for i, (name, color) in enumerate((("Health", "#2c8a4b"), ("Mana", "#2f6fd0"), ("Target", "#b33a3a"))):
            meters.columnconfigure(i, weight=1, uniform="meter")
            self.meters[name] = ui.Meter(meters, name, color)
            self.meters[name].grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else ui.px(6), 0))

        ui.label(page, "What happened", 10, bold=True).pack(fill="x", pady=(0, ui.px(4)))
        self.log_area = tk.Text(page, height=5, state="disabled", wrap="word", font=(ui.FONT, 9), bg=ui.CARD,
                                fg=ui.MUTED, bd=0, highlightthickness=0, padx=ui.px(10), pady=ui.px(8))
        self.log_area.pack(fill="both", expand=True, pady=(0, ui.px(14)))

    def _switch_row(self, page, title, detail, value, command) -> ui.Switch:
        """A switch with its explanation. Clicking the words works too."""
        row = tk.Frame(page, bg=page["bg"])
        row.pack(fill="x", pady=ui.px(5))
        switch = ui.Switch(row, value, command)
        switch.pack(side="left", anchor="n", padx=(0, ui.px(10)))
        words = tk.Frame(row, bg=page["bg"])
        words.pack(side="left", fill="x", expand=True)
        parts = [ui.label(words, title, 10, bold=True)]
        if detail:
            parts.append(ui.label(words, detail, 9, ui.MUTED, wrap=480))
        for part in parts:
            part.pack(fill="x")
            part.configure(cursor="hand2")
            part.bind("<Button-1>", lambda _: switch.press())
        return switch

    def _build_spells(self, page) -> None:
        ui.label(page, "Your spells and keys", 15, bold=True).pack(fill="x")
        self.spells_hint = ui.label(page, "", 10, ui.MUTED, wrap=560)
        self.spells_hint.pack(fill="x", pady=(0, ui.px(10)))
        self.key_buttons, self.auto_buttons, self.spell_switches = {}, {}, {}
        for group, spells in SPELL_GROUPS:
            box = ui.card(page)
            ui.label(box, group, 11, bold=True).pack(fill="x")
            for action, detail in spells:
                line = tk.Frame(box, bg=ui.CARD)
                line.pack(fill="x")
                right = tk.Frame(line, bg=ui.CARD)
                right.pack(side="right")
                self.auto_buttons[action] = ui.Button(right, "Reset", lambda a=action: self.set_key(a, None),
                                                      ui.CARD, 9, 28)
                self.key_buttons[action] = ui.Button(right, "", lambda a=action: self._capture(a), ui.LINE, 9, 30, 120)
                self.key_buttons[action].pack(side="right")
                left = tk.Frame(line, bg=ui.CARD)
                left.pack(side="left", fill="x", expand=True)
                self.spell_switches[action] = self._switch_row(
                    left, ACTION_LABELS[action], detail, action not in self.cfg.disabled,
                    lambda on, a=action: self._use_spell(a, on))

    def _build_moving(self, page) -> None:
        ui.label(page, "Moving", 15, bold=True).pack(fill="x")
        ui.label(page, "PriestBot walks in a straight line and does not see walls, cliffs or water. Use it on open "
                       "ground and stay nearby. It moves only while WoW is the active window.",
                 10, ui.MUTED, wrap=560).pack(fill="x", pady=(0, ui.px(10)))
        box = ui.card(page)
        self._switch_row(box, "Look around for enemies", "Turns in a circle when there is no enemy in front of you.",
                         self.cfg.search, lambda on: self._change_moving(search=on))
        self.walk_switch = self._switch_row(box, "Walk to enemies", "Walks until your first spell reaches the enemy. Gives up after "
                         "10 seconds.", self.cfg.walk, lambda on: self._change_moving(walk=on))
        self.patrol_switch = self._switch_row(
            box, "Patrol my route", "Walks your route back and forth between fights. Shift+F6 in the game does the same.",
            self.cfg.patrol, lambda on: self._change_moving(patrol=on))
        box = ui.card(page)
        ui.label(box, "Your patrol route", 11, bold=True).pack(fill="x")
        ui.label(box, "In WoW, press F6. Walk the way you want PriestBot to walk, then press F6 again. "
                      "The button here does the same.", 9, ui.MUTED, wrap=540).pack(fill="x")
        self.route_map = tk.Canvas(box, height=ui.px(190), bg=ui.BG, bd=0, highlightthickness=0)
        self.route_map.pack(fill="x", pady=ui.px(8))
        self.route_map.bind("<Configure>", lambda _: self._draw_route())
        self.route_message = ui.label(box, "", 10, ui.MUTED, wrap=540)
        self.route_message.pack(fill="x", pady=(0, ui.px(6)))
        row = tk.Frame(box, bg=ui.CARD)
        row.pack(fill="x")
        self.record_button = ui.Button(row, "Start recording", self.toggle_recording, ui.PURPLE, width=170)
        self.record_button.pack(side="left")
        ui.Button(row, "Delete route", self.delete_route).pack(side="left", padx=ui.px(8))
        self._describe_route()

    def _build_looting(self, page) -> None:
        ui.label(page, "Looting", 15, bold=True).pack(fill="x")
        ui.label(page, "After a kill, PriestBot walks to the body and takes only what you choose here. It "
                       "switches off WoW's own Auto Loot, so that these rules decide.",
                 10, ui.MUTED, wrap=560).pack(fill="x", pady=(0, ui.px(10)))
        self.loot_draft = {"loot": self.cfg.loot, "loot_money": self.cfg.loot_money, "loot_quest": self.cfg.loot_quest,
                           "loot_walk": self.cfg.loot_walk}
        self.quality_draft = set(self.cfg.loot_quality)

        def flag(name):
            def change(on):
                self.loot_draft[name] = on
                self._loot_changed()
            return change

        def quality(number):
            def change(on):
                (self.quality_draft.add if on else self.quality_draft.discard)(number)
                self._loot_changed()
            return change
        box = ui.card(page)
        self._switch_row(box, "Loot my kills", "", self.cfg.loot, flag("loot"))
        self._switch_row(box, "Walk to the body", "Also goes back to bodies left behind when another enemy attacked. "
                         "The addon turns on click-to-move and the Interact Key only for this.", self.cfg.loot_walk, flag("loot_walk"))
        box = ui.card(page)
        ui.label(box, "Always take", 11, bold=True).pack(fill="x")
        self._switch_row(box, "Money", "", self.cfg.loot_money, flag("loot_money"))
        self._switch_row(box, "Quest items", "", self.cfg.loot_quest, flag("loot_quest"))
        box = ui.card(page)
        ui.label(box, "Take every item of these qualities", 11, bold=True).pack(fill="x", pady=(0, ui.px(4)))
        grid = tk.Frame(box, bg=ui.CARD)
        grid.pack(fill="x")
        for i, name in enumerate(QUALITIES):
            grid.columnconfigure(i % 3, weight=1, uniform="quality")
            cell = tk.Frame(grid, bg=ui.CARD)
            cell.grid(row=i // 3, column=i % 3, sticky="ew", pady=ui.px(4))
            switch = ui.Switch(cell, i in self.quality_draft, quality(i))
            switch.pack(side="left", padx=(0, ui.px(8)))
            word = ui.label(cell, name, 10, QUALITY_COLORS[i], True, cursor="hand2")
            word.pack(side="left")
            word.bind("<Button-1>", lambda _, s=switch: s.press())
        box = ui.card(page)
        ui.label(box, "Also take these items", 11, bold=True).pack(fill="x")
        ui.label(box, "One per line, whatever the quality. Write the exact name, or contains:cloth for every item "
                      "with cloth in its name.", 9, ui.MUTED, wrap=540).pack(fill="x", pady=(0, ui.px(6)))
        holder = tk.Frame(box, bg=ui.CARD)
        holder.pack(fill="x")
        bar = tk.Scrollbar(holder)
        bar.pack(side="right", fill="y")
        self.items = tk.Text(holder, height=8, font=(ui.FONT, 10), bg=ui.BG, fg=ui.TEXT, insertbackground=ui.TEXT,
                             bd=0, highlightthickness=1, highlightbackground=ui.LINE, highlightcolor=ui.PURPLE,
                             padx=ui.px(8), pady=ui.px(6), yscrollcommand=bar.set)
        self.items.insert("1.0", "\n".join(self.cfg.loot_items))
        self.items.pack(side="left", fill="x", expand=True)
        self.items.edit_modified(False)
        self.items.bind("<<Modified>>", lambda _: self.items.edit_modified() and self._loot_changed())
        bar.configure(command=self.items.yview)
        ui.Button(box, "Add useful bags, cloth and materials", self.add_useful_items).pack(
            anchor="w", pady=(ui.px(8), 0))
        self.loot_message = ui.label(page, "", 10, ui.MUTED, wrap=560)
        self.loot_message.pack(fill="x")
        self.loot_button = ui.Button(page, "Save loot rules", self.save_loot, ui.LINE, 11, 42)
        self.loot_button.pack(anchor="w", pady=(ui.px(6), ui.px(16)))

    def _build_sessions(self, page) -> None:
        ui.label(page, "Your sessions", 15, bold=True).pack(fill="x")
        ui.label(page, "PriestBot writes down what it sees and does, and notices when something goes wrong. If you see "
                       "a problem yourself, press Shift+F7 in WoW to mark the moment.",
                 10, ui.MUTED, wrap=560).pack(fill="x", pady=(0, ui.px(10)))
        box = ui.card(page)
        self._switch_row(box, "Record my sessions", "With pictures of the WoW window when something goes wrong. They can "
                         "show chat and other players. Everything stays on this PC, and the oldest sessions are deleted "
                         "above 500 MB. Applies from the next start.",
                         self.cfg.record, lambda on: self._save(record=on))
        ui.Button(box, "Open the folder", self.open_recordings).pack(anchor="w", pady=(ui.px(6), 0))
        self.session_list = tk.Frame(page, bg=ui.BG)
        self.session_list.pack(fill="x")

    def _list_sessions(self) -> None:
        for child in self.session_list.winfo_children():
            child.destroy()
        found = flight.summaries(RECORDINGS, SHOWN_SESSIONS + 5)
        if not found:
            ui.label(self.session_list, "No sessions yet. Play for a while, then look here.", 10,
                     ui.MUTED).pack(fill="x", pady=ui.px(10))
        for i, session in enumerate(found[:SHOWN_SESSIONS]):
            box = ui.card(self.session_list)
            day, at = session["started"].split("T")
            mode = "" if session["live"] else ", practice"
            ui.label(box, f"{day}  {at[:5]}{mode}   (version {session['version']})", 10, bold=True).pack(fill="x")
            earlier = [s for s in found[i + 1:] if s["live"] == session["live"]]
            ui.label(box, describe(session, earlier), 10, wrap=540).pack(fill="x")
            for problem in session["problems"][:5]:
                ui.label(box, f"{problem['clock'][:5]}  {problem['text']}", 9, ui.AMBER, wrap=540).pack(fill="x")
            more = len(session["problems"]) - 5
            if more > 0:
                ui.label(box, f"and {more} more", 9, ui.MUTED).pack(fill="x")

    def open_recordings(self) -> None:
        if WINDOWS and RECORDINGS.is_dir():
            os.startfile(str(RECORDINGS))
        else:
            messagebox.showinfo("Recordings", f"Your sessions will be here:\n{RECORDINGS}", parent=self.root)

    def mark(self) -> None:
        """Remember this moment in the recording."""
        if self.flight and self.running:
            self.flight.mark()
            self._notify("Moment saved.")
        else:
            self._notify("Nothing is being recorded right now.")

    def _build_settings(self, page) -> None:
        ui.label(page, "Settings", 15, bold=True).pack(fill="x")
        ui.label(page, "Changes are saved and used right away.", 10, ui.MUTED).pack(fill="x", pady=(0, ui.px(10)))
        box = ui.card(page)
        ui.label(box, "When to act", 11, bold=True).pack(fill="x")
        for name, title, sentence in SLIDERS:
            self._slider(box, name, title, sentence)
        box = ui.card(page)
        ui.label(box, "Fighting", 11, bold=True).pack(fill="x")
        self._switch_row(box, "Shield before every pull", "Uses more mana, but protects your casts.",
                         self.cfg.shield_every_pull, lambda on: self._save(shield_every_pull=on))
        self._switch_row(box, "Keep the shield up in fights",
                         "Casts it again as soon as Weakened Soul is gone, so hits do not cut Mind Flay short. "
                         "Not when saving mana or finishing with the wand.",
                         self.cfg.shield_in_fight, lambda on: self._save(shield_in_fight=on))
        self._switch_row(box, "I have the Improved Shadow Word: Pain talent",
                         "Then the spell lasts 24 seconds instead of 18.",
                         self.cfg.pain_duration_s >= 24, lambda on: self._save(pain_duration_s=24.0 if on else 18.0))
        self._switch_row(box, "Keep playing while I use another window",
                         "Experimental. WoW must stay visible, and PriestBot does not walk. Applies from the next start.",
                         self.cfg.input_mode == "background",
                         lambda on: self._save(input_mode="background" if on else "foreground"))
        self._switch_row(box, "Fear when several enemies attack",
                         "Casts Psychic Scream when two or more are on you and your health is below 65%.",
                         self.cfg.scream, lambda on: self._save(scream=on))
        self._switch_row(box, "Keep the Well Fed buff", "Eats your food between fights when the buff is missing. "
                         "Needs a food that gives it.", self.cfg.stat_food, lambda on: self._save(stat_food=on))
        box = ui.card(page)
        ui.label(box, "Discord alert", 11, bold=True).pack(fill="x")
        self._switch_row(box, "Tell me on Discord when I die", "Sent only while PriestBot is playing for you.",
                         self.cfg.discord_alerts, lambda on: self._save(discord_alerts=on))
        ui.label(box, "Webhook link. In Discord: channel settings, Integrations, Webhooks, Copy Webhook URL. "
                      "Keep it private, like a password.", 9, ui.MUTED, wrap=540).pack(fill="x", pady=(ui.px(4), 0))
        self.webhook = tk.StringVar(value=self.cfg.discord_webhook)
        tk.Entry(box, textvariable=self.webhook, show="•", font=(ui.FONT, 10), bg=ui.BG, fg=ui.TEXT, bd=0,
                 insertbackground=ui.TEXT, highlightthickness=1, highlightbackground=ui.LINE,
                 highlightcolor=ui.PURPLE).pack(fill="x", ipady=ui.px(6), pady=ui.px(6))
        self.webhook.trace_add("write", lambda *_: self._webhook_changed())
        row = tk.Frame(box, bg=ui.CARD)
        row.pack(fill="x")
        ui.Button(row, "Send a test message", self.test_discord).pack(side="left")
        self.discord_message = ui.label(row, "", 9, ui.MUTED, wrap=360)
        self.discord_message.pack(side="left", padx=ui.px(10))

    def _slider(self, page, name, title, sentence) -> None:
        row = tk.Frame(page, bg=ui.CARD)
        row.pack(fill="x", pady=(ui.px(8), 0))
        ui.label(row, title, 10, bold=True).pack(fill="x")
        ui.label(row, sentence, 9, ui.MUTED, wrap=540).pack(fill="x")
        line = tk.Frame(row, bg=ui.CARD)
        line.pack(fill="x")
        shown = ui.label(line, f"{getattr(self.cfg, name):.0%}", 11, bold=True, width=5)
        shown.pack(side="right")

        def moved(value):
            shown.configure(text=f"{int(float(value))}%")
            self._save(**{name: int(float(value)) / 100})
        scale = tk.Scale(line, from_=0, to=95, resolution=5, orient="horizontal", showvalue=False, bg=ui.PURPLE,
                         activebackground=ui.lighter(ui.PURPLE), troughcolor=ui.LINE, bd=0, relief="flat",
                         highlightthickness=ui.px(2), highlightbackground=ui.CARD, highlightcolor=ui.TEXT,
                         sliderrelief="flat", sliderlength=ui.px(22), width=ui.px(12), cursor="hand2")
        scale.set(round(getattr(self.cfg, name) * 100))
        scale.configure(command=moved)
        scale.pack(side="left", fill="x", expand=True, padx=(0, ui.px(10)))

    def _build_help(self, page) -> None:
        ui.label(page, "How to use PriestBot", 15, bold=True).pack(fill="x", pady=(0, ui.px(10)))
        box = ui.card(page)
        for i, text in enumerate((
                "Open WoW and log in to your priest.",
                "Double-click the PriestBot icon on your desktop.",
                "On the Play screen, follow the checklist until every line has a green tick.",
                "Choose Practice to watch what it would do, or Play for me to let it fight.",
                "Press Start, or F8 inside the game. Press F9 to stop at any time.",
                "In the game, F7 shows a small overlay with all controls, F6 records a route and Shift+F6 "
                "switches patrol on or off. Shift+F7 marks a moment when something went wrong."), 1):
            ui.label(box, f"{i}.  {text}", 10, wrap=540).pack(fill="x", pady=ui.px(2))
        for title, detail, button, command in (
                ("Update PriestBot", "Choose the new PriestBot ZIP. Do not unpack it. Your settings are kept.",
                 "Update from ZIP", self.update_from_zip),
                ("WoW addon", "PriestBridge is the only addon you need. It shows PriestBot your health, mana and "
                              "cooldowns. Install it again if the checklist says so.",
                 "Install addon", self.install_addon),
                ("WoW is in another folder", "Choose the Interface/AddOns folder inside your WoW folder.",
                 "Choose folder", self.change_addon_folder),
                ("Desktop icon is missing", "Puts the PriestBot icon back on your desktop.",
                 "Create icon", self.recreate_shortcut),
                ("Something went wrong", "The log file has the details of every run.",
                 "Open log file", self.open_log)):
            box = ui.card(page)
            ui.Button(box, button, command, width=140).pack(side="right", padx=(ui.px(12), 0))
            words = tk.Frame(box, bg=ui.CARD)
            words.pack(side="left", fill="x", expand=True)
            ui.label(words, title, 10, bold=True).pack(fill="x")
            ui.label(words, detail, 9, ui.MUTED, wrap=380).pack(fill="x")

    def _windows_icon(self) -> None:
        try:
            from .icon_asset import create_priest_icon
            self.root.iconbitmap(str(create_priest_icon(ROOT_DIR)))
        except (OSError, ImportError, tk.TclError):
            pass  # cosmetic only

    def _wheel(self, event) -> None:
        page = self.screens[self.screen]
        if isinstance(page, ui.Scrolling) and event.widget is not self.items:
            page.wheel(event)

    # ------------------------------------------------------------------ status
    def _say(self, status: str, hint: str = "", color: str = ui.CARD) -> None:
        for widget in (self.banner, self.status, self.hint):
            widget.configure(bg=color)
        self.status.configure(text=status)
        self.hint.configure(text=hint, fg=ui.MUTED if color == ui.CARD else ui.TEXT)

    def _steps(self):
        return steps(self.setup, self.cfg)

    def _refresh(self) -> None:
        """Redraw everything that depends on the setup, while the bot is idle."""
        items = self._steps()
        if items != self.shown_steps:
            self.shown_steps = items
            self._draw_checklist(items)
        self._show_keys()
        if self.running:
            return
        live, todo = self.mode.get() == "live", next_step(items)
        self.start_button.set("Start playing" if live else "Start practice",
                              ui.LINE if todo else ui.GREEN if live else ui.PURPLE)
        if self.outcome:
            self._say(self.outcome, "Press Start to go again.")
        elif todo:
            self._say("Next: " + todo.title, todo.detail)
        elif self.setup.keys is None:
            self._say("Reading your action bars", "This takes a few seconds.")
        else:
            self._say("Ready to play" if live else "Ready to practice",
                      "Press Start. PriestBot switches to WoW for you.")

    def _draw_checklist(self, items) -> None:
        for child in self.checklist.winfo_children():
            child.destroy()
        for step in items:
            row = tk.Frame(self.checklist, bg=ui.CARD)
            row.pack(fill="x", pady=ui.px(3))
            icon, color = ICONS.get(step.state, ("○", ui.MUTED))
            ui.label(row, icon, 12, color, True, width=2).pack(side="left", anchor="n")
            if step.button:
                ui.Button(row, step.button, getattr(self, step.command), ui.PURPLE).pack(side="right")
            words = tk.Frame(row, bg=ui.CARD)
            words.pack(side="left", fill="x", expand=True)
            ui.label(words, step.title, 10, bold=True).pack(fill="x")
            if step.detail:
                ui.label(words, step.detail, 9, ui.MUTED, wrap=380).pack(fill="x")

    def _show_state(self, s: State | None) -> None:
        self.meters["Health"].set(s and s.hp)
        self.meters["Mana"].set(s and s.mana)
        self.meters["Target"].set(s.target_hp if s and s.target_exists else None)

    # --------------------------------------------------------------------- log
    def log(self, text: str) -> None:
        now, text = time.strftime("%H:%M:%S"), text.replace("\n", " ")
        area = self.log_area
        area.configure(state="normal")
        if text == self.last_line:
            self.repeats += 1
            area.delete("end-2l", "end-1l")
            shown = f"{text}  (×{self.repeats})"
        else:
            self.last_line, self.repeats, shown = text, 1, text
        area.insert("end", f"{now[:5]}  {shown}\n")
        area.delete("1.0", "end-300l")
        area.see("end")
        area.configure(state="disabled")
        try:
            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(f"{now} {text}\n")
        except OSError:
            pass

    def open_log(self) -> None:
        if WINDOWS and LOG_PATH.exists():
            os.startfile(str(LOG_PATH))
        else:
            messagebox.showinfo("Log file", f"The log file is here:\n{LOG_PATH}", parent=self.root)

    # ---------------------------------------------------------------- settings
    def _save(self, **changes) -> None:
        for name, value in changes.items():
            setattr(self.cfg, name, value)
        try:
            self.cfg.save()
        except OSError as exc:
            self.log(f"Your settings could not be saved: {exc}")

    def _use_spell(self, action: str, on: bool) -> None:
        others = [a for a in self.cfg.disabled if a != action]
        self._save(disabled=others if on else [*others, action])
        self._refresh()

    def _current_keys(self) -> dict[str, str]:
        return {**(self.keys or {}), **self.cfg.keys}

    def _show_keys(self) -> None:
        keys = self._current_keys()
        for action, button in self.key_buttons.items():
            if action == self.capturing:
                button.set("Press a key...", ui.PURPLE)
            elif action in keys:
                button.set(keys[action].upper(), ui.LINE)
            else:
                button.set("No key" if self.keys is not None else "Set a key", ui.LINE)
            typed = action in self.cfg.keys
            if typed != bool(self.auto_buttons[action].winfo_manager()):
                if typed:
                    self.auto_buttons[action].pack(side="right", padx=(0, ui.px(4)))
                else:
                    self.auto_buttons[action].pack_forget()
        if self.capturing:
            self.spells_hint.configure(text=f"Press the key you use in WoW for {ACTION_LABELS[self.capturing]}. "
                                            "Esc cancels.", fg=ui.TEXT)
        else:
            self.spells_hint.configure(text="Keys are read from your WoW action bars by themselves. Click a key only "
                                            "if it is wrong. Turn a switch off to never use that spell.", fg=ui.MUTED)

    def _capture(self, action: str) -> None:
        self.capturing = None if self.capturing == action else action
        self.root.focus_set()  # so that Space or Enter does not press a button
        self._show_keys()

    def _end_capture(self) -> None:
        if getattr(self, "capturing", None):
            self.capturing = None
            self._show_keys()

    def _captured(self, event) -> str | None:
        if not self.capturing:
            return None
        action = self.capturing
        if event.keysym == "Escape":
            self._end_capture()
            return "break"
        try:
            key = binding_from_event(event.keysym, event.keycode, event.state, WINDOWS)
        except ValueError:
            self.spells_hint.configure(text="PriestBot cannot use that key. Try another one, or Esc to cancel.",
                                       fg=ui.AMBER)
            return "break"
        if key:
            self._try_key(action, key)
        return "break"

    def _try_key(self, action: str, key: str) -> None:
        taken = next((a for a, k in self._current_keys().items() if k == key and a != action), None)
        if taken:
            self.spells_hint.configure(text=f"{key.upper()} is already used for {ACTION_LABELS[taken]}. "
                                            "Try another one, or Esc to cancel.", fg=ui.AMBER)
        else:
            self.set_key(action, key)

    def set_key(self, action: str, key: str | None) -> None:
        """Use this key, or with None the one found on the action bars."""
        self.capturing = None
        # Changed in place, because a running bot shares this dictionary.
        if key is None:
            self.cfg.keys.pop(action, None)
        else:
            self.cfg.keys[action] = normalize_binding(key)
        self._save()
        self._refresh()

    # ------------------------------------------------------------------ moving
    def _change_moving(self, **changes) -> None:
        self._save(**changes)
        self._refresh()

    def toggle_patrol(self) -> None:
        on = not self.cfg.patrol
        if on and not patrol.usable(self.cfg.route):
            self._describe_route("Record a route first, with F6.")
            return
        # Patrol is walking, so it needs that switch too.
        self._change_moving(patrol=on, walk=self.cfg.walk or on)
        self.walk_switch.set(self.cfg.walk)
        self.patrol_switch.set(on)
        self._notify(("Patrol is on." if self.running else "Patrol is on. F8 starts PriestBot.") if on
                     else "Patrol is off.")

    def toggle_recording(self) -> None:
        if self.recorder:
            recorder, self.recorder = self.recorder, None
            try:
                self._save(route=recorder.finish())
                self._describe_route()
                self._notify(self.route_message["text"] + ("" if self.cfg.patrol else " Shift+F6 turns patrol on."))
            except ValueError as exc:
                self._describe_route(str(exc))
        elif self.running:
            self._describe_route("Stop PriestBot first.")
        elif self.setup.problem:
            self._describe_route("PriestBot cannot see the addon yet. Follow the checklist on the Play screen.")
        else:
            self.recorder = patrol.Recorder()
            self._describe_route()
        self._refresh()

    def _record(self, state: State | None) -> None:
        """Add the current position while recording. Called for every reading."""
        if self.recorder and state and state.pose:
            try:
                self.recorder.add(state.pose)
                self._describe_route()
            except ValueError as exc:
                self.recorder = None
                self._describe_route(f"Recording stopped. {exc}")

    def delete_route(self) -> None:
        if self.running:
            self._describe_route("Stop PriestBot first.")
            return
        if not self.cfg.route or messagebox.askyesno("Delete route", "Delete your patrol route?", parent=self.root):
            self.recorder = None
            self._save(route={})
            self._describe_route()
            self._refresh()

    def _describe_route(self, problem: str = "") -> None:
        route = self.recorder.route if self.recorder else self.cfg.route
        yards = f"{patrol.length(route):.0f} yards"
        if problem:
            text = problem
            self._notify(problem)
        elif self.recorder:
            text = f"Recording: {yards}. Press F6 when you are at the end."
        elif route:
            text = f"Saved: {yards}."
        else:
            text = "No route yet."
        self.route_message.configure(text=text, fg=ui.AMBER if problem or self.recorder else ui.MUTED)
        self.record_button.set("Finish recording" if self.recorder else "Record a new route" if route
                               else "Start recording", ui.RED if self.recorder else ui.PURPLE)
        self._draw_route()

    # ----------------------------------------------------------------- overlay
    def _notify(self, text: str) -> None:
        """An answer for the player, who may only see the overlay."""
        self.notice, self.notice_until = text, time.monotonic() + NOTICE_S

    def toggle_overlay(self) -> None:
        self._show_overlay(not self.cfg.overlay)

    def _show_overlay(self, on: bool) -> None:
        if on != self.cfg.overlay:
            self._save(overlay=on)
        self._update_overlay()
        self.overlay.show(on)

    def switch_mode(self) -> None:
        if self.running:
            self._notify("Stop PriestBot first.")
        else:
            self.mode.set("practice" if self.mode.get() == "live" else "live")

    def _update_overlay(self) -> None:
        self.overlay_button.set(f"{'Hide' if self.cfg.overlay else 'Show'} overlay in WoW   F7")
        title, hint, color = self.status["text"], self.hint["text"], ui.TEXT
        if time.monotonic() < self.notice_until:
            title, hint, color = self.notice, "", ui.AMBER
        elif self.recorder:
            title, hint, color = self.route_message["text"], "", ui.AMBER
        button = self.start_button
        self.overlay.update(title, hint, color, (button.text, button.color), self.mode.get(), self.running,
                            self.recorder is not None, self.cfg.patrol)

    def _hotkey(self, name: str) -> None:
        """A key pressed anywhere in Windows. All but F8 count only in WoW or here."""
        if name == "toggle":
            self.toggle(from_game=True)
        elif not self._in_front():
            return
        elif name == "overlay":
            self.toggle_overlay()
        else:
            self._show_overlay(True)  # so that the answer can be seen in the game
            {"record": self.toggle_recording, "patrol": self.toggle_patrol, "mark": self.mark}[name]()

    def _in_front(self) -> bool:
        if not WINDOWS or self.root.focus_get() is not None:
            return True
        from .input_control import game_has_focus
        return game_has_focus(self.cfg.allowed_processes)

    def _draw_route(self) -> None:
        canvas = self.route_map
        canvas.delete("all")
        points = (self.recorder.route if self.recorder else self.cfg.route).get("points") or []
        if len(points) < 2:
            return
        # In WoW x grows to the north and y to the west, so this map has north at the top.
        across, up = [-p[1] for p in points], [-p[0] for p in points]
        width, height, edge = canvas.winfo_width(), canvas.winfo_height(), ui.px(16)
        scale = min((width - 2 * edge) / max(1, max(across) - min(across)),
                    (height - 2 * edge) / max(1, max(up) - min(up)))
        left = (width - scale * (max(across) - min(across))) / 2
        top = (height - scale * (max(up) - min(up))) / 2
        line = [(left + (x - min(across)) * scale, top + (y - min(up)) * scale) for x, y in zip(across, up)]
        canvas.create_line(line, fill=ui.PURPLE, width=ui.px(3), joinstyle="round")
        for (x, y), color in ((line[0], ui.BRIGHT_GREEN), (line[-1], ui.AMBER)):
            r = ui.px(5)
            canvas.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="")

    def _loot_changed(self) -> None:
        self.items.edit_modified(False)
        self.loot_button.set("Save loot rules", ui.GREEN)
        self.loot_message.configure(text="You have unsaved changes.", fg=ui.AMBER)

    def add_useful_items(self) -> None:
        lines = self.items.get("1.0", "end").strip().splitlines()
        have = {line.strip().lower() for line in lines}
        new = [name for name in USEFUL_ITEMS if name.lower() not in have]
        if new:
            self.items.delete("1.0", "end")
            self.items.insert("1.0", "\n".join([*lines, *new]))
            self._loot_changed()
        else:
            self.loot_message.configure(text="They are already on your list.", fg=ui.TEXT)

    def save_loot(self) -> None:
        try:
            items = parse_items(self.items.get("1.0", "end"))
        except ValueError as exc:
            self.loot_message.configure(text=str(exc), fg=ui.AMBER)
            return
        self._save(loot_quality=sorted(self.quality_draft), loot_items=items, **self.loot_draft)
        self.loot_button.set("Save loot rules", ui.LINE)
        if self.running:
            text = "Saved. Stop PriestBot, then press Install addon on the Play screen to use the new rules."
        elif self._installed(quiet=True):
            text = "Saved. Now type /reload in the WoW chat to use the new rules."
            self.install_addon()
        else:
            text = "Saved."
        self.loot_message.configure(text=text, fg=ui.TEXT)

    # ----------------------------------------------------------------- discord
    def _webhook_changed(self) -> None:
        url = self.webhook.get().strip()
        good = not url or notify.valid_webhook(url)
        self.discord_message.configure(text="" if good else "This is not a Discord webhook link yet.")
        if good:
            self._save(discord_webhook=url)

    def test_discord(self) -> None:
        if not notify.valid_webhook(self.webhook.get()):
            self.discord_message.configure(text="Paste your webhook link first.")
            return
        self.discord_message.configure(text="Sending...")
        notify.send_in_background(self.webhook.get(), "PriestBot test: death alerts work.",
                                  lambda result: self.events.put(("discord", result)))

    def _died(self) -> None:
        if self.cfg.discord_alerts and self.cfg.discord_webhook:
            notify.send_in_background(self.cfg.discord_webhook, "Your priest died. PriestBot has stopped.",
                                      lambda result: self.events.put(("log", result)))

    # --------------------------------------------------------------- start/stop
    @property
    def running(self) -> bool:
        return self.worker is not None

    def toggle(self, from_game: bool = False) -> None:
        if self.running:
            self.stop.set()
            return
        if self.recorder:
            self._describe_route("Finish recording first, with F6.")
            return
        self.show("Play")
        s, todo = self.setup, next_step(self._steps())
        # Our own window may be covering the addon's strip, so an unreadable strip
        # does not block the start. WoW comes to the front and the bot looks again.
        if todo and not (s.problem and s.game_open and s.addon_current):
            self.outcome = ""
            self._refresh()
            self._say("First: " + todo.title, todo.detail, "#7a4d0b")
            return
        live = self.mode.get() == "live"
        if live and self.listener is None:
            self._say("PriestBot cannot play right now", "The F9 stop key is not working. Restart PriestBot.", "#7a4d0b")
            return
        if not from_game:
            self._show_game()
        self.outcome, self.live = "", live
        found = dict(self.watcher.keys.found) if self.watcher else None
        # Each run owns its stop flag, so an old run can never be revived.
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self._work, args=(self.stop, live, found), daemon=True)
        self.worker.start()
        self.start_button.set("Stop", ui.RED)
        self._say("Starting", "", "#17603a" if live else "#4a2f86")
        self.log("Started, playing for you" if live else "Started in practice, no keys are pressed")

    def _show_game(self) -> None:
        if WINDOWS:
            from .background_input import WindowsMessages, choose_game_window
            try:
                api = WindowsMessages()
                api.bring_to_front(choose_game_window(self.cfg.allowed_processes, api).hwnd)
            except (OSError, RuntimeError) as exc:
                self.log(f"Click on the WoW window yourself: {exc}")

    def _work(self, stop: threading.Event, live: bool, found) -> None:
        emit = lambda kind, value: self.events.put((kind, value))
        try:
            from mss import mss
            from .protocol import ScreenReader
            focused, send = self._keyboard(stop)
            with mss() as sct:
                motor = None
                if self.cfg.record:
                    self.flight = flight.Flight(RECORDINGS, self.cfg, live, emit,
                                                flight.windows_grab(self.cfg.allowed_processes),
                                                moves=self.cfg.input_mode == "foreground")
                if self.cfg.input_mode == "foreground":
                    from .motor import Motor
                    motor = Motor(self.cfg.allowed_processes, stop.is_set, sct)
                Bot(self.cfg, ScreenReader(sct).read, send, focused, emit, live, stop, found=found, motor=motor,
                    flight=self.flight).run()
        except Exception as exc:  # report it in the window instead of dying silently
            emit("log", f"Error: {exc!r}")
            emit("status", f"Stopped: {exc}")
        recorded, self.flight = self.flight, None
        if recorded:
            summary = recorded.close()
            if summary:
                emit("log", flight.closing_line(summary, RECORDINGS))
        emit("done", None)

    def _keyboard(self, stop: threading.Event):
        """Return (focused, send) for the chosen input mode."""
        allowed = self.cfg.allowed_processes
        if self.cfg.input_mode == "background":
            from .background_input import (WindowsMessages, choose_game_window, post_game_hold,
                                           post_game_key, target_is_valid)
            api = WindowsMessages()
            window = choose_game_window(allowed, api)

            def send(action, key):
                if action == "turn":
                    post_game_hold(key, window, allowed, seconds=TURN_S, api=api, cancelled=stop.is_set)
                else:
                    post_game_key(key, window, allowed, api=api, cancelled=stop.is_set)
            return (lambda: target_is_valid(window, allowed, api)), send
        from .input_control import game_has_focus, hold_game_key, press_game_key

        def send(action, key):
            if action == "turn":
                hold_game_key(key, allowed, seconds=TURN_S, cancelled=stop.is_set)
            else:
                press_game_key(key, allowed)
        return (lambda: game_has_focus(allowed)), send

    def _start_hotkeys(self) -> None:
        try:
            from pynput import keyboard

            keys = HotkeyFilter(time.monotonic)

            def on_press(key):
                if key == keyboard.Key.f9:
                    self.stop.set()  # directly, without waiting for the window
                    return
                hotkey = keys.pressed(getattr(key, "name", None) or "")
                if hotkey in HOTKEYS:
                    self.events.put(("hotkey", HOTKEYS[hotkey]))

            def on_release(key):
                keys.released(getattr(key, "name", None) or "")
            listener = keyboard.Listener(on_press=on_press, on_release=on_release)
            listener.start()
            self.listener = listener
        except Exception as exc:
            self.log(f"The keys F6 to F9 are not available: {exc}")

    # ------------------------------------------------------- watching the setup
    def start_watching(self) -> None:
        threading.Thread(target=self._watch, daemon=True).start()

    def _game_open(self) -> bool:
        from .background_input import WindowsMessages
        allowed = {name.casefold() for name in self.cfg.allowed_processes}
        return any(w.exe.casefold() in allowed for w in WindowsMessages().windows())

    def _watch(self) -> None:
        try:
            from mss import mss
            from .protocol import ScreenReader
            with mss() as sct:
                self.watcher = Watcher(self.cfg, ScreenReader(sct).read, self._game_open,
                                       lambda: addon_is_current(ROOT_DIR), lambda: signature(self.cfg))
                while not self.closed.is_set():
                    wait = .3
                    if not self.running:
                        wait = self.watcher.look()
                        self.events.put(("setup", (self.watcher.setup, self.watcher.state)))
                    self.closed.wait(wait)
        except Exception as exc:
            self.events.put(("log", f"The setup check stopped: {exc!r}"))

    def _poll(self) -> None:
        setup = latest = None
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "log":
                    self.log(value)
                elif kind == "status":
                    self._show_status(value)
                elif kind == "state":
                    latest, self.keys = value
                elif kind == "setup":
                    setup = value
                elif kind == "hotkey":
                    self._hotkey(value)
                elif kind == "problem":
                    self.log(f"Noticed: {value[1]}")
                elif kind == "died":
                    self._died()
                elif kind == "discord":
                    self.discord_message.configure(text=value)
                elif kind == "done":
                    self._finished()
        except queue.Empty:
            pass
        if latest is not None and self.running:
            self._show_state(latest)
        if setup is not None and not self.running:
            self.setup, state = setup
            self._record(state)
            if self.setup.keys is not None:
                self.keys = self.setup.keys
            self._show_state(state)
            self._refresh()
        self._update_overlay()
        self.root.after(100, self._poll)

    def _show_status(self, text: str) -> None:
        if text.startswith("Stopped"):
            self.outcome = text
        elif text.startswith("Paused: "):
            reason = text.removeprefix("Paused: ")
            self._say("Paused", reason[0].upper() + reason[1:].rstrip(".") + ".", "#7a4d0b")
        else:
            spell = next((name for name in ACTION_LABELS.values() if text.startswith(name + ": ")), None)
            reason = text[len(spell) + 2:] if spell else ""
            title = (spell if self.live else f"Would press {spell}") if spell else text
            self._say(title, reason, "#17603a" if self.live else "#4a2f86")

    def _finished(self) -> None:
        self.worker = None
        self.outcome = self.outcome or "Stopped"
        self.log("Stopped")
        if self.screen == "Sessions":
            self._list_sessions()
        self._refresh()
        if WINDOWS:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)

    # ------------------------------------------------------- install and update
    def _installed(self, quiet: bool = False) -> bool:
        from .install_core import SETTINGS_FILENAME, installed_dir
        if ROOT_DIR == installed_dir().resolve() and (ROOT_DIR / SETTINGS_FILENAME).is_file():
            return True
        if not quiet:
            messagebox.showinfo("Install PriestBot first", "Double-click install_windows.bat once, then open "
                                "PriestBot from the icon on your desktop.", parent=self.root)
        return False

    def _show_update_result(self) -> None:
        from .install_core import STATUS_FILENAME
        path = ROOT_DIR / STATUS_FILENAME
        if path.is_file():
            try:
                self.log(json.loads(path.read_text(encoding="utf-8"))["message"])
                path.unlink()
            except (OSError, ValueError, KeyError) as exc:
                self.log(f"Update result could not be read: {exc}")

    def _paused(self) -> bool:
        if self.running:
            messagebox.showwarning("Stop first", "Press Stop on the Play screen first.", parent=self.root)
        return not self.running

    def update_from_zip(self) -> None:
        if not self._paused() or not self._installed():
            return
        path = filedialog.askopenfilename(title="Choose a PriestBot ZIP",
                                          filetypes=[("PriestBot ZIP", "*.zip")], parent=self.root)
        if not path:
            return
        from .install_core import inspect_zip
        try:
            version, _ = inspect_zip(Path(path))
        except Exception as exc:
            messagebox.showerror("This ZIP cannot be installed", str(exc), parent=self.root)
            return
        if not messagebox.askyesno("Update PriestBot", f"Install version {version}? PriestBot will restart.",
                                   parent=self.root):
            return
        subprocess.Popen([sys.executable, str(ROOT_DIR / "updater_runner.py"), "--zip", path,
                          "--install-dir", str(ROOT_DIR), "--parent-pid", str(os.getpid())],
                         cwd=str(ROOT_DIR), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        self.close()

    def install_addon(self) -> None:
        if not self._paused() or not self._installed():
            return
        self.log("Installing the addon. Windows may ask for permission.")

        def work():
            from .install_core import install_addon_for_user
            try:
                done = install_addon_for_user(ROOT_DIR)
                message = ("Addon installed. Type /reload in the WoW chat." if done else
                           "The addon was not installed. Try again and allow it when Windows asks.")
            except Exception as exc:
                message = f"The addon was not installed: {exc}"
            self.events.put(("log", message))
        threading.Thread(target=work, daemon=True).start()

    def change_addon_folder(self) -> None:
        if not self._paused() or not self._installed():
            return
        from .install_core import load_settings, save_settings
        settings = load_settings(ROOT_DIR)
        chosen = filedialog.askdirectory(title="Choose the Interface/AddOns folder", parent=self.root)
        if not chosen:
            return
        if Path(chosen).name.casefold() != "addons":
            messagebox.showwarning("Wrong folder", "Choose the folder named AddOns, inside Interface in your WoW "
                                   "folder.", parent=self.root)
            return
        settings.update(addons_dir=chosen, addon_pending=True)
        save_settings(ROOT_DIR, settings)
        self.log(f"AddOns folder: {chosen}")
        self.show("Play")
        self.install_addon()

    def recreate_shortcut(self) -> None:
        if self._installed():
            from .install_core import create_desktop_shortcut
            try:
                create_desktop_shortcut(ROOT_DIR)
                messagebox.showinfo("Done", "The PriestBot icon is on your desktop.", parent=self.root)
            except Exception as exc:
                messagebox.showerror("The icon was not created", str(exc), parent=self.root)

    def close(self) -> None:
        self.stop.set()
        self.closed.set()
        if self.listener:
            self.listener.stop()
        self.root.destroy()


def main() -> None:
    if WINDOWS:
        import ctypes
        try:  # sharp text, and the same pixels as the screen reader
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    App(root).start_watching()
    root.mainloop()


if __name__ == "__main__":
    main()
