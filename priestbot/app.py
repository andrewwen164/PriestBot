"""The PriestBot window. F8 starts or pauses, F9 stops at once."""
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
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .bot import TURN_S, Bot
from .config import Config
from .keybindings import ACTION_LABELS, normalize_binding
from .protocol import ACTIONS, State

ROOT_DIR = Path(__file__).resolve().parents[1]
LOG_PATH = ROOT_DIR / "priestbot.log"
SETTINGS = (  # config field, label
    ("shield_below", "Emergency shield below"),
    ("heal_below", "Leave Shadowform to heal below"),
    ("conserve_mana", "Only Pain and wand below mana"),
    ("wand_finish_below", "Finish with wand below target health"),
    ("rest_mana_below", "Rest when mana is below"),
    ("rest_health_below", "Rest when health is below"),
)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title(f"PriestBot {__version__}")
        root.minsize(620, 640)
        self.cfg = Config.load()
        self.cfg.save()
        self.events: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.worker: threading.Thread | None = None
        self.listener = None
        # Real key presses are off at every launch, on purpose.
        self.live = tk.BooleanVar(value=False)
        self.background = tk.BooleanVar(value=self.cfg.input_mode == "background")
        self.pull_shield = tk.BooleanVar(value=self.cfg.shield_every_pull)
        self.status = tk.StringVar(value="Ready")
        self.vitals = tk.StringVar(value="Health --   Mana --   Target --")
        self.timing = tk.StringVar(value="Global cooldown --")
        self.enabled = {a: tk.BooleanVar(value=a not in self.cfg.disabled) for a in ACTIONS}
        self.manual = {a: tk.StringVar(value=self.cfg.keys.get(a, "")) for a in ACTIONS}
        self.found = {a: tk.StringVar(value="--") for a in ACTIONS}
        self.numbers = {name: tk.IntVar(value=round(getattr(self.cfg, name) * 100)) for name, _ in SETTINGS}
        self.pain_24 = tk.BooleanVar(value=self.cfg.pain_duration_s >= 24)
        self._build()
        self._show_update_result()
        if sys.platform == "win32":
            self._windows_icon()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._start_hotkeys()
        root.after(100, self._poll)

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)
        ttk.Label(main, textvariable=self.status, font=("Segoe UI", 15, "bold"),
                  wraplength=590).pack(anchor="w")
        ttk.Label(main, textvariable=self.vitals, font=("Segoe UI", 11)).pack(anchor="w", pady=(6, 0))
        ttk.Label(main, textvariable=self.timing).pack(anchor="w", pady=(0, 8))
        row = ttk.Frame(main)
        row.pack(fill="x")
        ttk.Button(row, text="Start / pause (F8)", command=self.toggle).pack(side="left")
        ttk.Button(row, text="Stop now (F9)", command=self.panic).pack(side="left", padx=6)
        ttk.Checkbutton(row, text="Press keys for real", variable=self.live).pack(side="left", padx=6)

        tabs = ttk.Notebook(main)
        tabs.pack(fill="x", pady=10)
        spells, settings, tools = (ttk.Frame(tabs, padding=10) for _ in range(3))
        tabs.add(spells, text="Spells and keys")
        tabs.add(settings, text="Settings")
        tabs.add(tools, text="Install and update")

        for column, text in enumerate(("Use", "Key found in game", "Use this key instead")):
            ttk.Label(spells, text=text).grid(row=0, column=column, sticky="w", padx=(0, 18))
        for i, action in enumerate(ACTIONS, 1):
            ttk.Checkbutton(spells, text=ACTION_LABELS[action],
                            variable=self.enabled[action]).grid(row=i, column=0, sticky="w", padx=(0, 18))
            ttk.Label(spells, textvariable=self.found[action]).grid(row=i, column=1, sticky="w")
            ttk.Entry(spells, textvariable=self.manual[action], width=12).grid(row=i, column=2, sticky="w")

        ttk.Checkbutton(settings, text="Power Word: Shield before every pull",
                        variable=self.pull_shield).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(settings, text="Improved Shadow Word: Pain talent (24 seconds instead of 18)",
                        variable=self.pain_24).grid(row=1, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(settings, text="Keep playing while another window is active (experimental, WoW must stay visible)",
                        variable=self.background).grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 8))
        for i, (name, label) in enumerate(SETTINGS, 3):
            ttk.Label(settings, text=label + " (%)").grid(row=i, column=0, sticky="w")
            ttk.Spinbox(settings, from_=0, to=95, increment=5, width=6,
                        textvariable=self.numbers[name]).grid(row=i, column=1, sticky="w", pady=1)

        for text, command in (("Update from ZIP", self.update_from_zip),
                              ("Install or repair the addon", self.install_addon),
                              ("Change the WoW AddOns folder", self.change_addon_folder),
                              ("Recreate the desktop shortcut", self.recreate_shortcut),
                              ("Open the log file", self.open_log)):
            ttk.Button(tools, text=text, command=command).pack(anchor="w", pady=2)

        self.log_area = tk.Text(main, height=9, state="disabled", font=("Consolas", 9))
        self.log_area.pack(fill="both", expand=True)
        self.log("Keys are not pressed until you tick 'Press keys for real'. Until then the bot only says what it would press.")

    def _windows_icon(self) -> None:
        try:
            from .icon_asset import create_priest_icon
            self.root.iconbitmap(str(create_priest_icon(ROOT_DIR)))
        except (OSError, ImportError, tk.TclError):
            pass  # cosmetic only

    # --------------------------------------------------------------------- log
    def log(self, text: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} {text}\n"
        self.log_area.configure(state="normal")
        self.log_area.insert("end", line)
        self.log_area.delete("1.0", "end-500l")
        self.log_area.see("end")
        self.log_area.configure(state="disabled")
        try:
            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass

    def open_log(self) -> None:
        if sys.platform == "win32" and LOG_PATH.exists():
            os.startfile(str(LOG_PATH))
        else:
            self.log(f"Log file: {LOG_PATH}")

    # ---------------------------------------------------------------- settings
    def save_settings(self) -> bool:
        keys = {}
        try:
            for action, var in self.manual.items():
                if var.get().strip():
                    keys[action] = normalize_binding(var.get())
            numbers = {name: var.get() / 100 for name, var in self.numbers.items()}
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror("Check your settings", str(exc), parent=self.root)
            return False
        self.cfg.keys = keys
        for name, value in numbers.items():
            setattr(self.cfg, name, min(.95, max(0.0, value)))
        self.cfg.disabled = [a for a, var in self.enabled.items() if not var.get()]
        self.cfg.shield_every_pull = self.pull_shield.get()
        self.cfg.pain_duration_s = 24.0 if self.pain_24.get() else 18.0
        self.cfg.input_mode = "background" if self.background.get() else "foreground"
        self.cfg.save()
        return True

    # --------------------------------------------------------------- start/stop
    @property
    def running(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def toggle(self) -> None:
        if self.running:
            self.stop.set()
            return
        if not self.save_settings():
            return
        live = self.live.get()
        if live and self.listener is None:
            self.log("The F9 stop key is not working, so real key presses are blocked.")
            return
        # Each run owns its stop flag, so an old run can never be revived.
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self._work, args=(self.stop, live), daemon=True)
        self.worker.start()
        self.log("Started, pressing keys" if live else "Started in test mode, no keys are pressed")

    def panic(self) -> None:
        self.stop.set()

    def _work(self, stop: threading.Event, live: bool) -> None:
        emit = lambda kind, value: self.events.put((kind, value))
        try:
            from mss import mss
            from .protocol import ScreenReader
            focused, send = self._keyboard(stop)
            with mss() as sct:
                Bot(self.cfg, ScreenReader(sct).read, send, focused, emit, live, stop).run()
        except Exception as exc:  # report it in the window instead of dying silently
            emit("log", f"Error: {exc!r}")
            emit("status", f"Stopped: {exc}")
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

            def on_press(key):
                if key == keyboard.Key.f9:
                    self.stop.set()  # directly, without waiting for the window
                elif key == keyboard.Key.f8:
                    self.events.put(("toggle", None))
            listener = keyboard.Listener(on_press=on_press)
            listener.start()
            self.listener = listener
        except Exception as exc:
            self.log(f"F8 and F9 are not available: {exc}")

    def _poll(self) -> None:
        latest: State | None = None
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "log":
                    self.log(value)
                elif kind == "status":
                    self.status.set(value)
                elif kind == "state":
                    latest, keys = value
                elif kind == "toggle":
                    self.toggle()
                elif kind == "done":
                    self.log("Stopped")
                    if not self.status.get().startswith("Stopped"):
                        self.status.set("Stopped")
                    if sys.platform == "win32":
                        import winsound
                        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except queue.Empty:
            pass
        if latest is not None:
            self._show(latest, keys)
        self.root.after(100, self._poll)

    def _show(self, s: State, keys: dict[str, str]) -> None:
        self.vitals.set(f"Health {s.hp:.0%}   Mana {s.mana:.0%}   Target {s.target_hp:.0%}")
        busy = ("casting" if s.casting else "channeling" if s.channeling
                else "running" if s.gcd else "ready")
        self.timing.set(f"Global cooldown: {busy}      Wand: {'on' if s.wanding else 'off'}")
        for action in ACTIONS:
            self.found[action].set(keys.get(action, "not found"))

    # ------------------------------------------------------- install and update
    def _installed(self) -> bool:
        from .install_core import SETTINGS_FILENAME, installed_dir
        if ROOT_DIR == installed_dir().resolve() and (ROOT_DIR / SETTINGS_FILENAME).is_file():
            return True
        messagebox.showinfo("Install PriestBot first", "Run install_windows.bat once.", parent=self.root)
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
            messagebox.showwarning("Pause first", "Pause the bot first.", parent=self.root)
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
                message = "Addon installed. Type /reload in WoW." if done else "The addon was not installed. See update.log."
            except Exception as exc:
                message = f"The addon was not installed: {exc}"
            self.events.put(("log", message))
        threading.Thread(target=work, daemon=True).start()

    def change_addon_folder(self) -> None:
        if not self._installed():
            return
        from .install_core import load_settings, save_settings
        settings = load_settings(ROOT_DIR)
        chosen = filedialog.askdirectory(title="Choose the Interface/AddOns folder", parent=self.root)
        if chosen:
            settings.update(addons_dir=chosen, addon_pending=True)
            save_settings(ROOT_DIR, settings)
            self.log(f"AddOns folder: {chosen}. Now click 'Install or repair the addon'.")

    def recreate_shortcut(self) -> None:
        if self._installed():
            from .install_core import create_desktop_shortcut
            try:
                create_desktop_shortcut(ROOT_DIR)
            except Exception as exc:
                self.log(f"Shortcut failed: {exc}")

    def close(self) -> None:
        self.stop.set()
        if self.listener:
            self.listener.stop()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
