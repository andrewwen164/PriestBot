"""GUI + F7 calibration, F8 start/pause, F9 emergency stop.

Opt-in background PostMessage support for a visible WoW window. No client memory
or injected code. All modes default to dry-run on every launch.
"""
from __future__ import annotations
import os
import json
from pathlib import Path
import queue
import random
import re
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from .config import Config, CONFIG_PATH
from .engine import CAST_ACTIONS, PriestEngine, cast_reaction_delay_s
from .keybindings import ACTION_LABELS, validate_bindings
from .ui_theme import (COLORS, GoldCheck, IconGlyph, LiveSwitch, MetricCard,
                       ModernNotebook, RoundedButton, RoundedPanel, RoundedSection,
                       ScrollPage, StatusPill, install_theme, style_text)


class App:
    def __init__(self, root):
        self.root = root
        root.title("PriestBot 0.38.2 - Attended Farmer")
        root.geometry("1180x880")
        root.minsize(930, 700)
        install_theme(root)
        if sys.platform == "win32":
            try:
                from .icon_asset import create_priest_icon
                root.iconbitmap(str(create_priest_icon(Path(__file__).resolve().parents[1])))
            except (AttributeError, OSError, ImportError):
                pass  # Cosmetic window icon must not prevent startup.
        self.cfg = Config.load()
        # Never inherit LIVE INPUT from an older copied config.json at startup.
        # The user must explicitly enable real keys in each app session.
        self.cfg.dry_run = True
        self.live = tk.BooleanVar(value=False)
        self.drink = tk.BooleanVar(value=self.cfg.enable_drink)
        self.autoloot = tk.BooleanVar(value=self.cfg.enable_autoloot)
        self.loot_filter = tk.BooleanVar(value=self.cfg.enable_loot_filter)
        self.loot_qualities = {str(i): tk.BooleanVar(value=self.cfg.loot_quality[str(i)])
                               for i in range(6)}
        self.loot_money = tk.BooleanVar(value=self.cfg.loot_take_money)
        self.loot_quest = tk.BooleanVar(value=self.cfg.loot_take_quest)
        self.damage_mode = tk.StringVar(value=self.cfg.main_damage)
        self.telemetry_source = tk.StringVar(value=self.cfg.telemetry_source)
        self.input_mode = tk.StringVar(value=self.cfg.input_mode)
        self.discord_death_alerts = tk.BooleanVar(value=self.cfg.discord_death_alerts)
        self.discord_webhook_url = tk.StringVar(value=self.cfg.discord_webhook_url)
        self.background_test_cancel = threading.Event()
        self.shield = tk.BooleanVar(value=self.cfg.use_shield)
        self.pain = tk.BooleanVar(value=self.cfg.use_pain)
        self.heal = tk.BooleanVar(value=self.cfg.use_heal)
        self.renew = tk.BooleanVar(value=self.cfg.use_renew)
        self.fortitude = tk.BooleanVar(value=self.cfg.use_fortitude)
        self.inner_fire = tk.BooleanVar(value=self.cfg.use_inner_fire)
        self.well_fed = tk.BooleanVar(value=self.cfg.use_well_fed)
        self.melee_oom = tk.BooleanVar(value=self.cfg.melee_when_oom)
        self.movement = tk.BooleanVar(value=self.cfg.enable_movement)
        self.vision_approach = tk.BooleanVar(value=self.cfg.enable_vision_approach)
        self.continuous_approach = tk.BooleanVar(value=self.cfg.continuous_range_approach)
        self.stop_wand_before_heal = tk.BooleanVar(value=self.cfg.stop_wand_before_heal)
        self.multi_mob_defense = tk.BooleanVar(value=self.cfg.multi_mob_defense_enabled)
        self.psychic_scream = tk.BooleanVar(value=self.cfg.use_psychic_scream)
        self.defensive_kiting = tk.BooleanVar(value=self.cfg.defensive_kiting_enabled)
        self.sector_search = tk.BooleanVar(value=self.cfg.enable_sector_search)
        self.camera_search = tk.BooleanVar(value=self.cfg.camera_search_enabled)
        self.mouse_forward = tk.BooleanVar(value=self.cfg.mouse_forward_after_camera_survey)
        self.skip_tapped = tk.BooleanVar(value=self.cfg.skip_tapped_targets)
        self.patrol_enabled = tk.BooleanVar(value=self.cfg.enable_patrol)
        self.patrol_stride = tk.StringVar(value=f'{self.cfg.patrol_stride_yards:g}')
        self.patrol_moving_scan = tk.BooleanVar(value=self.cfg.patrol_moving_scan_enabled)
        self.patrol_moving_scan_interval = tk.StringVar(
            value=f'{self.cfg.patrol_moving_scan_interval_s:g}')
        self.patrol_record_points = []
        self.patrol_record_active = False
        self.patrol_record_stop = threading.Event()
        self.patrol_record_lock = threading.Lock()
        self.patrol_record_thread = None
        self.patrol_record_error = None
        self.patrol_text = tk.StringVar(value=self._patrol_summary())
        self.stationary_tracking = tk.BooleanVar(value=self.cfg.enable_stationary_tracking)
        self.processes = tk.StringVar(value=", ".join(self.cfg.allowed_processes))
        self.learn_record = tk.BooleanVar(value=self.cfg.learning_record_gameplay)
        self.learn_corrections = tk.BooleanVar(value=self.cfg.learning_record_corrections)
        self.learn_mouse = tk.BooleanVar(value=self.cfg.learning_record_mouse)
        self.learn_all_keys = tk.BooleanVar(value=self.cfg.learning_record_all_keys)
        self.demo_capture_paused = tk.BooleanVar(value=False)
        self.demo_mouse_listener = None
        self.learn_auto = tk.BooleanVar(value=self.cfg.learning_auto_train)
        self.demo_recorder = None
        self.semantic_packet_count = 0
        self.bot_recorder = None
        self.demo_stop = threading.Event()
        self.demo_thread = None
        self.training_running = False
        self.vision_training_running = False
        self.state_text = tk.StringVar(value="Idle. Press F7 in WoW to capture calibration image.")
        self.values_text = tk.StringVar(value="HP --  |  Mana --  |  Target --")
        self.runtime_badge_text = tk.StringVar(value="READY")
        self.input_badge_text = tk.StringVar(value="DRY RUN")
        self.aura_text = tk.StringVar(value="Shield: -- | Pain: -- | Fortitude: -- | Inner Fire: -- | Last cast: --")
        self.target_text = tk.StringVar(value="Target generation: --   |   Spell events: --")
        self.mob_text = tk.StringVar(value="Mobs visible: -- | Engaged: -- | Attacking you: -- | Near 8 yd: -- (read-only)")
        self.decision_text = tk.StringVar(value="Decision: idle")
        self.calibration_text = tk.StringVar(value="Bar calibration: " + self.calibration_summary())
        self.events = queue.Queue()
        self.worker = None
        self.stop_flag = threading.Event()
        self.running = False
        self.log_area = None
        self.metric_cards = {}
        self.listener = None
        self.build()
        self._install_ui_reactivity()
        self.show_last_update_status()
        self.root.after(120, self.poll_events)
        if sys.platform == "win32":
            self.root.after(650, self._repair_shortcut_after_upgrade)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        try:
            from pynput import keyboard
            self.listener = keyboard.Listener(on_press=self.hotkey, on_release=self.key_released)
            self.listener.start()
        except Exception as exc:
            messagebox.showerror("Hotkeys unavailable", f"Install dependencies with setup_windows.bat.\n{exc}")

    def _repair_shortcut_after_upgrade(self):
        try:
            from .install_core import installed_dir, ensure_shortcut_icon_migrated
            current = Path(__file__).resolve().parents[1]
            if current.resolve() == installed_dir().resolve():
                if ensure_shortcut_icon_migrated(current):
                    self.log("Recreated desktop shortcut with the Classic Priest icon.")
        except Exception as exc:
            self.log("Shortcut icon refresh failed: " + str(exc))

    def build(self):
        frame = ttk.Frame(self.root, padding=(17, 13))
        frame.pack(fill="both", expand=True)
        self.main_frame = frame

        brand = ttk.Frame(frame)
        brand.pack(fill="x", pady=(0, 11))
        IconGlyph(brand, "halo", size=54).pack(side="left", padx=(1, 11))
        ttk.Separator(brand, orient="vertical").pack(side="left", fill="y", padx=(0, 13), pady=5)
        ttk.Label(brand, text="PriestBot", style="Header.TLabel").pack(side="left")
        ttk.Label(brand, text="     Attended Farmer   |   v0.38.2",
                  style="Tagline.TLabel").pack(side="left", pady=(10, 0))
        self.runtime_badge = StatusPill(brand, self.runtime_badge_text)
        self.runtime_badge.pack(side="right", pady=(4, 0))

        # Emergency stop and dry-run arming stay above every notebook page.
        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=(0, 7))
        RoundedButton(actions, text="Start / Pause (F8)", variant="accent", icon="play",
                      width=208, command=self.toggle).pack(side="left", padx=(0, 8))
        RoundedButton(actions, text="EMERGENCY STOP (F9)", variant="danger", icon="stop",
                      width=242, command=self.panic).pack(side="left", padx=(0, 8))
        RoundedButton(actions, text="Verify addon (F6)", width=184, icon="verify",
                      command=self.verify_addon).pack(side="left", padx=(0, 8))
        RoundedButton(actions, text="Export diagnostic ZIP", width=220, icon="download",
                      command=self.export_diagnostics).pack(side="left")

        safety = ttk.Frame(frame)
        safety.pack(fill="x", pady=(0, 10))
        self.live_switch = LiveSwitch(safety, variable=self.live,
                                      command=self.store_flags)
        self.live_switch.pack(side="left", padx=(0, 10))
        safety_label = ttk.Label(safety, text="Enable REAL key presses (OFF every launch; verify dry-run first)")
        safety_label.pack(side="left")
        safety_label.bind("<Button-1>", lambda event: self.live_switch._toggle(event))
        ttk.Label(safety, textvariable=self.input_badge_text,
                  style="Warning.TLabel").pack(side="right", padx=(0, 5))

        metrics = ttk.Frame(frame)
        metrics.pack(fill="x", pady=(0, 9))
        for column, (key, label, bar_style) in enumerate((
            ("hp", "Health", "Health.Horizontal.TProgressbar"),
            ("mana", "Mana", "Mana.Horizontal.TProgressbar"),
            ("target", "Target", "Target.Horizontal.TProgressbar"),
        )):
            metrics.columnconfigure(column, weight=1, uniform="metrics")
            widget = MetricCard(metrics, label, bar_style)
            widget.frame.grid(row=0, column=column, sticky="ew",
                              padx=(0 if column == 0 else 5, 0 if column == 2 else 5))
            self.metric_cards[key] = widget

        telemetry = RoundedPanel(frame, padding=(13, 8))
        telemetry.pack(fill="x", pady=(0, 10))
        ttk.Label(telemetry.content, textvariable=self.decision_text,
                  style="Decision.TLabel").pack(anchor="w")
        ttk.Label(telemetry.content, textvariable=self.state_text,
                  style="PanelMuted.TLabel", wraplength=1070).pack(anchor="w", pady=(1, 4))
        for variable in (self.aura_text, self.target_text, self.mob_text):
            ttk.Label(telemetry.content, textvariable=variable, style="PanelMuted.TLabel",
                      wraplength=1070).pack(anchor="w", pady=(1, 0))

        tabs = ModernNotebook(frame)
        tabs.pack(fill="both", expand=True, pady=(0, 8))
        farm_page, loot_page, record_page, setup_page = [
            ScrollPage(tabs) for _ in range(4)
        ]
        farm, looting, record, setup = [
            page.content for page in (farm_page, loot_page, record_page, setup_page)
        ]
        for page, name in (
            (farm_page, "Farm"), (loot_page, "Looting"),
            (record_page, "Record & Review"), (setup_page, "Setup & Tools"),
        ):
            tabs.add(page, text=name)
        ttk.Label(looting,text="Selective item looting — OFF until enabled and applied",
                  font=("Segoe UI",11,"bold")).pack(anchor="w",pady=(2,6))
        GoldCheck(looting,text="Enable quality-based filtering (applies to manual and automated corpse looting)",
                  variable=self.loot_filter,command=self.store_flags).pack(anchor="w",pady=3)
        quality_panel = RoundedSection(looting, title="Keep these item qualities", icon="target")
        quality_panel.pack(fill="x",pady=6)
        quality_frame = quality_panel.body
        from .loot_policy import QUALITY_NAMES
        for index,name in enumerate(QUALITY_NAMES):
            GoldCheck(quality_frame,text=("Gray / Poor", "White / Common", "Green / Uncommon",
                                          "Blue / Rare", "Purple / Epic", "Orange / Legendary")[index],
                      variable=self.loot_qualities[str(index)],command=self.store_flags,
                      on_panel=True).grid(
                                row=index//3,column=index%3,sticky="w",padx=(0,26),pady=3)
        GoldCheck(looting,text="Always collect money",variable=self.loot_money,
                  command=self.store_flags).pack(anchor="w",pady=2)
        GoldCheck(looting,text="Always collect marked quest items",variable=self.loot_quest,
                  command=self.store_flags).pack(anchor="w",pady=2)
        whitelist_panel = RoundedSection(looting, title="Always loot: names, IDs, substrings or patterns", icon="document")
        whitelist_panel.pack(fill="x",pady=(6,2))
        whitelist_frame = whitelist_panel.body
        ttk.Label(whitelist_frame,style="PanelMuted.TLabel",justify="left",wraplength=820,text=
                  "One rule per line: Felcloth (exact), item:12345 (ID), contains:bag (any name containing bag, "
                  "case-insensitive), or pattern:^Greater (Lua pattern, case-sensitive; NOT Python regex). "
                  "Curated white-drop preset included; Green+ quality rules still apply.").pack(anchor="w")
        self.loot_whitelist_box=tk.Text(whitelist_frame,height=6,width=68,wrap="none")
        style_text(self.loot_whitelist_box)
        self.loot_whitelist_box.pack(fill="x",pady=(4,2))
        if hasattr(self.loot_whitelist_box,'insert'):
            self.loot_whitelist_box.insert('1.0','\n'.join(getattr(getattr(self,'cfg',None),'loot_whitelist',[])))
        self.loot_whitelist_box.bind('<FocusOut>',lambda _: self.store_flags())
        RoundedButton(whitelist_frame,text="Add recommended white-drop items", icon="check",
                      width=295, height=37, background=COLORS["panel"],
                      command=self.add_recommended_white_drops).pack(anchor="w",pady=(2,0))
        RoundedButton(looting,text="Apply selected loot rules to WoW addon (then /reload)",
                      icon="download", variant="accent", width=445,
                      command=self.apply_loot_rules).pack(anchor="w",pady=(9,4))
        ttk.Label(looting,wraplength=840,justify="left",text=
                  "First disable WoW's built-in Auto Loot in Interface settings. After applying, type /reload in WoW. "
                  "Checkboxes and whitelist edits save your profile, but the addon updates only after Apply and /reload. "
                  "The Farm tab's Auto-loot checkbox controls automatic retargeting and interaction with in-range corpses; "
                  "this filter also works for manually opened loot windows. Unknown loot, full bags and addon/API failures stop farming. "
                  "Shift-looting may bypass filters; use ordinary interact for selective mode.").pack(anchor="w",pady=(6,2))
        updates_panel = RoundedSection(setup, title="Installation & updates", icon="gear")
        updates_panel.pack(fill="x", pady=(4, 5))
        updates = updates_panel.body
        for label, callback in (
            ("Update from ZIP...", self.update_from_zip),
            ("Install / repair PriestBridge", self.reinstall_addon),
        ):
            ttk.Button(updates, text=label, command=callback).pack(side="left", padx=(0, 6))
        self._command_menu(updates,"More maintenance ▾",(
            ("Manual calibration (F7)",self.capture),
            ("Change WoW AddOns folder",self.change_addon_folder),
            ("Recreate desktop shortcut",self.recreate_shortcut),
            ("Show config.json",self.show_config),
        )).pack(side="left",padx=(0,6))
        alerts_panel = RoundedSection(setup, title="Discord death alerts", icon="target")
        alerts_panel.pack(fill="x", pady=(5, 5))
        alerts = alerts_panel.body
        GoldCheck(alerts, text="Notify my phone when a player death is confirmed",
                  variable=self.discord_death_alerts, command=self.store_flags,
                  on_panel=True).pack(anchor="w", pady=(0, 6))
        discord_row = ttk.Frame(alerts, style="Surface.TFrame")
        discord_row.pack(fill="x")
        ttk.Label(discord_row, text="Webhook URL:", style="Panel.TLabel").pack(
            side="left", padx=(0, 8))
        self.discord_webhook_entry = ttk.Entry(
            discord_row, textvariable=self.discord_webhook_url, show="•", width=62)
        self.discord_webhook_entry.pack(side="left", fill="x", expand=True)
        self.discord_webhook_entry.bind('<FocusOut>', lambda _: self.store_flags())
        ttk.Button(discord_row, text="Send test alert",
                   command=self.test_discord_alert).pack(side="left", padx=(8, 0))
        ttk.Label(alerts, text="Create a private Discord channel → Edit Channel → Integrations → "
                  "Webhooks → New Webhook → Copy Webhook URL. Keep this URL private; "
                  "it's stored in your local config.json. Enable mobile notifications "
                  "for that channel. The bot stops on confirmed death even if alerts are off.",
                  wraplength=830, style="PanelMuted.TLabel").pack(anchor="w", pady=(7, 0))
        learn_panel = RoundedSection(record, title="Demonstration capture", icon="document")
        learn_panel.pack(fill="x", pady=(5, 5))
        learn_row = learn_panel.body
        for i, (label, value) in enumerate((("Record game telemetry/screenshots", self.learn_record),
                                            ("Record manual movement corrections", self.learn_corrections),
                                            ("Record mouse clicks, drags and wheel", self.learn_mouse),
                                            ("Record all game-focused gameplay keys", self.learn_all_keys),
                                            ("Auto-train candidates after sessions", self.learn_auto))):
            GoldCheck(learn_row, text=label, variable=value, command=self.store_flags,
                      on_panel=True).grid(
                row=i // 2, column=i % 2, sticky="w", padx=(0, 12), pady=2)
        learn_buttons = ttk.Frame(record)
        learn_buttons.pack(fill="x", pady=(3, 8), before=learn_row)
        ttk.Button(learn_buttons,text="Start / Stop demonstration",
                   command=self.toggle_demonstration).pack(side="left",padx=(0,8))
        ttk.Button(learn_buttons,text="Pause / Resume input logging",
                   command=self.pause_demo_input).pack(side="left",padx=(0,8))
        self._command_menu(learn_buttons,"Review data ▾",(
            ("Farming: targets, spells and loot",self.view_farming),
            ("Action semantics / bindings",self.view_semantics),
            ("Evaluation dashboard",self.view_evaluation),
            ("Data coverage",self.view_coverage),
            ("Vision evaluation / coverage",self.view_vision),
            ("Open learning-data folder",self.open_learning_data),
        )).pack(side="left")
        vision_buttons=ttk.Frame(record); vision_buttons.pack(fill="x",pady=(0,4))
        self._command_menu(vision_buttons,"Training tools ▾",(
            ("Demonstration keys",self.configure_demo_keys),
            ("Train candidate now",self.train_now),
            ("Train temporal vision",self.train_temporal),
            ("Approve advisory (read-only)",self.approve_advisory),
        )).pack(side="left",padx=(0,8))
        ttk.Label(vision_buttons,text="Training models are advisory-only; GPU optional.").pack(side="left")
        farm_grid = ttk.Frame(farm)
        farm_grid.pack(fill="both", expand=True, pady=(2, 6))
        farm_grid.columnconfigure(0, weight=2)
        farm_grid.columnconfigure(1, weight=1)
        rotation_panel = RoundedSection(farm_grid, title="Combat Rotation", icon="sun")
        rotation = rotation_panel.body
        rotation_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        rotation.columnconfigure(0, weight=1)
        rotation.columnconfigure(1, weight=1)
        rotation_flags = (
            ("Power Word: Shield", self.shield),
            ("Shadow Word: Pain", self.pain),
            ("Heal / Lesser Heal", self.heal),
            *((("Psychic Scream (2+ nearby mobs; experimental)", self.psychic_scream),)
              if hasattr(self, "psychic_scream") else ()),
            ("Renew between pulls", self.renew),
            ("Power Word: Fortitude", self.fortitude),
            ("Inner Fire", self.inner_fire),
            ("Drink between pulls", self.drink),
            *((("Auto-loot in-range corpses", self.autoloot),)
              if hasattr(self, "autoloot") else ()),
            *((("Maintain Well Fed", self.well_fed),)
              if hasattr(self, "well_fed") else ()),
        )
        for index, (label, var) in enumerate(rotation_flags):
            GoldCheck(rotation, text=label, variable=var,
                      command=self.store_flags, on_panel=True).grid(
                row=index // 2, column=index % 2, sticky="w",
                padx=(0, 12), pady=3)
        options = ttk.Frame(rotation, style="Surface.TFrame")
        options.grid(row=(len(rotation_flags) + 1) // 2, column=0, columnspan=2,
                     sticky="ew", pady=(14, 0))
        ttk.Label(options, text="Main damage spell:", style="Panel.TLabel").pack(
            side="left", padx=(0, 8))
        mode = ttk.Combobox(options, textvariable=self.damage_mode,
                            values=["smite", "wand", "mind_blast_wand", "melee"],
                            state="readonly", width=17)
        mode.pack(side="left")
        mode.bind("<<ComboboxSelected>>", lambda _: self.store_flags())
        RoundedButton(options, text="Spell key bindings", icon="keyboard", width=220,
                      height=37, background=COLORS["panel"],
                      command=self.configure_keys).pack(side="left", padx=(12, 0))

        preferences = ttk.Frame(farm_grid)
        preferences.grid(row=0, column=1, sticky="nsew")
        preferences_panel = RoundedSection(preferences, title="Farming Preferences", icon="gear")
        preferences_panel.pack(fill="x")
        farm_preferences = preferences_panel.body
        for label, variable in (
            *((("Stop Wand before Heal (/stopcasting)", self.stop_wand_before_heal),)
              if hasattr(self, "stop_wand_before_heal") else ()),
            *((('Early Shield (NOT Heal) when 2+ mobs engage', self.multi_mob_defense),)
              if hasattr(self, 'multi_mob_defense') else ()),
            *((('Experimental short kiting on recorded trail (Q/E strafe)', self.defensive_kiting),)
              if hasattr(self, 'defensive_kiting') else ()),
            ("Melee when out of mana", self.melee_oom),
            ("Track fleeing mobs (bounded turns)", self.stationary_tracking),
        ):
            GoldCheck(farm_preferences, text=label, variable=variable,
                      command=self.store_flags, on_panel=True).pack(anchor="w", pady=2)
        input_row = ttk.Frame(farm_preferences, style="Surface.TFrame")
        input_row.pack(fill="x", pady=(13, 0))
        ttk.Label(input_row, text="Input method:", style="Panel.TLabel").pack(
            side="left", padx=(0, 8))
        input_combo = ttk.Combobox(input_row, textvariable=self.input_mode,
                                   values=["foreground", "background"],
                                   state="readonly", width=14)
        input_combo.pack(side="left")
        input_combo.bind("<<ComboboxSelected>>", lambda _: self.store_flags())
        ttk.Label(farm_preferences, text="Background input is experimental; WoW must remain visible.",
                  style="PanelMuted.TLabel", wraplength=280).pack(
            anchor="w", pady=(9, 0))
        session_panel = RoundedSection(preferences, title="Session", icon="session")
        session_panel.pack(fill="x", pady=(10, 0))
        session = session_panel.body
        ttk.Label(session, textvariable=self.calibration_text, style="PanelMuted.TLabel",
                  wraplength=280).pack(anchor="w")
        GoldCheck(setup, text="Experimental approach: steer until opening spell is in range (foreground only)",
                  variable=self.movement, command=self.store_flags).pack(anchor="w", pady=4)
        GoldCheck(setup, text="Require selected nameplate vision for turning + walking (opt-in; no blind W)",
                  variable=self.vision_approach, command=self.store_flags).pack(anchor="w", pady=3)
        if getattr(self, 'continuous_approach', None) is not None:
            GoldCheck(setup, text="Continuous forward approach until opening spell is in range (live ~200ms safety checks)",
                      variable=self.continuous_approach, command=self.store_flags).pack(anchor="w", pady=3)
        GoldCheck(setup, text="Scan nearby mobs: survey sectors + Tab when searching (foreground only)",
                  variable=self.sector_search, command=self.store_flags).pack(anchor="w", pady=3)
        GoldCheck(setup, text="Camera-only survey: left-mouse drag, character stationary (recommended)",
                  variable=self.camera_search, command=self.store_flags).pack(anchor="w", pady=3)
        if getattr(self, 'mouse_forward', None) is not None:
            GoldCheck(setup, text="Vision approach: both mouse buttons face camera and walk (instead of W)",
                      variable=self.mouse_forward, command=self.store_flags).pack(anchor="w", pady=3)
        if getattr(self, "skip_tapped", None) is not None:
            GoldCheck(setup, text="Skip mobs tagged by others (enable after /pb tap validates)",
                      variable=self.skip_tapped, command=self.store_flags).pack(anchor="w", pady=3)
        if getattr(self, "patrol_enabled", None) is not None:
            patrol_panel=RoundedSection(setup, title="Recorded A ⇄ B patrol — OFF by default", icon="target")
            patrol_panel.pack(fill="x", pady=(7,4))
            patrol_group=patrol_panel.body
            GoldCheck(patrol_group,
                      text="Enable patrol after camera/Tab scan (requires validated outdoor pose and safe route)",
                      variable=self.patrol_enabled, command=self.store_flags,
                      on_panel=True).pack(anchor="w")
            stride_row = ttk.Frame(patrol_group, style="Surface.TFrame")
            stride_row.pack(fill="x", pady=(5, 4))
            ttk.Label(stride_row, text="Travel before each 360° mob search:",
                      style="Panel.TLabel").pack(side="left", padx=(0, 8))
            stride_entry = ttk.Entry(stride_row, textvariable=self.patrol_stride, width=8)
            stride_entry.pack(side="left")
            stride_entry.bind('<FocusOut>', lambda _: self.store_flags())
            stride_entry.bind('<Return>', lambda _: self.store_flags())
            ttk.Label(stride_row, text="yards (any positive number, e.g. 12.5)",
                      style="PanelMuted.TLabel").pack(side="left", padx=(8, 0))
            GoldCheck(patrol_group, text='Search for mobs with Tab while walking (keep W held)',
                      variable=self.patrol_moving_scan, command=self.store_flags,
                      on_panel=True).pack(anchor='w', pady=(3, 2))
            moving_row = ttk.Frame(patrol_group, style='Surface.TFrame')
            moving_row.pack(fill='x', pady=(2, 5))
            ttk.Label(moving_row, text='Moving Tab interval:',
                      style='Panel.TLabel').pack(side='left', padx=(0, 8))
            scan_entry = ttk.Entry(moving_row, textvariable=self.patrol_moving_scan_interval, width=8)
            scan_entry.pack(side='left')
            scan_entry.bind('<FocusOut>', lambda _: self.store_flags())
            scan_entry.bind('<Return>', lambda _: self.store_flags())
            ttk.Label(moving_row, text='seconds (0.5 to 5; default 0.75)',
                      style='PanelMuted.TLabel').pack(side='left', padx=(8, 0))
            ttk.Label(patrol_group, textvariable=self.patrol_text, wraplength=840).pack(anchor="w")
            patrol_buttons=ttk.Frame(patrol_group); patrol_buttons.pack(fill="x", pady=3)
            ttk.Button(patrol_buttons,text="Set Start & record walk (F10 in WoW)",
                       command=self.record_patrol_waypoint).pack(side="left",padx=3)
            ttk.Button(patrol_buttons,text="Set End & save route (F11 in WoW)",
                       command=self.complete_patrol_loop).pack(side="left",padx=3)
            ttk.Button(patrol_buttons,text="Clear patrol route",
                       command=self.clear_patrol_route).pack(side="left",padx=3)
            ttk.Label(patrol_group, text="Walk once from Start to End while facing along your path. "
                      "The bot records intermediate points, walks continuously while Tab-scanning, "
                      "stops for a 360° survey at your yardage interval, then continues A ⇄ B. "
                      "Include a gentle bend for heading calibration. Same map; no obstacle detection.",
                      wraplength=840).pack(anchor="w")
        source_row = ttk.Frame(setup); source_row.pack(fill="x", pady=(8, 4))
        ttk.Label(source_row, text="Telemetry source:").pack(side="left", padx=(0, 8))
        source = ttk.Combobox(source_row, textvariable=self.telemetry_source,
                              values=["manual", "addon"], state="readonly", width=12)
        source.pack(side="left")
        source.bind("<<ComboboxSelected>>", lambda _: self.store_flags())
        ttk.Label(source_row, text="addon = fixed screen telemetry; keep game visible").pack(side="left", padx=(10, 0))
        ttk.Button(setup,text="Test background Tab (5s)",command=self.test_background_tab).pack(anchor="w",pady=(3,7))
        row2=ttk.Frame(setup);row2.pack(fill="x",pady=8)
        ttk.Label(row2,text="Allowed game .exe names:").pack(side="left")
        ttk.Entry(row2,textvariable=self.processes,width=65).pack(side="left",padx=7,fill="x",expand=True)
        ttk.Button(row2,text="Save",command=self.store_flags).pack(side="left")
        ttk.Label(setup,textvariable=self.calibration_text,wraplength=850).pack(anchor="w",pady=5)
        activity_panel = RoundedPanel(frame, padding=(11, 8))
        activity = activity_panel.content
        activity_panel.pack(fill="x", pady=(0, 5))
        activity_header = ttk.Frame(activity, style="Surface.TFrame")
        activity_header.pack(fill="x", pady=(0, 6))
        IconGlyph(activity_header, "document", size=25,
                  on_panel=True).pack(side="left", padx=(0, 8))
        ttk.Label(activity_header, text="Activity Log",
                  style="Title.TLabel").pack(side="left")
        RoundedButton(activity_header, text="Clear log", command=self.clear_log,
                      width=94, height=30, background=COLORS["panel"]).pack(side="right")
        activity_body = ttk.Frame(activity, style="Surface.TFrame")
        activity_body.pack(fill="x")
        self.log_area=tk.Text(activity_body,height=6,width=100,state="disabled",
                              font=("Consolas",9),wrap="word")
        style_text(self.log_area)
        self.log_area.pack(side="left",fill="x",expand=True)
        log_scroll = ttk.Scrollbar(activity_body, orient="vertical",
                                    command=self.log_area.yview)
        log_scroll.pack(side="right",fill="y")
        self.log_area.configure(yscrollcommand=log_scroll.set)
        ttk.Label(frame, text="F6 Verify   ·   F7 Calibrate   ·   F8 Start/Pause   ·   F9 Emergency Stop",
                  style="Footer.TLabel", anchor="center").pack(fill="x")
        self.log("DRY RUN starts ON; no keys are sent until you explicitly enable real input.")
        self.log("Farm: rotation, spell keys, stationary tracking. Record & Review: demonstrations and learning.")
        self.log("Setup & Tools: addon installation, calibration, maintenance, advanced movement.")
        self.log("F6 verifies PriestBridge. Export diagnostic ZIP to share test results in PriestBot Chat 2.")
        self.log("Healing: casted Heal ≤60% (pushback-protected); optional Renew <80% between pulls.")
        self.log("GCD: verify /pb gcd; optional Stop Wand key must be bound to /stopcasting before enabling.")
        self.log("Optional Fortitude and Inner Fire refresh between pulls; verify their spell key bindings first.")
        self.log("Stationary target tracking is opt-in. No blind pursuit of fleeing mobs.")
        self.log("Learning models remain advisory-only; no model controls game inputs.")

    def clear_log(self):
        """Clear only the onscreen log; persistent diagnostics are untouched."""
        if self.log_area is not None:
            self.log_area.configure(state="normal")
            self.log_area.delete("1.0", "end")
            self.log_area.configure(state="disabled")

    def _install_ui_reactivity(self):
        """Subscribe the presentation to existing read-only runtime values."""
        self.values_text.trace_add("write", self._refresh_metric_cards)
        self.live.trace_add("write", self._refresh_mode_badge)
        self.state_text.trace_add("write", self._refresh_runtime_badge)
        self._refresh_metric_cards()
        self._refresh_mode_badge()
        self._refresh_runtime_badge()

    def _refresh_metric_cards(self, *_args):
        raw = self.values_text.get()
        for key, label in (("hp", "HP"), ("mana", "Mana"), ("target", "Target")):
            match = re.search(r"\b" + label + r"\s*:?\s*(\d{1,3})(?:\.\d+)?%", raw, re.I)
            card = self.metric_cards.get(key)
            if card is not None:
                card.update(int(match.group(1)) if match else None)

    def _refresh_mode_badge(self, *_args):
        active = bool(self.live.get())
        self.input_badge_text.set("LIVE INPUT ARMED" if active else "DRY RUN")

    def _refresh_runtime_badge(self, *_args):
        status = self.state_text.get().upper()
        if "PANIC" in status or "STOPPED" in status or "ERROR" in status:
            text, style = "STOPPED", "Danger.TLabel"
        elif "PAUSED" in status or "UNCONFIRMED" in status:
            text, style = "PAUSED", "Warning.TLabel"
        elif self.running:
            text, style = "RUNNING", "Ready.TLabel"
        else:
            text, style = "READY", "Ready.TLabel"
        self.runtime_badge_text.set(text)
        if hasattr(self, "runtime_badge"):
            if hasattr(self.runtime_badge, "update_style"):
                self.runtime_badge.update_style(style)
            else:
                self.runtime_badge.configure(style=style)

    @staticmethod
    def _command_menu(parent, label, actions):
        """Keep infrequent tools accessible without cluttering the main view."""
        button = ttk.Menubutton(parent, text=label)
        menu = tk.Menu(button, tearoff=False)
        for title, callback in actions:
            menu.add_command(label=title, command=callback)
        button.configure(menu=menu)
        return button

    def _is_permanent_install(self):
        from .install_core import installed_dir, SETTINGS_FILENAME
        root_dir = Path(__file__).resolve().parents[1]
        return root_dir.resolve() == installed_dir().resolve() and (root_dir / SETTINGS_FILENAME).is_file()

    def show_last_update_status(self):
        from .install_core import STATUS_FILENAME
        path = Path(__file__).resolve().parents[1] / STATUS_FILENAME
        if path.is_file():
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
                self.log(report.get("message", "Update finished"))
                self.state_text.set(report.get("message", "Update finished"))
                path.unlink(missing_ok=True)
            except Exception as exc:
                self.log("Update status could not be read: " + str(exc))

    def update_from_zip(self):
        if self.running:
            messagebox.showwarning("Pause first", "Pause and let the worker stop before updating.", parent=self.root)
            return
        if not self._is_permanent_install():
            messagebox.showinfo("First install required",
                "Install PriestBot with install_windows.bat once, then use ZIP updates. "
                "Later updates will work from this button.", parent=self.root)
            return
        path = filedialog.askopenfilename(title="Choose a PriestBot update ZIP",
                        filetypes=[("PriestBot ZIP releases", "*.zip")], parent=self.root)
        if not path:
            return
        from .install_core import inspect_zip
        try:
            version, _ = inspect_zip(Path(path))
        except Exception as exc:
            messagebox.showerror("Invalid release", f"The selected ZIP cannot be installed:\n{exc}", parent=self.root)
            return
        if not messagebox.askyesno("Update PriestBot",
            f"Install PriestBot v{version} from this local ZIP?\n\n"
            "Your config.json, spell keys, virtual environment and desktop shortcut will be retained. "
            "The game addon will also be updated (Windows may request administrator approval).\n\n"
            "The bot will close and reopen after the update.", parent=self.root):
            return
        self.cfg.save()
        from .install_core import installed_dir
        import subprocess
        args = [sys.executable, str(installed_dir() / "updater_runner.py"),
                "--zip", path, "--install-dir", str(installed_dir()),
                "--parent-pid", str(os.getpid())]
        try:
            subprocess.Popen(args, cwd=str(installed_dir()),
                  creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        except Exception as exc:
            messagebox.showerror("Cannot start update", str(exc), parent=self.root)
            return
        self.log(f"Starting upgrade to v{version}; closing bot...")
        self.close()

    def reinstall_addon(self):
        if self.running:
            messagebox.showwarning("Pause first", "Pause the bot before replacing its WoW addon.", parent=self.root)
            return
        if not self._is_permanent_install():
            messagebox.showinfo("Install PriestBot", "Run install_windows.bat first.", parent=self.root)
            return
        from .install_core import installed_dir, load_settings
        root_dir = installed_dir()
        addons_dir = load_settings(root_dir)["addons_dir"]
        if not messagebox.askyesno("Install PriestBridge",
            f"Install/repair PriestBridge in:\n{addons_dir}\n\n"
            "Windows may request administrator approval. Afterwards, type /reload in WoW.", parent=self.root):
            return
        self.state_text.set("Installing PriestBridge (approve UAC if Windows asks)...")
        def worker():
            from .install_core import install_addon_for_user
            try:
                success = install_addon_for_user(root_dir)
                self.events.put(("addon_done", (success, None)))
            except Exception as exc:
                self.events.put(("addon_done", (False, str(exc))))
        threading.Thread(target=worker, daemon=True).start()

    def apply_loot_rules(self):
        """User-triggered config sync; never edits WoW's live addon memory."""
        if self.running:
            messagebox.showwarning('Pause first', 'Pause PriestBot before applying loot settings.', parent=self.root)
            return
        if self.store_flags() is False:
            return
        if not self._is_permanent_install():
            messagebox.showinfo('Install PriestBot', 'Install PriestBot first; then apply the loot policy.',
                                parent=self.root)
            return
        from .install_core import installed_dir, load_settings
        root_dir=installed_dir()
        addons_dir=load_settings(root_dir)['addons_dir']
        if not messagebox.askyesno('Apply loot rules',
                'Copy your selected quality filters and item whitelist to PriestBridge in:\n'+str(addons_dir)+
                '\n\nWoW Auto Loot must be OFF. You must /reload in WoW after the copy.\n'
                'Windows may request administrator approval. Apply now?', parent=self.root):
            return
        self.state_text.set('Applying selective-loot rules (approve UAC if asked)...')
        def worker():
            try:
                from .install_core import install_addon_for_user
                success=install_addon_for_user(root_dir)
                self.events.put(('addon_done',(success,None)))
            except Exception as exc:
                self.events.put(('addon_done',(False,str(exc))))
        threading.Thread(target=worker,daemon=True).start()

    def add_recommended_white_drops(self):
        """Restore curated entries without deleting any user's custom items."""
        if self.running:
            messagebox.showwarning('Pause first', 'Pause PriestBot before changing loot rules.', parent=self.root)
            return
        from .loot_policy import RECOMMENDED_WHITE_DROPS, normalize_whitelist
        try:
            current = normalize_whitelist(self.loot_whitelist_box.get('1.0','end-1c'))
            combined = normalize_whitelist(current + list(RECOMMENDED_WHITE_DROPS))
        except ValueError as exc:
            messagebox.showerror('Invalid loot whitelist',str(exc),parent=self.root)
            return
        self.loot_whitelist_box.delete('1.0','end')
        self.loot_whitelist_box.insert('1.0','\n'.join(combined))
        self.store_flags()
        self.log('Recommended white-drop whitelist added. Apply loot rules and /reload before farming.')

    def change_addon_folder(self):
        if self.running:
            messagebox.showwarning("Pause first", "Pause before changing installation settings.", parent=self.root)
            return
        if not self._is_permanent_install():
            messagebox.showinfo("Install PriestBot", "Run install_windows.bat first.", parent=self.root)
            return
        from .install_core import installed_dir, load_settings, save_settings
        root_dir = installed_dir()
        settings = load_settings(root_dir)
        chosen = filedialog.askdirectory(title="Choose WoW Interface/AddOns folder",
                   initialdir=settings["addons_dir"] if Path(settings["addons_dir"]).is_dir() else None,
                   parent=self.root)
        if not chosen:
            return
        if Path(chosen).name.lower() != "addons":
            if not messagebox.askyesno("Unexpected folder",
                    f"The selected folder isn't named AddOns:\n{chosen}\nUse it anyway?", parent=self.root):
                return
        settings["addons_dir"] = chosen
        settings["addon_pending"] = True
        save_settings(root_dir, settings)
        self.log("WoW addon folder saved: " + chosen)
        self.log("Click Install / repair PriestBridge to copy into the new folder.")

    def recreate_shortcut(self):
        if not self._is_permanent_install():
            messagebox.showinfo("Install PriestBot", "Run install_windows.bat first.", parent=self.root)
            return
        from .install_core import create_desktop_shortcut, installed_dir
        try:
            create_desktop_shortcut(installed_dir())
            self.log("Desktop shortcut created/repaired.")
        except Exception as exc:
            messagebox.showerror("Shortcut failed", str(exc), parent=self.root)

    def calibration_summary(self):
        return "ready" if all([self.cfg.player_health,self.cfg.player_mana,self.cfg.target_health]) else "not yet set"

    def configure_keys(self):
        if self.running:
            messagebox.showwarning("Pause first", "Pause the bot before changing spell keys.", parent=self.root)
            return
        window = tk.Toplevel(self.root)
        window.title("Spell and action key bindings")
        window.geometry("550x850")
        window.transient(self.root)
        window.grab_set()
        outer = ttk.Frame(window, padding=15)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Match these keys to your WoW action bar", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(outer, text="Enter a key such as 3, e, or shift+e (also ctrl+1, alt+q, ctrl+shift+r). F6/F7/F8/F9 are reserved.",
                  wraplength=490).pack(anchor="w", pady=(3, 12))
        vars = {}
        grid = ttk.Frame(outer)
        grid.pack(fill="x")
        for idx, (action, label) in enumerate(ACTION_LABELS.items()):
            ttk.Label(grid, text=label, width=25).grid(row=idx, column=0, sticky="w", pady=4)
            var = tk.StringVar(value=self.cfg.keys.get(action, ""))
            vars[action] = var
            ttk.Entry(grid, textvariable=var, width=14).grid(row=idx, column=1, sticky="w", padx=(10, 0), pady=4)
        ttk.Label(outer, text="Safety: Clear target MUST use a /cleartarget macro on its own bound action-bar key (suggested Shift+F12). Do NOT bind Escape; it can open the WoW menu. Bind Shield/Heal to self-cast macros; Stop Wand to /stopcasting.",
                  wraplength=490).pack(anchor="w", pady=(14, 5))
        bottom = ttk.Frame(outer)
        bottom.pack(fill="x", side="bottom", pady=(10, 0))

        def save_bindings():
            try:
                normalized = validate_bindings({action: var.get() for action, var in vars.items()})
            except ValueError as exc:
                messagebox.showerror("Fix key bindings", str(exc), parent=window)
                return
            self.cfg.keys = normalized
            self.cfg.save()
            self.log("Spell/action bindings saved: " + ", ".join(f"{k}={v}" for k, v in normalized.items()))
            window.grab_release()
            window.destroy()

        def reset():
            defaults = Config().keys
            for action, var in vars.items():
                var.set(defaults[action])

        ttk.Button(bottom, text="Cancel", command=window.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="Save key bindings", command=save_bindings).pack(side="right")
        ttk.Button(bottom, text="Reset defaults", command=reset).pack(side="left")
        window.bind("<Return>", lambda _: save_bindings())

    def _patrol_summary(self):
        route = getattr(self.cfg, 'patrol_route', {})
        count = len(route.get('points', [])) if isinstance(route, dict) else 0
        recording = len(getattr(self, 'patrol_record_points', []))
        if getattr(self, 'patrol_record_active', False):
            return f'Recording Start → End: {recording} trail samples. Walk to End, then F11.'
        return (f'Saved A ⇄ B route: {count} samples — '
                f'{"PATROL ENABLED" if self.cfg.enable_patrol else "PATROL OFF (enable checkbox above)"}'
                if count and route.get('mode') == 'ping_pong'
                else ('Saved legacy loop: '+str(count)+' waypoints' if count else
                      'No route; stand at Start and press F10, then walk to End and press F11.'))

    def _patrol_snapshot(self):
        # Pose is decoded exclusively from the addon, not estimated from W time.
        # Hotkeys work while WoW is focused; UI buttons may be used when the
        # visible game remains on-screen after the player stops moving.
        from .bridge import monitor_bridge
        from .patrol import from_observation
        from mss import mss
        with mss() as sct:
            pose = from_observation(monitor_bridge(sct).observation)
        if pose is None:
            raise ValueError('World position unavailable. Check /pb patrolpos and /reload first.')
        return pose

    def record_patrol_waypoint(self):
        if self.running:
            self.log('PATROL: pause the worker before recording your path.')
            return
        if self.patrol_record_active:
            self.log('PATROL: already recording; walk to End and press F11.')
            return
        from .patrol import append_trail_sample
        try:
            pose=self._patrol_snapshot()
            self.patrol_record_points=append_trail_sample([],pose)
            self.patrol_record_error=None
            self.patrol_record_stop.clear()
            self.patrol_record_active=True
            self.patrol_record_thread=threading.Thread(target=self._capture_patrol_trail,daemon=True)
            self.patrol_record_thread.start()
            self.patrol_text.set(self._patrol_summary())
            self.log(f'PATROL: Start recorded at x={pose.x:.1f}, y={pose.y:.1f}, '
                     f'map={pose.map_id}; walking trail recording is ON.')
        except Exception as exc:
            self.log('PATROL start rejected: '+str(exc))

    def _capture_patrol_trail(self):
        """Read-only telemetry capture while user walks; never sends game keys."""
        from .bridge import monitor_bridge
        from .patrol import append_trail_sample, from_observation
        from mss import mss
        last_tick = None
        last_fresh_at = time.monotonic()
        last_progress_reported = 0
        try:
            with mss() as sct:
                while not self.patrol_record_stop.wait(.32):
                    pose=from_observation(monitor_bridge(sct).observation)
                    if pose is None:
                        raise ValueError('Position telemetry unavailable while walking')
                    if pose.tick != last_tick:
                        last_tick,last_fresh_at=pose.tick,time.monotonic()
                    elif time.monotonic()-last_fresh_at > 1.6:
                        raise ValueError('Position telemetry stopped updating')
                    with self.patrol_record_lock:
                        append_trail_sample(self.patrol_record_points,pose)
                        count=len(self.patrol_record_points)
                    if count >= last_progress_reported + 10:
                        last_progress_reported = count
                        self.events.put(('patrol_progress',count))
        except Exception as exc:
            self.patrol_record_error=str(exc)
            self.patrol_record_stop.set()
            self.events.put(('patrol_capture_failed',str(exc)))

    def complete_patrol_loop(self):
        if self.running:
            self.log('PATROL: pause worker before setting End.')
            return
        if not self.patrol_record_active:
            self.log('PATROL: set Start with F10 first.')
            return
        self.patrol_record_stop.set()
        if self.patrol_record_thread is not None:
            self.patrol_record_thread.join(timeout=1.5)
            if self.patrol_record_thread.is_alive():
                self.log('PATROL: recorder has not stopped; try End again.')
                return
        from .patrol import finish_two_point_route
        try:
            if self.patrol_record_error:
                raise ValueError(self.patrol_record_error)
            pose=self._patrol_snapshot()
            with self.patrol_record_lock:
                route=finish_two_point_route(self.patrol_record_points,pose)
            self.cfg.patrol_route=route
            self.cfg.enable_patrol=False  # explicit opt-in AFTER recording
            self.patrol_enabled.set(False)
            self.cfg.save()
            count=len(self.patrol_record_points)
            self.log(f'PATROL: saved Start ⇄ End with {count} automatic samples. '
                     'Enable patrol when ready; heading calibrated.')
        except Exception as exc:
            self.log('PATROL End rejected: '+str(exc))
        finally:
            self.patrol_record_active=False
            self.patrol_record_points=[]
            self.patrol_text.set(self._patrol_summary())

    def clear_patrol_route(self):
        if self.running:
            self.log('PATROL: stop worker before clearing route.')
            return
        self.patrol_record_stop.set()
        if self.patrol_record_thread is not None:
            self.patrol_record_thread.join(timeout=1.5)
            if self.patrol_record_thread.is_alive():
                self.log('PATROL: recorder is still stopping; try clearing again.')
                return
        self.patrol_record_active=False
        self.cfg.patrol_route={}
        self.cfg.enable_patrol=False
        self.patrol_enabled.set(False)
        self.patrol_record_points=[]
        self.cfg.save()
        self.patrol_text.set(self._patrol_summary())
        self.log('PATROL: route cleared and patrol disabled.')

    def store_flags(self):
        whitelist_box = getattr(self, 'loot_whitelist_box', None)
        if whitelist_box is not None:
            from .loot_policy import normalize_whitelist
            try:
                whitelist = normalize_whitelist(whitelist_box.get('1.0', 'end-1c'))
            except ValueError as exc:
                messagebox.showerror('Invalid loot whitelist', str(exc), parent=self.root)
                return False
            self.cfg.loot_whitelist = whitelist
        self.cfg.dry_run = not self.live.get()
        self.cfg.enable_drink = self.drink.get()
        autoloot_flag = getattr(self, 'autoloot', None)
        if autoloot_flag is not None:
            self.cfg.enable_autoloot = autoloot_flag.get()
        if getattr(self, 'loot_filter', None) is not None:
            self.cfg.enable_loot_filter = self.loot_filter.get()
        if getattr(self, 'loot_qualities', None) is not None:
            self.cfg.loot_quality = {quality: var.get() for quality,var in self.loot_qualities.items()}
        if getattr(self, 'loot_money', None) is not None:
            self.cfg.loot_take_money = self.loot_money.get()
        if getattr(self, 'loot_quest', None) is not None:
            self.cfg.loot_take_quest = self.loot_quest.get()
        self.cfg.main_damage = self.damage_mode.get()
        self.cfg.telemetry_source = self.telemetry_source.get()
        self.cfg.input_mode = self.input_mode.get()
        if getattr(self, 'discord_death_alerts', None) is not None:
            self.cfg.discord_death_alerts = self.discord_death_alerts.get()
        if getattr(self, 'discord_webhook_url', None) is not None:
            self.cfg.discord_webhook_url = self.discord_webhook_url.get().strip()
        self.cfg.use_shield = self.shield.get()
        self.cfg.use_pain = self.pain.get()
        self.cfg.use_heal = self.heal.get()
        if getattr(self, 'multi_mob_defense', None) is not None:
            self.cfg.multi_mob_defense_enabled = self.multi_mob_defense.get()
        if getattr(self, 'psychic_scream', None) is not None:
            self.cfg.use_psychic_scream = self.psychic_scream.get()
        if getattr(self, 'defensive_kiting', None) is not None:
            self.cfg.defensive_kiting_enabled = self.defensive_kiting.get()
        stop_wand_flag = getattr(self, "stop_wand_before_heal", None)
        if stop_wand_flag is not None:
            self.cfg.stop_wand_before_heal = stop_wand_flag.get()
        self.cfg.use_renew = self.renew.get()
        self.cfg.use_fortitude = self.fortitude.get()
        self.cfg.use_inner_fire = self.inner_fire.get()
        if getattr(self, "well_fed", None) is not None:
            self.cfg.use_well_fed = self.well_fed.get()
        self.cfg.melee_when_oom = self.melee_oom.get()
        self.cfg.enable_movement = self.movement.get()
        self.cfg.enable_vision_approach = self.vision_approach.get()
        continuous_flag = getattr(self, 'continuous_approach', None)
        if continuous_flag is not None:
            self.cfg.continuous_range_approach = continuous_flag.get()
        # Older test harnesses build a partial GUI; retain the saved value.
        sector_flag = getattr(self, 'sector_search', None)
        if sector_flag is not None:
            self.cfg.enable_sector_search = sector_flag.get()
        camera_flag = getattr(self, 'camera_search', None)
        if camera_flag is not None:
            self.cfg.camera_search_enabled = camera_flag.get()
        mouse_flag = getattr(self, 'mouse_forward', None)
        if mouse_flag is not None:
            self.cfg.mouse_forward_after_camera_survey = mouse_flag.get()
        if getattr(self, "skip_tapped", None) is not None:
            self.cfg.skip_tapped_targets = self.skip_tapped.get()
        if getattr(self, 'patrol_enabled', None) is not None:
            from .patrol import validate_route
            requested = self.patrol_enabled.get()
            if requested and (self.patrol_record_points or not validate_route(self.cfg.patrol_route,
                                               self.cfg.patrol_radius_yards)):
                self.patrol_enabled.set(False)
                requested = False
                self.log('PATROL: record Start → End and save a valid route before enabling.')
            self.cfg.enable_patrol = requested
            if getattr(self, 'patrol_text', None) is not None:
                self.patrol_text.set(self._patrol_summary())
        if getattr(self, 'patrol_stride', None) is not None:
            try:
                from math import isfinite
                stride_yards = float(self.patrol_stride.get())
                if not isfinite(stride_yards) or stride_yards <= 0:
                    raise ValueError('stride distance must be positive and finite')
            except (ValueError, TypeError):
                self.log('PATROL: enter a positive number of yards, such as 12.5.')
                return False
            self.cfg.patrol_stride_yards = stride_yards
        if getattr(self, 'patrol_moving_scan', None) is not None:
            self.cfg.patrol_moving_scan_enabled = self.patrol_moving_scan.get()
            try:
                from math import isfinite
                moving_scan_interval = float(self.patrol_moving_scan_interval.get())
                if not isfinite(moving_scan_interval) or not .5 <= moving_scan_interval <= 5.:
                    raise ValueError('interval outside 0.5 to 5 seconds')
            except (ValueError, TypeError):
                self.log('PATROL: moving Tab interval must be 0.5 to 5 seconds.')
                return False
            self.cfg.patrol_moving_scan_interval_s = moving_scan_interval
        self.cfg.enable_stationary_tracking = self.stationary_tracking.get()
        self.cfg.learning_record_gameplay = self.learn_record.get()
        self.cfg.learning_record_corrections = self.learn_corrections.get()
        self.cfg.learning_record_mouse = self.learn_mouse.get()
        self.cfg.learning_record_all_keys = self.learn_all_keys.get()
        self.cfg.learning_auto_train = self.learn_auto.get()
        self.cfg.allowed_processes = [x.strip().lower() for x in self.processes.get().split(",") if x.strip()]
        self.cfg.save()
        self.log("Settings saved; DRY RUN="+str(self.cfg.dry_run))
        return True

    def _queue_discord_alert(self, content: str, label: str) -> None:
        """Network IO is always on a daemon thread, never the game worker."""
        from .notifications import send_discord_async
        try:
            send_discord_async(
                self.cfg.discord_webhook_url, content,
                lambda success, message: self.events.put(
                    ('discord_result', (label, success, message))))
        except ValueError as exc:
            self.events.put(('log', f'Discord {label}: {exc}'))

    def test_discord_alert(self) -> None:
        if not self.store_flags():
            return
        self.log('Discord: sending test notification (no game input).')
        self._queue_discord_alert('🧪 **PriestBot test** — notifications are connected.', 'test')

    def test_background_tab(self):
        """Armed one-shot, never a farming run. Gives time to focus a browser."""
        if self.running:
            self.log("Pause farming before testing background input.")
            return
        if self.input_mode.get() != "background":
            self.log("Select background input mode before testing.")
            return
        try:
            from .background_input import choose_game_window, WindowsMessages
            api = WindowsMessages()
            target = choose_game_window(self.cfg.allowed_processes, api)
        except Exception as exc:
            self.log("Background test could not find WoW: " + str(exc))
            return
        self.background_test_cancel.set()  # cancel any previous test
        self.background_test_cancel = threading.Event()
        cancel = self.background_test_cancel
        self.log(f"BACKGROUND TEST ARMED: 5s to click your browser. Will post ONE Tab to WoW pid {target.pid}.")
        def delayed_test():
            if cancel.wait(5.0):
                return
            try:
                from .background_input import post_game_key, WindowsMessages
                from .input_control import game_has_focus
                if game_has_focus(self.cfg.allowed_processes):
                    self.events.put(("log", "Test cancelled: WoW still has focus. Click your browser during countdown."))
                    return
                post_game_key(self.cfg.keys["next_target"], target,
                              self.cfg.allowed_processes, api=WindowsMessages(),
                              cancelled=cancel.is_set)
                self.events.put(("log", "Background Tab queued to WoW (NOT confirmed processed). Check if target changed."))
            except Exception as exc:
                self.events.put(("log", "Background Tab test failed: " + str(exc)))
        threading.Thread(target=delayed_test,daemon=True).start()

    def show_config(self):
        import subprocess
        self.cfg.save()
        if sys.platform == "win32":
            subprocess.Popen(["notepad.exe",str(CONFIG_PATH)])
        else:
            self.log(str(CONFIG_PATH))
        self.log("After editing config.json, restart the app to apply changes.")

    def export_diagnostics(self):
        """Build report in background; read-only telemetry snapshot if available."""
        self.log('Generating offline telemetry/decision scenarios and uploadable ZIP...')
        def worker():
            try:
                from .diagnostics import generate_report
                from zipfile import ZipFile
                report_path = generate_report(include_live=True, current_config=self.cfg)
                with ZipFile(report_path) as z:
                    summary = json.loads(z.read('report.json'))['summary']
                self.events.put(('diagnostic_done', (str(report_path), summary, None)))
            except Exception as exc:
                self.events.put(('diagnostic_done', (None, None, str(exc))))
        threading.Thread(target=worker, daemon=True).start()

    def log(self, text):
        self.log_area.configure(state="normal")
        self.log_area.insert("end",time.strftime("%H:%M:%S ")+str(text)+"\n")
        self.log_area.see("end")
        self.log_area.configure(state="disabled")

    def hotkey(self, key):
        # Manually recorded actions are whitelisted movement keys and only when
        # WoW has keyboard focus. The global listener never logs arbitrary keys.
        self._demo_key_event(key, pressed=True)
        try:
            from pynput.keyboard import Key
            if key == Key.f6:
                self.events.put(("verify_addon",None))
            elif key == Key.f7:
                self.events.put(("calibrate",None))
            elif key == Key.f8:
                self.events.put(("toggle",None))
            elif key == Key.f10:
                self.events.put(("patrol_record",None))
            elif key == Key.f11:
                self.events.put(("patrol_close",None))
            elif key == Key.f9:
                # Shutdown set immediately on listener thread; not GUI polling.
                self.stop_flag.set()
                self.events.put(("panic",None))
        except Exception as exc:
            self.events.put(("log","Hotkey error: "+str(exc)))

    @staticmethod
    def _key_name(key):
        name = getattr(key, "char", None)
        # pynput can return a control character for Ctrl+letter; preserve key identity.
        if name is not None and (len(str(name)) != 1 or ord(str(name)) < 32):
            name = None
        if name is None:
            name = getattr(key, "name", None)
        if name is None:
            vk = getattr(key, "vk", None)
            if isinstance(vk, int) and (65 <= vk <= 90 or 48 <= vk <= 57):
                name = chr(vk).lower()
        return str(name).lower() if name else None

    def _demo_key_event(self, key, *, pressed):
        rec = self.demo_recorder
        if rec is None or not self.cfg.learning_record_corrections:
            return
        name = App._key_name(key)
        if not name:
            return
        try:
            from .input_control import game_has_focus
            from .keybindings import normalize_binding
            if not game_has_focus(self.cfg.allowed_processes):
                rec.focus_lost()
                return
            now = time.monotonic()
            # Composite bindings include held Shift/Ctrl/Alt. Raw key capture and
            # canonical movement labels are separate: spell/chat keys don't
            # become misleading movement training labels.
            modifiers = rec._mods(rec.held_raw_keys)
            if pressed and name in ("shift", "ctrl", "alt", "shift_l", "shift_r", "ctrl_l", "ctrl_r", "alt_l", "alt_r"):
                modifiers = rec._mods(set(rec.held_raw_keys) | {name})
            chord = "+".join(modifiers + [name]) if name not in ("shift", "ctrl", "alt") else name
            bound_actions = []
            for action, bound in self.cfg.learning_demo_keys.items():
                try:
                    if normalize_binding(bound) in (name, chord) and ("+" not in normalize_binding(bound) or chord == normalize_binding(bound)):
                        bound_actions.append(action)
                except (ValueError, TypeError):
                    continue
            rec.raw_key(name, pressed, now, action=bound_actions[0] if bound_actions else None,
                        record=self.cfg.learning_record_all_keys)
            if rec.privacy_paused or rec.capture_paused:
                return
            for action in bound_actions:
                if pressed:
                    rec.key_down(action, now)
                else:
                    rec.key_up(action, now)
        except Exception:
            pass

    def _demo_mouse_click(self, x, y, button, pressed):
        rec = self.demo_recorder
        if rec is None or not self.cfg.learning_record_corrections or not self.cfg.learning_record_mouse:
            return
        try:
            from .input_control import game_has_focus
            from .learning import game_client_point
            if not game_has_focus(self.cfg.allowed_processes):
                rec.focus_lost()
                return
            point = game_client_point(x, y, self.cfg.allowed_processes)
            if point is None:
                rec.cancel_mouse()
                return
            rec.mouse_button(getattr(button, "name", "unknown"), pressed, *point, time.monotonic())
        except Exception:
            rec.cancel_mouse()

    def _demo_mouse_moved(self, x, y):
        rec = self.demo_recorder
        if rec is None or not self.cfg.learning_record_mouse:
            return
        try:
            from .input_control import game_has_focus
            from .learning import game_client_point
            if game_has_focus(self.cfg.allowed_processes):
                point = game_client_point(x, y, self.cfg.allowed_processes)
                if point is None:
                    rec.cancel_mouse()
                    return
                rec.all_mouse_move(*point, time.monotonic())
            else:
                rec.focus_lost()
        except Exception:
            rec.cancel_mouse()

    def _demo_mouse_scroll(self, x, y, dx, dy):
        rec = self.demo_recorder
        if rec is None or not self.cfg.learning_record_mouse:
            return
        try:
            from .input_control import game_has_focus
            from .learning import game_client_point
            if not game_has_focus(self.cfg.allowed_processes):
                rec.focus_lost()
                return
            point = game_client_point(x, y, self.cfg.allowed_processes)
            if point is not None:
                rec.scroll(*point, dx, dy, time.monotonic())
        except Exception:
            rec.cancel_mouse()

    def key_released(self, key):
        self._demo_key_event(key, pressed=False)

    def pause_demo_input(self):
        rec = self.demo_recorder
        if rec is None:
            self.log("Start a demonstration before pausing input recording.")
            return
        paused = not rec.capture_paused
        rec.set_capture_paused(paused)
        self.demo_capture_paused.set(paused)
        self.log("Demonstration input logging " + ("PAUSED" if paused else "RESUMED"))

    def configure_demo_keys(self):
        if self.demo_recorder is not None or self.running:
            self.log("Stop gameplay/demonstration before editing movement-demo keys.")
            return
        window = tk.Toplevel(self.root)
        window.title("Manual demonstration key bindings")
        window.transient(self.root)
        window.grab_set()
        ttk.Label(window, text="Movement keys become supervised labels. All other game-focused key presses are recorded in the raw timeline (not trained).\nChat text is suppressed after Enter or /; manually pause recording for other text boxes.",
                  padding=12).pack(anchor="w")
        vars = {}
        for label, action in (("Move forward", "move_forward"), ("Turn left", "turn_left"),
                              ("Turn right", "turn_right"), ("Move backward", "move_backward"),
                              ("Strafe left", "strafe_left"), ("Strafe right", "strafe_right"),
                              ("Jump", "jump"), ("Auto-run", "auto_run")):
            row = ttk.Frame(window, padding=5); row.pack(fill="x")
            ttk.Label(row, text=label, width=17).pack(side="left")
            vars[action] = tk.StringVar(value=self.cfg.learning_demo_keys.get(action, ""))
            ttk.Entry(row, textvariable=vars[action], width=14).pack(side="left")
        def save():
            from .keybindings import normalize_binding
            try:
                keys = {k: normalize_binding(v.get()) for k,v in vars.items()}
                if len(set(keys.values())) != len(keys):
                    raise ValueError("Demo keys must be distinct; use modifiers as needed")
            except ValueError as exc:
                messagebox.showerror("Invalid keys", str(exc), parent=window)
                return
            self.cfg.learning_demo_keys = keys
            self.cfg.save()
            window.destroy()
            self.log("Demonstration movement keys saved")
        ttk.Button(window, text="Save demonstration keys", command=save).pack(pady=12)

    def toggle_demonstration(self):
        if self.demo_recorder is not None:
            self.demo_stop.set()
            self.log("Stopping manual demonstration session...")
            return
        if self.running:
            self.log("Pause the combat bot before recording manual corrections.")
            return
        if not self.learn_corrections.get():
            self.log("Enable 'Record manual movement corrections' first.")
            return
        from .learning import SessionRecorder, learning_root
        try:
            rec = SessionRecorder(learning_root(), "demonstration", screenshot_period_s=.30)
        except OSError as exc:
            self.log("Cannot start demonstration: " + str(exc))
            return
        self.demo_recorder = rec
        self.demo_capture_paused.set(False)
        self.demo_stop.clear()
        if self.cfg.learning_record_mouse:
            try:
                from pynput import mouse
                self.demo_mouse_listener = mouse.Listener(on_move=self._demo_mouse_moved,
                                                          on_click=self._demo_mouse_click,
                                                          on_scroll=self._demo_mouse_scroll)
                self.demo_mouse_listener.start()
            except Exception as exc:
                self.demo_recorder = None
                rec.close()
                self.log("Mouse listener could not start; demonstration cancelled: " + str(exc))
                return
        self.demo_thread = threading.Thread(target=self._demo_loop, args=(rec,), daemon=True)
        self.demo_thread.start()
        self.log("Demonstration ON: WoW-only inputs + visual intervals + farming labels for target selection, spell casts, loot windows and cleared slots. Requires PriestBridge v0.23 for native loot evidence; chat guarded.")

    def _demo_loop(self, rec):
        try:
            from mss import mss
            from .learning import game_frame
            from .input_control import game_has_focus
            from .bridge import monitor_bridge, describe_last_marker, BridgeNotFound
            from .semantic_bridge import monitor_semantics
            with mss() as sct:
                while not self.demo_stop.is_set():
                    if game_has_focus(self.cfg.allowed_processes):
                        image = game_frame(sct, self.cfg.allowed_processes)
                        if image is not None:
                            try:
                                rd = monitor_bridge(sct)
                                obs = rd.observation
                                rec.observe(obs, image=image, dry_run=True)
                                packet = monitor_semantics(sct, rd)
                                if packet is not None:
                                    rec.ingest_semantic(packet)
                                    self.semantic_packet_count = rec.semantic.packets
                            except BridgeNotFound:
                                pass
                    else:
                        rec.focus_lost()  # never turn another app's input into training data
                    self.demo_stop.wait(.24)
        except Exception as exc:
            self.events.put(("log", "Demonstration recorder error: " + str(exc)))
        finally:
            if self.demo_mouse_listener is not None:
                self.demo_mouse_listener.stop()
                self.demo_mouse_listener = None
            rec.close()
            self.demo_recorder = None
            self.events.put(("log", "Demonstration saved to learning_data/sessions/" + rec.session_id +
                             f" ({rec.stats['manual_corrections']} movement labels, {rec.stats['input_events']} raw game inputs; "
                             f"{rec.farming.events_written} farming examples)"))
            self.events.put(("auto_train", None))
            self.events.put(("auto_train_vision", None))

    def train_now(self):
        self._queue_training(force=True)

    def _queue_training(self, force=False):
        if not force and not self.cfg.learning_auto_train:
            return
        if self.training_running:
            if force:
                self.log("Training already running.")
            return
        self.training_running = True
        self.log("Training candidate offline from recorded HUMAN corrections (no model deployment)...")
        def work():
            from .learning import learning_root, train_candidate
            try:
                result = train_candidate(learning_root())
                if result["status"] == "candidate_created":
                    e = result["evaluation"]
                    msg = (f"Candidate {result['candidate_id']} trained: holdout evaluated={e['evaluated']}, "
                           f"eligible={e['promotion_eligible']}. Click Evaluation dashboard.")
                else:
                    msg = "Training skipped: " + result["message"]
                self.events.put(("log", msg))
            except Exception as exc:
                self.events.put(("log", "Training failed: " + str(exc)))
            finally:
                self.events.put(("training_done", None))
        threading.Thread(target=work, daemon=True).start()

    def train_temporal(self):
        self._queue_vision_training(force=True)

    def _queue_vision_training(self, force=False):
        if not force and not self.cfg.learning_auto_train:
            return
        if self.vision_training_running:
            if force:
                self.log("Temporal vision training is already running")
            return
        self.vision_training_running = True
        self.log("Training temporal vision candidate OFFLINE (no WoW input authority)...")
        def work():
            from .learning import learning_root
            from .temporal_vision import train_temporal_candidate
            try:
                result = train_temporal_candidate(learning_root())
                if result.get('status') == 'candidate_created':
                    ev=result['evaluation']
                    msg=(f"Temporal vision candidate {result['candidate_id']}: "
                         f"holdout={ev.get('evaluated',False)}, "
                         f"macro F1={ev.get('macro_f1','not evaluated')}, "
                         "deployment=DISABLED. Open Vision evaluation / coverage.")
                else:
                    msg="Temporal vision training skipped: "+result.get('message',result.get('status','unknown'))
                self.events.put(('log',msg))
            except Exception as exc:
                self.events.put(('log','Temporal vision training failed: '+str(exc)))
            finally:
                self.events.put(('vision_training_done',None))
        threading.Thread(target=work,daemon=True).start()

    def view_vision(self):
        from .learning import learning_root
        from .temporal_vision import temporal_coverage, latest_vision_report
        from .vision_dashboard import VisionDashboard
        base=learning_root()
        coverage=temporal_coverage(base)
        coverage['_base']=base
        VisionDashboard(self.root, coverage, latest_vision_report(base))

    def view_farming(self):
        """Read-only demonstration coverage: attempts != observed outcomes."""
        from .learning import learning_root
        rec = self.demo_recorder or self.bot_recorder
        if rec is not None:
            report = rec.farming_report()
        else:
            import json
            sessions = sorted((learning_root() / 'sessions').glob('*/farming_report.json'),
                              key=lambda p: p.parent.name, reverse=True)
            if not sessions:
                self.log('No farming demonstration report yet. Record a new session with PriestBridge v0.23.')
                return
            try:
                report = json.loads(sessions[0].read_text(encoding='utf-8'))
            except (OSError, ValueError) as exc:
                self.log('Cannot open farming report: ' + str(exc))
                return
        win = tk.Toplevel(self.root)
        win.title('PriestBot — Farming demonstration coverage')
        win.geometry('980x660')
        from tkinter import ttk
        notebook = ttk.Notebook(win)
        notebook.pack(fill='both', expand=True, padx=12, pady=12)
        summary = ttk.Frame(notebook, padding=12)
        notebook.add(summary, text='Coverage')
        ttk.Label(summary, text='Farming demonstration: attempts vs game evidence',
                  font=('Segoe UI', 14, 'bold')).pack(anchor='w', pady=(0, 12))
        counts = report.get('counts') or {}
        labels = [
            ('Target-search attempts', 'target_search_attempt'),
            ('Selected target events', 'target_selected'),
            ('Spell inputs', 'rotation_input'),
            ('Confirmed spell successes', 'spell_success'),
            ('Spell failures', 'spell_failure'),
            ('Loot opened', 'loot_opened'),
            ('Loot slots cleared', 'loot_slot_cleared'),
            ('Loot closed', 'loot_closed'),
            ('Mouse click candidates', 'mouse_click_candidate'),
        ]
        for title, field in labels:
            ttk.Label(summary, text=f'{title}: {counts.get(field, 0)}').pack(anchor='w', pady=2)
        ttk.Label(summary, text=f"Saved input/event examples: {report.get('examples_saved', 0)}").pack(anchor='w', pady=7)
        for guidance in report.get('recommendations') or []:
            ttk.Label(summary, text='• ' + guidance, wraplength=890).pack(anchor='w', pady=3)
        ttk.Label(summary, text=report.get('limitations',''), wraplength=900,
                  foreground='#7b4a16').pack(anchor='w', pady=(15, 0))
        events_tab = ttk.Frame(notebook, padding=8)
        notebook.add(events_tab, text='Recent evidence')
        cols = ('category','evidence','phase','details')
        tree = ttk.Treeview(events_tab, columns=cols, show='headings')
        for c, width in zip(cols, (185,225,105,430)):
            tree.heading(c, text=c.title())
            tree.column(c, width=width, stretch=True)
        tree.pack(fill='both', expand=True)
        for row in reversed(report.get('recent') or []):
            details = ', '.join(f'{k}={str(v)[:42]}' for k,v in row.items()
                                if k not in ('category','evidence','phase','observed_at_mono','before_frame'))
            tree.insert('', 'end', values=(row.get('category',''),row.get('evidence',''),
                                            row.get('phase',''),details[:240]))

    def view_semantics(self):
        """Read-only in-game binding and observed outcome report."""
        from .learning import learning_root
        import json
        report = None
        rec = self.demo_recorder or self.bot_recorder
        if rec is not None and not rec.closed:
            report = rec.semantics_report()
        else:
            sessions = sorted((learning_root() / 'sessions').glob('*/action_semantics.json'),
                              key=lambda path: path.stat().st_mtime, reverse=True)
            if sessions:
                try:
                    report = json.loads(sessions[0].read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    report = None
        win = tk.Toplevel(self.root)
        win.title('Action Semantics — bindings & outcomes')
        win.geometry('940x620')
        if not report:
            ttk.Label(win, text='No semantic report yet. Start a demonstration with v0.21 PriestBridge loaded.',
                      wraplength=800).pack(padx=16, pady=20)
            return
        summary = ttk.Label(win, text=(
            f"Received {report.get('packets',0)} optical packets. "
            f"Resolved {len(report.get('bindings',[]))} bindings. "
            f"Outcomes: {report.get('counts',{})}"), wraplength=900)
        summary.pack(anchor='w', padx=10, pady=9)
        if not report.get('bindings'):
            kinds=report.get('packet_types') or {}
            expected=report.get('declared_bindings')
            if not kinds:
                diagnostic=('Binding packet diagnostics were not saved in this older recording. '
                            'Install the updated PriestBridge, run /pb bindings outside combat, '
                            'and record a new 1-minute demonstration.')
            elif expected==0:
                diagnostic=('PriestBridge reported zero enumerated bindings. '
                            'Run /pb bindings outside combat and inspect GetNumBindings().')
            elif kinds.get('B',0)==0:
                diagnostic=(f"No binding (B) packets received. Addon declared {expected if expected is not None else 'unknown'} bindings. "
                            'The upgraded addon interleaves binding packets with gameplay events; '
                            'run /pb bindings and verify the new addon is installed.')
            else:
                diagnostic=(f"Received {kinds.get('B',0)} binding packets but none mapped. "
                            'Inspect generation, packet decoding and key notation.')
            ttk.Label(win, text=diagnostic, foreground='#ac4b18',
                      wraplength=890).pack(anchor='w',padx=10,pady=(0,8))
        kinds=report.get('packet_types') or {}
        if kinds:
            ttk.Label(win, text=(f"Packet types: {dict(sorted(kinds.items()))} · "
                f"Declared bindings: {report.get('declared_bindings')} · "
                f"Binding records: {report.get('binding_records_seen',0)}"),
                wraplength=890).pack(anchor='w',padx=10,pady=(0,7))
        notebook = ttk.Notebook(win)
        notebook.pack(fill='both', expand=True, padx=10, pady=8)
        for name, cols, rows in (
            ('Bindings', ('key','action_type','action_id','action_name','command'), report.get('bindings',[])),
            ('Recent evidence', ('event','input','action','status','game_event','evidence'), report.get('recent',[]))):
            page=ttk.Frame(notebook)
            notebook.add(page,text=name)
            tree=ttk.Treeview(page,columns=cols,show='headings')
            for col in cols:
                tree.heading(col,text=col.replace('_',' ').title())
                tree.column(col,width=130 if col != 'action_name' else 240,anchor='w')
            for row in rows[-100:]:
                tree.insert('','end',values=[str(row.get(k,'')) for k in cols])
            vscroll=ttk.Scrollbar(page,orient='vertical',command=tree.yview)
            tree.configure(yscrollcommand=vscroll.set)
            vscroll.pack(side='right', fill='y')
            tree.pack(fill='both',expand=True)
        ttk.Label(win,text='Attempt is not success. Macro conditions and unreadable consumable auras remain unknown.',
                  wraplength=900).pack(anchor='w',padx=10,pady=8)

    def view_evaluation(self):
        from .learning import latest_report, learning_root, training_coverage
        from .learning_dashboard import LearningDashboard
        base = learning_root()
        report = latest_report(base)
        LearningDashboard(self.root, report, training_coverage(base), base=base,
                          starting_tab="evaluation")

    def view_coverage(self):
        from .learning import latest_report, learning_root, training_coverage
        from .learning_dashboard import LearningDashboard
        base = learning_root()
        LearningDashboard(self.root, latest_report(base), training_coverage(base),
                          base=base, starting_tab="coverage")

    def open_learning_data(self):
        from .learning import learning_root
        folder = learning_root()
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(folder))
        else:
            self.log("Learning data: " + str(folder))

    def approve_advisory(self):
        from .learning import latest_report, learning_root, promote_advisory
        report = latest_report(learning_root())
        if not report:
            self.log("No candidate to approve.")
            return
        ev = report["evaluation"]
        if not (ev["evaluated"] and ev["promotion_eligible"]):
            self.log("Candidate BLOCKED: evaluation gate not passed. See Evaluation dashboard.")
            return
        if not messagebox.askyesno("Approve advisory ONLY",
            "Enable this evaluated model for read-only movement suggestions?\n"
            "It will NOT send any game inputs or change combat decisions.", parent=self.root):
            return
        try:
            promote_advisory(learning_root(), report["candidate_id"])
            self.log("Evaluated movement model activated in ADVISORY ONLY mode. Restart bot to show suggestions.")
        except ValueError as exc:
            self.log("Candidate not approved: " + str(exc))

    @staticmethod
    def _mob_status(obs):
        def show(value):
            return '--' if value is None else ('15+' if value >= 15 else str(value))
        return (f"Nameplates visible: {show(obs.mobs_visible)}  |  "
                f"Threat engaged: {show(obs.mobs_engaged)}  |  "
                f"Targeting you: {show(obs.mobs_attacking)}  |  "
                f"Approx. within 8 yd: {show(obs.mobs_near8)}  "
                f"(read-only; -- = unknown)")

    def verify_addon(self):
        if self.running:
            self.log("Pause the bot before verifying addon telemetry.")
            return
        try:
            from mss import mss
            from .bridge import monitor_bridge
            with mss() as sct:
                rd = monitor_bridge(sct)
                from .learning import game_frame
                from .target_vision import find_selected_nameplate
                bearing = find_selected_nameplate(game_frame(sct, self.cfg.allowed_processes))
            obs = rd.observation
            extra = (f", casting={obs.casting}, spell_error={obs.error or 'none'}, "
                     f"event_seq={obs.error_seq}" if obs.error_seq is not None
                     else ", legacy v0.6 addon (no spell signals)")
            if obs.success_seq is not None:
                extra += (f", Shield={obs.shield_aura}, Pain={obs.pain_aura}, "
                          f"Fortitude={obs.fortitude_aura}, InnerFire={obs.inner_fire_aura}, "
                          f"WellFed={obs.well_fed_aura}, InCombat={obs.player_in_combat}, "
                          f"last_success={obs.success_spell or 'none'}, success_seq={obs.success_seq}, "
                          f"target_seq={obs.target_seq}")
            else:
                extra += ", no v0.8 aura/success telemetry"
            extra += (f", Exists={obs.target_exists}, Dead={obs.target_dead}"
                      if obs.target_exists is not None else
                      ", target-state telemetry unavailable")
            extra += (f", WellFed={obs.well_fed_aura}, InCombat={obs.player_in_combat}")
            extra += (f", MB range={obs.mind_blast_range}, Pain range={obs.pain_range}, "
                      f"Smite range={obs.smite_range}, Shoot range={obs.shoot_range}")
            result = (f"PriestBridge at ({rd.marker_x}, {rd.marker_y}), "
                      f"scale {rd.scale:.2f}; HP={obs.hp:.0%}, "
                      f"Mana={obs.mana:.0%}, Target={obs.target_hp:.0%}" + extra)
            self.log(result)
            self.log(f"Selected target vision: x={bearing.x:.3f}, y={bearing.y:.3f}, "
                     f"confidence={bearing.confidence:.2f}" if bearing else
                     "Selected target vision: no unique marker in foreground WoW view; walking disabled")
            self.state_text.set("Addon detected. Inspect percentages before live input.")
            self.values_text.set(f"HP {obs.hp:.0%}  | Mana {obs.mana:.0%}  | Target {obs.target_hp:.0%}")
            self.aura_text.set(f"Shield: {obs.shield_aura or 'legacy/unknown'}  |  "
                               f"Pain: {obs.pain_aura or 'legacy/unknown'}  |  "
                               f"Fortitude: {obs.fortitude_aura or 'legacy/unknown'}  |  "
                               f"Inner Fire: {obs.inner_fire_aura or 'legacy/unknown'}  |  "
                               f"Well Fed: {obs.well_fed_aura or 'legacy/unknown'}  |  "
                               f"Last cast: {obs.success_spell or 'none'}")
            self.mob_text.set(self._mob_status(obs))
            self.target_text.set(f"Target generation: {obs.target_seq if obs.target_seq is not None else '--'}  |  "
                                 f"Exists: {obs.target_exists}  |  Dead: {obs.target_dead}  |  "
                                 f"Success sequence: {obs.success_seq if obs.success_seq is not None else '--'}")
        except Exception as exc:
            self.log("Addon telemetry unavailable: " + str(exc))
            self.state_text.set("Addon detection failed. Verify /pb show and client compatibility.")

    def capture(self):
        if self.running:
            self.log("Pause the bot before calibrating.")
            return
        try:
            from mss import mss
            from .vision import full_screenshot
            from .calibrator import BarCalibrator
            with mss() as sct:
                image, x, y = full_screenshot(sct)
            existing = {name: getattr(self.cfg, name) for name in
                        ("player_health", "player_mana", "target_health")}
            BarCalibrator(self.root,image,x,y,self.calibrated,existing=existing)
        except Exception as exc:
            self.log("Calibration failed: "+str(exc))

    def calibrated(self, rects):
        for name, rect in rects.items():
            setattr(self.cfg,name,rect)
        self.cfg.save()
        self.calibration_text.set("Bar calibration: " + self.calibration_summary())
        self.state_text.set("Calibrated. Begin with DRY RUN to verify sensor percentages.")
        self.log("Calibration saved. HP: {} Mana: {} Target: {}".format(
            self.cfg.player_health, self.cfg.player_mana, self.cfg.target_health))

    def toggle(self):
        if self.running:
            self.stop_flag.set()
            self.state_text.set("PAUSED: waiting for worker to stop")
            self.log("Pause requested")
            return
        if self.patrol_record_active:
            self.log('Finish or clear the Start → End patrol recording before starting the bot.')
            return
        if self.demo_recorder is not None:
            self.log("Stop manual demonstration first.")
            return
        if self.telemetry_source.get() == "manual" and not all(
            [self.cfg.player_health,self.cfg.player_mana,self.cfg.target_health]
        ):
            self.log("Calibrate all three bars first or select addon telemetry.")
            return
        if self.store_flags() is False:
            return
        if self.cfg.enable_movement and self.cfg.telemetry_source != "addon":
            self.log("Movement requires PriestBridge addon range/facing telemetry. Select addon first.")
            return
        if self.cfg.enable_movement and not self.cfg.enable_vision_approach:
            self.log("Movement now requires selected-target nameplate vision; enable the vision checkbox.")
            return
        if self.cfg.enable_movement and self.cfg.enable_stationary_tracking:
            self.log("Movement and stationary fleeing-target tracking are different modes. Turn OFF stationary tracking before vision walking.")
            return
        if self.cfg.enable_vision_approach and self.cfg.input_mode == "background":
            self.log("Selected-target vision movement requires foreground WoW; use foreground input mode.")
            return
        if self.cfg.input_mode == "background":
            if self.cfg.telemetry_source != "addon":
                self.log("Background mode requires addon telemetry (visual manual calibration is not verified for this mode).")
                return
            if not self.listener or not getattr(self.listener, "running", False):
                self.log("Background mode requires the F9 emergency hotkey listener. Fix hotkeys before starting.")
                return
            try:
                from .background_input import choose_game_window
                target = choose_game_window(self.cfg.allowed_processes)
                self.log(f"Bound background input to WoW PID {target.pid}, HWND {target.hwnd} ({target.title}).")
                self.game_target = target
            except Exception as exc:
                self.log("Cannot start background mode: " + str(exc))
                return
        else:
            self.game_target = None
        self.background_test_cancel.set()
        self.stop_flag.clear()
        self.running=True
        self.worker=threading.Thread(target=self.loop,daemon=True)
        self.worker.start()
        self.state_text.set("Running: DRY RUN" if self.cfg.dry_run else "Running: LIVE INPUT")
        self.log("Started " + ("DRY RUN" if self.cfg.dry_run else "LIVE INPUT") +
                 (" (background PostMessage; queued does NOT confirm accepted)"
                  if self.cfg.input_mode == "background" else " (foreground)"))
        from .patrol_status import patrol_startup_diagnostic
        self.log(patrol_startup_diagnostic(self.cfg))
        self.log('SELF BUFFS: ' + ', '.join(
            f'{label} {"ON (key " + str(self.cfg.keys.get(kind, "unbound")) + ")" if enabled else "OFF"}'
            for kind, label, enabled in (
                ('fortitude', 'Power Word: Fortitude', self.cfg.use_fortitude),
                ('inner_fire', 'Inner Fire', self.cfg.use_inner_fire))) +
            '; enable in Combat Rotation and verify the matching WoW action-bar key. '
            'Buffs refresh out of combat, including during A/B patrol, with >=50% mana.')

    def panic(self):
        self.background_test_cancel.set()
        self.stop_flag.set()
        self.patrol_record_stop.set()
        self.patrol_record_error='Emergency stop ended recording; re-record Start → End'
        self.state_text.set("PANIC STOP - no further inputs")
        self.log("F9 emergency stop")

    def loop(self):
        try:
            from mss import mss
            from .vision import monitor_bars
            from .bridge import monitor_bridge, BridgeNotFound
            from .telemetry_guard import TelemetryGuard
            from .recovery import RecoveryCoordinator
            from .input_control import game_has_focus, dispatch_game_action
            from .background_input import target_is_valid
            background = self.cfg.input_mode == "background"
            target = getattr(self, "game_target", None)
            with mss() as sct:
                engine=PriestEngine(self.cfg)
                timing_rng = random.Random()
                if self.cfg.use_heal and not self.cfg.use_shield:
                    self.events.put(("log", "SHIELD WARNING: Use Shield is OFF in Farm settings; "
                                     "Heal will not attempt Power Word: Shield first"))
                if (self.cfg.use_heal and self.cfg.main_damage in ('wand', 'mind_blast_wand')
                        and not self.cfg.stop_wand_before_heal):
                    self.events.put(('log', 'WAND WARNING: Stop Wand before Heal is OFF. '
                                     'The Shield -> Heal sequence cannot guarantee the wand '
                                     'has stopped. Bind a /stopcasting macro and enable it.'))
                from .keybindings import unsafe_clear_target_binding
                if unsafe_clear_target_binding(self.cfg.keys.get('clear_target', '')):
                    self.events.put(('log',
                        'CLEAR TARGET WARNING: legacy Escape binding detected. '
                        'Escape will NOT be sent automatically because it can open the game menu. '
                        'Create an in-game /cleartarget macro on Shift+F12 and update '
                        'Configure spell keys -> Clear target before live use.'))
                    self.events.put(('status',
                        'SETUP REQUIRED: replace Escape clear-target binding with /cleartarget macro'))
                if self.cfg.enable_autoloot:
                    self.events.put(('log',
                        'LOOT ENABLED: in-range only, Target Last Target=' +
                        repr(self.cfg.keys.get('last_target')) + ', Interact=' +
                        repr(self.cfg.keys.get('loot_interact')) +
                        '; no corpse walking. Requires PriestBridge v0.34 native loot counters.'))
                from .learning import SessionRecorder, learning_root, game_frame, Advisory, observation_dict
                rec = None
                if self.cfg.learning_record_gameplay:
                    try:
                        rec = SessionRecorder(learning_root(), "bot")
                        self.bot_recorder = rec
                        self.events.put(("log", "Recording bot session: " + rec.session_id))
                    except OSError as exc:
                        self.events.put(("log", "Learning recorder disabled: " + str(exc)))
                advisory = Advisory(learning_root())
                last_advice = float('-inf')
                last_metrics=0.0
                last_status=""
                last_aggro_wait_reason=None
                last_aggro_wait_logged=float('-inf')
                last_error_seq=None
                last_success_seq=None
                loot_telemetry_warned=False
                patrol_anchor_reported=False
                from .patrol import MovingPatrolScanner
                moving_patrol_scanner = MovingPatrolScanner()
                last_patrol_scan_logged = 0
                if self.cfg.enable_patrol and self.cfg.patrol_moving_scan_enabled:
                    self.events.put(('log',
                        f'PATROL: moving Tab acquisition enabled every '
                        f'{self.cfg.patrol_moving_scan_interval_s:g}s while W is held; '
                        '360-degree surveys remain distance-triggered.'))
                from .heal_diagnostics import HealOutcomeMonitor
                heal_diagnostics = HealOutcomeMonitor(self.cfg.keys.get('heal', '?'))
                last_target_state=None
                last_valid_marker=None
                guard = TelemetryGuard(self.cfg.telemetry_grace_s,
                                       self.cfg.telemetry_recovery_frames,
                                       persistent=True)
                recovery = RecoveryCoordinator()
                telemetry_warning_at = float('-inf')
                input_error_at = float('-inf')
                input_error_count = 0
                background_unavailable = False
                while not self.stop_flag.is_set():
                    if background:
                        if target is None or not target_is_valid(target, self.cfg.allowed_processes):
                            if not background_unavailable:
                                self.events.put(("log", "PAUSED: background WoW window unavailable; waiting for the same window"))
                                self.events.put(("status", "PAUSED: WoW window unavailable"))
                                self._alarm()
                            background_unavailable = True
                            self.stop_flag.wait(.5)
                            continue
                        if background_unavailable:
                            self.events.put(("log", "WoW window restored; resuming background observation"))
                        background_unavailable = False
                    elif not game_has_focus(self.cfg.allowed_processes):
                        if last_status != "Game not foreground; paused":
                            last_status = "Game not foreground; paused"
                            self.events.put(("status",last_status))
                        self.stop_flag.wait(0.4)
                        continue
                    if self.cfg.telemetry_source == "addon":
                        try:
                            reading = monitor_bridge(sct)
                        except BridgeNotFound as exc:
                            first_bad = guard.missing_since is None
                            check = guard.failed(time.monotonic(), str(exc))
                            if first_bad:
                                self.events.put(("status", "PAUSED: verifying lost addon telemetry; no keys sent"))
                                self.events.put(("log", "Telemetry lost: " + str(exc) +
                                                 "; all inputs paused while checking"))
                                if last_valid_marker is not None:
                                    try:
                                        self.events.put(("log", describe_last_marker(sct, *last_valid_marker)))
                                    except Exception:
                                        self.events.put(("log", "Marker diagnostic sample unavailable"))
                            if (check.elapsed_s >= self.cfg.telemetry_grace_s and
                                    time.monotonic() - telemetry_warning_at >= 30.0):
                                telemetry_warning_at = time.monotonic()
                                self.events.put(("status", "PAUSED: no trustworthy addon telemetry; retrying"))
                                self.events.put(("log", f"PAUSED: addon telemetry missing for "
                                                 f"{check.elapsed_s:.1f}s; no game inputs sent"))
                                self._alarm()
                            self.stop_flag.wait(max(0.1, self.cfg.scan_period_s))
                            continue
                        check = guard.succeeded(time.monotonic())
                        if check.state == 'pause':
                            # A single clean frame after a failure is not enough;
                            # never act on an unconfirmed recovery frame.
                            self.stop_flag.wait(max(0.1, self.cfg.scan_period_s))
                            continue
                        if check.state == 'recovered':
                            self.events.put(("log", f"Telemetry restored after {check.elapsed_s:.1f}s "
                                             f"({self.cfg.telemetry_recovery_frames} clean frames); resuming"))
                            self.events.put(("status", "Telemetry restored; resuming"))
                        obs = reading.observation
                        last_valid_marker = (reading.marker_x, reading.marker_y, reading.scale)
                    else:
                        obs=monitor_bars(sct,self.cfg)
                    now=time.monotonic()
                    if (self.cfg.enable_autoloot and not loot_telemetry_warned and
                            obs.loot_open_seq is None):
                        loot_telemetry_warned=True
                        self.events.put(('log',
                            'LOOT WARNING: dedicated loot-event counters unavailable. '
                            'Install PriestBridge v0.34, type /reload, and verify its visible strip. '
                            'Autonomous looting will stay disabled for this reading.'))
                    if obs.error_seq is not None:
                        if last_error_seq is None:
                            last_error_seq=obs.error_seq
                        elif obs.error_seq != last_error_seq:
                            last_error_seq=obs.error_seq
                            self.events.put(("log", f"Addon spell signal: {obs.error or 'expired/none'} (event {obs.error_seq})"))
                            warning = heal_diagnostics.on_failure(now, obs.error, obs.hp, obs.mana)
                            if warning:
                                self.events.put(("log", warning))
                                if heal_diagnostics.consecutive_failures >= 2:
                                    self.events.put(("status", "ALERT: repeated Heal failures; verify binding/cast"))
                                    self._alarm()
                    if obs.success_seq is not None:
                        if last_success_seq is None:
                            last_success_seq=obs.success_seq
                        elif obs.success_seq != last_success_seq:
                            last_success_seq=obs.success_seq
                            self.events.put(("log", (f"Pain spellcast accepted (not debuff confirmation) (seq {obs.success_seq})"
                                                      if obs.success_spell == 'pain' else
                                                      f"Confirmed cast event: {obs.success_spell or 'other'} (seq {obs.success_seq})")))
                            warning = heal_diagnostics.on_success(now, obs.success_spell)
                            if warning:
                                self.events.put(("log", warning))
                    state = (obs.target_exists, obs.target_dead)
                    if state != last_target_state:
                        if obs.target_exists is not None or obs.target_dead is not None:
                            self.events.put(("log",
                                f"Target state: exists={obs.target_exists}, dead={obs.target_dead}, "
                                f"optical_hp={obs.target_hp:.3%}"))
                        last_target_state = state
                    if now-last_metrics > .45:
                        extras = (f"  |  Casting {'yes' if obs.casting else 'no'}"
                                  if obs.casting is not None else "")
                        gcd_label = ("ACTIVE" if obs.gcd_active is True else "ready" if obs.gcd_active is False else "unknown")
                        self.events.put(("metrics",f"HP {obs.hp:.0%}  |  Mana {obs.mana:.0%}  |  Target {obs.target_hp:.0%}  |  GCD {gcd_label}" + extras))
                        self.events.put(("aura", (obs.shield_aura or 'legacy/unknown',
                                                  obs.pain_aura or 'legacy/unknown',
                                                  obs.fortitude_aura or 'legacy/unknown',
                                                  obs.inner_fire_aura or 'legacy/unknown',
                                                  obs.success_spell or 'none',
                                                  obs.well_fed_aura or 'legacy/unknown')))
                        self.events.put(("target",(obs.target_seq,obs.success_seq,obs.target_exists,obs.target_dead)))
                        self.events.put(("mobs",(obs.mobs_visible,obs.mobs_engaged,
                                                 obs.mobs_attacking,obs.mobs_near8)))
                        last_metrics=now
                    if (self.cfg.enable_movement and self.cfg.enable_vision_approach and
                            self.cfg.telemetry_source == 'addon'):
                        from .target_vision import find_selected_nameplate
                        from dataclasses import replace
                        from .learning import game_frame
                        frame = game_frame(sct, self.cfg.allowed_processes)
                        bearing = find_selected_nameplate(frame)
                        obs = replace(obs,
                                      vision_target_x=bearing.x if bearing else None,
                                      vision_target_confidence=bearing.confidence if bearing else 0.0)
                    result=engine.update(obs,now)
                    if (not patrol_anchor_reported and engine.patrol_nav is not None
                            and engine.patrol_nav.index is not None):
                        navigator = engine.patrol_nav
                        direction = 'Point A' if navigator.direction == -1 else 'Point B'
                        where = (f'rejoin waypoint {navigator.recovery_index + 1}'
                                 if navigator.recovery_index is not None
                                 else f'waypoint {navigator.index - navigator.direction + 1}')
                        self.events.put(('log',
                            f'PATROL: initial anchor established at {where}; '
                            f'travel toward {direction} after combat.'))
                        patrol_anchor_reported=True
                    result, recovery_transition = recovery.resolve(result, engine, obs, now)
                    for transition in engine.behavior.drain_transitions():
                        self.events.put(('log',
                            f'STATE {transition.previous} -> {transition.current}: '
                            f'{transition.reason}'))
                    # A blocked attacker search has no DO action and used to
                    # disappear from the activity log after a successful
                    # Mind Blast. Report the first pause and any changed
                    # reason, with a bounded reminder in prolonged stalls.
                    if result.action is None and result.reason.startswith('AGGRO'):
                        if (result.reason != last_aggro_wait_reason or
                                now - last_aggro_wait_logged >= 8.0):
                            self.events.put(("log", result.reason))
                            last_aggro_wait_reason=result.reason
                            last_aggro_wait_logged=now
                    elif last_aggro_wait_reason is not None:
                        self.events.put(("log", "AGGRO gate released: " + result.reason))
                        last_aggro_wait_reason=None
                    if result.reason.startswith(('LOOT COMPLETE:', 'LOOT CLOSED:',
                                                 'LOOT UNCONFIRMED:', 'LOOT SKIPPED:')):
                        self.events.put(('log', result.reason))
                    if recovery_transition:
                        if result.reason.startswith(('RECOVERING:', 'PAUSED', 'WAITING')):
                            self.events.put(("log", result.reason))
                            self.events.put(("status", result.reason))
                            self._alarm()
                        else:
                            self.events.put(("log", "Recovery complete; normal decisions resumed"))
                    if rec is not None:
                        try:
                            image = (game_frame(sct, self.cfg.allowed_processes)
                                     if now - rec.last_frame_at >= rec.screenshot_period_s else None)
                            rec.observe(obs, decision=result, image=image, mono=now, dry_run=self.cfg.dry_run)
                            if self.cfg.telemetry_source == 'addon':
                                from .semantic_bridge import monitor_semantics
                                packet = monitor_semantics(sct, reading)
                                if packet is not None:
                                    rec.ingest_semantic(packet, now)
                            # Read-only learned suggestions; never pass to engine/input code.
                            if advisory.names and image is not None and now - last_advice >= 8.0:
                                suggestion = advisory.predict(image, observation_dict(obs))
                                if suggestion and suggestion[1] >= .60:
                                    self.events.put(("log", f"ADVISORY ONLY: {suggestion[0]} "
                                                     f"(confidence {suggestion[1]:.0%}); no key sent"))
                                    last_advice = now
                        except Exception as exc:
                            self.events.put(("log", "Learning recording stopped: " + str(exc)))
                            rec.close()
                            rec = None
                    self.events.put(("decision",result.reason))
                    if result.stop:
                        self.events.put(("status", "STOPPED: "+result.reason))
                        self.events.put(("log", "STOPPED: "+result.reason))
                        from .notifications import confirmed_death_alert
                        if confirmed_death_alert(obs, result) and self.cfg.discord_death_alerts:
                            self._queue_discord_alert(
                                '☠️ **PriestBot: Your priest has died!**\n'
                                'Farming stopped. Check your computer.', 'death')
                        self._alarm()
                        break
                    # The UI may request Pause between update() and the
                    # actual dispatch. Do not log/dispatch a new action once
                    # stop_flag has been set.
                    if self.stop_flag.is_set():
                        break
                    if result.action:
                        verb = "WOULD " if self.cfg.dry_run else ("POST " if background else "DO ")
                        self.events.put(("log", verb + result.action + " - " + result.reason))
                        if not self.cfg.dry_run:
                            if self.stop_flag.is_set():
                                break
                            if result.action in CAST_ACTIONS:
                                reaction_s = cast_reaction_delay_s(self.cfg, timing_rng)
                                if (self.cfg.multi_mob_defense_enabled and
                                        result.action in ('shield', 'heal') and
                                        (obs.mobs_attacking or 0) >= 2):
                                    reaction_s = min(reaction_s, .035)
                                # F9/Stop interrupts the reaction delay.
                                if self.stop_flag.wait(reaction_s):
                                    break
                            # Exactly one hardware dispatch per decision.  Camera
                            # actions are not spell bindings; the old two-`if`
                            # chain sent a correct RMB alignment, then fell
                            # through into keys['align_body_to_camera'] and
                            # killed the worker with a KeyError.
                            probe = None
                            max_walk_seconds = None
                            if result.continuous_range_walk:
                                from .approach_monitor import stop_reason, ApproachProgressGuard
                                from .target_vision import find_selected_nameplate
                                from dataclasses import replace
                                expected_target_seq = obs.target_seq
                                progress_guard = ApproachProgressGuard(
                                    stall_after_s=self.cfg.approach_stall_s)
                                # A long W hold must end as soon as the addon
                                # reports in-range. Screen/target/health checks
                                # also run while W is physically held.
                                def probe():
                                    try:
                                        fresh = monitor_bridge(sct).observation
                                        bearing = find_selected_nameplate(
                                            game_frame(sct, self.cfg.allowed_processes))
                                    except (BridgeNotFound, OSError, ValueError):
                                        return 'range or nameplate telemetry temporarily unavailable'
                                    fresh = replace(
                                        fresh, vision_target_x=bearing.x if bearing else None,
                                        vision_target_confidence=bearing.confidence if bearing else 0.0)
                                    reason = stop_reason(
                                        fresh, self.cfg, target_seq=expected_target_seq,
                                        spell_in_range=engine._pull_range(
                                            fresh, fresh.mana, time.monotonic()))
                                    if reason is not None:
                                        return reason
                                    return progress_guard.observe(fresh, time.monotonic())
                                max_walk_seconds = max(.05, min(
                                    30.0, self.cfg.approach_timeout_s -
                                    (time.monotonic() - (engine.approach_started_at
                                    if engine.approach_started_at is not None else time.monotonic()))))
                            patrol_probe = None
                            if result.continuous_patrol_walk:
                                from .patrol import (live_patrol_steering, from_observation,
                                                     PatrolForwardProgressWatchdog)
                                navigator = engine.patrol_nav
                                motion_watch = PatrolForwardProgressWatchdog()
                                last_probe_pose = None

                                def patrol_forward_started(started_at):
                                    # Executed only after W keyDown succeeds.
                                    motion_watch.arm_after_keydown(last_probe_pose, started_at)

                                def patrol_probe():
                                    nonlocal last_probe_pose
                                    # A bounded W hold yields immediately to
                                    # the regular combat/heal/scan engine when
                                    # any target, danger or sensor fault appears.
                                    try:
                                        fresh = monitor_bridge(sct).observation
                                    except (BridgeNotFound, OSError, ValueError) as exc:
                                        return 'stop', 'patrol telemetry unavailable: ' + type(exc).__name__
                                    checked_at = time.monotonic()
                                    last_probe_pose = from_observation(fresh)
                                    command, reason = live_patrol_steering(
                                        navigator, fresh, self.cfg, checked_at)
                                    if command != 'stop':
                                        stall = motion_watch.observe(
                                            last_probe_pose, checked_at, command)
                                        if stall:
                                            # A verified, multi-second no-motion
                                            # window needs diagnostics, not six
                                            # blind jumps at an imaginary obstacle.
                                            navigator.pause(stall)
                                            return 'stop', 'PATROL PAUSED: ' + stall, False
                                    # Only the foreground motor may press Tab.
                                    # This decision uses the SAME fresh sample
                                    # as the movement/survival stop gates.
                                    moving_tab = (command != 'stop' and
                                        moving_patrol_scanner.due(fresh, checked_at, self.cfg))
                                    return command, reason, moving_tab

                                def patrol_scan_sent(sent_at):
                                    nonlocal last_patrol_scan_logged
                                    moving_patrol_scanner.note_sent(sent_at)
                                    attempts = moving_patrol_scanner.scan_attempts
                                    if attempts == 1 or attempts - last_patrol_scan_logged >= 30:
                                        self.events.put(('log',
                                            f'PATROL: moving Tab search active '
                                            f'({attempts} attempts, forward movement uninterrupted)'))
                                        last_patrol_scan_logged = attempts

                                max_walk_seconds = 10.0
                            if self.stop_flag.is_set():
                                break
                            try:
                                movement_result = dispatch_game_action(
                                    result.action, self.cfg, duration_s=result.duration_s,
                                    background=background, target=target,
                                    cancelled=self.stop_flag.is_set,
                                    continuous_range_walk=result.continuous_range_walk,
                                    range_probe=probe, max_walk_seconds=max_walk_seconds,
                                    mouse_forward=result.mouse_forward,
                                    continuous_patrol_walk=result.continuous_patrol_walk,
                                    patrol_probe=patrol_probe,
                                    patrol_scan_sent=(patrol_scan_sent if
                                        result.continuous_patrol_walk else None),
                                    patrol_forward_started=(patrol_forward_started if
                                        result.continuous_patrol_walk else None))
                            except Exception as exc:
                                if (result.action == 'clear_target' and
                                        'UNSAFE CLEAR TARGET:' in str(exc)):
                                    # This requires a real WoW macro to fix.
                                    # Retrying would otherwise flood logs or
                                    # open the game menu in a legacy install.
                                    raise RuntimeError(str(exc)) from exc
                                if result.action == 'stop_wand':
                                    # The stopcast key was never delivered. Do
                                    # not assume wand auto-attack has ended.
                                    engine.wand_active = True
                                    engine.wand_stop_sent_at = None
                                from .recovery import downgrade_camera_survey_on_pointer_fault
                                if downgrade_camera_survey_on_pointer_fault(engine, result.action, exc):
                                    self.events.put(('log',
                                        'CAMERA SURVEY FALLBACK: Win32 cursor pointer mismatch; '
                                        'camera-only survey disabled for this run. '
                                        'Using character-turn sectors instead of retrying broken mouse pans.'))
                                    self.events.put(('status',
                                        'Camera-only survey unavailable; scanning with character turns'))
                                    self._alarm()
                                    self.stop_flag.wait(.3)
                                    continue
                                # If even keyboard dispatch is affected by a
                                # native pointer mismatch, further retries cannot
                                # drive the character. Fail visibly rather than
                                # silently leaving the worker apparently active.
                                import ctypes
                                if isinstance(exc, ctypes.ArgumentError) and (
                                        'LP_POINT' in str(exc) or 'pointer to POINT' in str(exc)):
                                    raise RuntimeError(
                                        'Native input API pointer mismatch outside camera survey; '
                                        'cannot safely send game inputs. Restart with this hotfix '
                                        'and check the input driver.') from exc
                                # All camera/forward motor operations release held
                                # keys/buttons via finally. A driver that cannot
                                # release a button is NOT safe to retry.
                                if 'Failed to release' in str(exc):
                                    raise
                                if self.stop_flag.is_set():
                                    break
                                elapsed = time.monotonic() - input_error_at
                                input_error_count = input_error_count + 1 if elapsed < 30 else 1
                                input_error_at = time.monotonic()
                                delay = 10.0 if input_error_count >= 4 else 1.0
                                self.events.put(('log', f'INPUT RECOVERY: {exc!r}; '
                                                   f'no input for {delay:.0f}s, then retry'))
                                self.events.put(('status', 'PAUSED: temporary input error; retrying'))
                                self._alarm()
                                self.stop_flag.wait(delay)
                                continue
                            if result.continuous_range_walk or result.continuous_patrol_walk:
                                engine.note_continuous_walk_complete(
                                    time.monotonic(), reason=str(movement_result))
                                self.events.put(('log',
                                    ('Released both mouse buttons: ' if result.mouse_forward else
                                     'Released continuous patrol W: ' if result.continuous_patrol_walk else 'Released W: ')
                                    + str(movement_result)))
                            if result.action in CAST_ACTIONS:
                                sent_at = time.monotonic()
                                engine.note_action_sent(result.action, sent_at)
                                heal_diagnostics.on_sent(result.action, sent_at)
                    if result.reason!=last_status:
                        last_status=result.reason
                        self.events.put(("status",last_status))
                    self.stop_flag.wait(max(0.1,self.cfg.scan_period_s))
        except Exception as exc:
            self.events.put(("status","ERROR: "+str(exc)))
            self.events.put(("log","ERROR: "+repr(exc)))
            self._alarm()
        finally:
            if 'rec' in locals() and rec is not None:
                rec.close()
                self.bot_recorder = None
                self.events.put(("log", "Learning session saved: " + rec.session_id))
                self.events.put(("auto_train", None))
            self.stop_flag.set()
            self.events.put(("stopped",None))

    def _alarm(self):
        if sys.platform=="win32":
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            except Exception:
                pass

    def poll_events(self):
        try:
            while True:
                kind, value=self.events.get_nowait()
                if kind=="log":self.log(value)
                elif kind=="status":self.state_text.set(value)
                elif kind=="metrics":self.values_text.set(value)
                elif kind=="aura":
                    shield,pain,fortitude,inner_fire,success = value[:5]
                    well_fed = value[5] if len(value) > 5 else 'unknown'
                    self.aura_text.set(f"Shield: {shield}  |  Pain: {pain}  |  Fortitude: {fortitude}  |  "
                                       f"Inner Fire: {inner_fire}  |  Well Fed: {well_fed}  |  Last confirmed cast: {success}")
                elif kind=="target":
                    target,success,exists,dead=value
                    self.target_text.set(f"Target generation: {target if target is not None else '--'}  |  "
                                         f"Exists: {exists}  |  Dead: {dead}  |  "
                                         f"Success sequence: {success if success is not None else '--'}")
                elif kind=="mobs":
                    visible,engaged,attacking,near8=value
                    from types import SimpleNamespace
                    self.mob_text.set(self._mob_status(SimpleNamespace(
                        mobs_visible=visible,mobs_engaged=engaged,
                        mobs_attacking=attacking,mobs_near8=near8)))
                elif kind=="decision": self.decision_text.set("Decision: "+value)
                elif kind=="discord_result":
                    label, success, message = value
                    self.log(f'Discord {label}: {message}' if success else
                             f'Discord {label} alert failed: {message}')
                elif kind=="diagnostic_done":
                    path, summary, error = value
                    if error:
                        self.log('Diagnostic export failed: ' + error)
                        messagebox.showerror('Diagnostics failed', error, parent=self.root)
                    else:
                        self.log(f"Diagnostics: {summary['passed']}/{summary['total']} passed — {path}")
                        messagebox.showinfo('Upload this report to ChatGPT',
                            f"Offline checks: {summary['passed']}/{summary['total']} passed.\n\n"
                            f"Upload this ZIP into PriestBot Chat 2:\n{path}\n\n"
                            'The live telemetry snapshot may say unavailable if WoW is not visible.',
                            parent=self.root)
                elif kind=="patrol_record":self.record_patrol_waypoint()
                elif kind=="patrol_close":self.complete_patrol_loop()
                elif kind=="patrol_progress":self.patrol_text.set(self._patrol_summary())
                elif kind=="patrol_capture_failed":
                    self.log('PATROL recording stopped: '+str(value))
                    self.patrol_text.set('Recording failed. Press F11 to dismiss, then re-record Start → End.')
                elif kind=="calibrate":self.capture()
                elif kind=="verify_addon":self.verify_addon()
                elif kind=="toggle":self.toggle()
                elif kind=="panic":self.panic()
                elif kind=="addon_done":
                    success, error = value
                    self.log("PriestBridge installed. Type /reload in WoW." if success else
                             "Addon update pending: " + (error or "UAC denied or copy failed."))
                    self.state_text.set("Addon installed — /reload in WoW" if success else "Addon update pending")
                elif kind=="auto_train": self._queue_training()
                elif kind=="auto_train_vision": self._queue_vision_training()
                elif kind=="training_done": self.training_running=False
                elif kind=="vision_training_done": self.vision_training_running=False
                elif kind=="stopped":
                    self.running=False
                    if self.state_text.get().startswith(("Running:", "PAUSED: waiting")):
                        self.state_text.set("Paused — worker stopped")
                    self._refresh_runtime_badge()
                    self.log("Worker stopped")
        except queue.Empty:
            pass
        self.root.after(120,self.poll_events)

    def close(self):
        self.patrol_record_stop.set()
        self.background_test_cancel.set()
        self.stop_flag.set()
        self.demo_stop.set()
        if self.demo_mouse_listener is not None:
            self.demo_mouse_listener.stop()
        if self.listener:self.listener.stop()
        self.root.destroy()


def main():
    root=tk.Tk()
    App(root)
    root.mainloop()

if __name__=="__main__":
    main()
