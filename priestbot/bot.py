"""Connects the screen reader, the rotation and the keyboard."""
from __future__ import annotations

import threading
import time
from typing import Callable

from .config import Config
from .engine import ShadowEngine
from .keybindings import ACTION_LABELS, normalize_binding
from .protocol import ACTIONS, BridgeNotFound, State
from .setup_check import Setup

POLL_S = .04
FROZEN_S = 2.0      # the addon changes its heartbeat about 30 times a second
LOST_STOP_S = 30.0
TURN_S = .2


class KeyMap:
    """Keys the addon found on the action bars, plus any typed in by hand."""

    def __init__(self, manual: dict[str, str], found: dict[str, str | None] | None = None):
        self.manual = manual  # shared with the settings, so a change applies at once
        self.found: dict[str, str | None] = dict(found or {})

    def learn(self, state: State) -> None:
        key = state.key
        if key is not None:
            try:
                key = normalize_binding(key)
            except ValueError:
                key = None  # for example a system shortcut
        self.found[state.key_action] = key

    @property
    def complete(self) -> bool:
        """The addon sends one key at a time; True once all have arrived."""
        return len(self.found) == len(ACTIONS)

    def all(self) -> dict[str, str]:
        return {**{a: k for a, k in self.found.items() if k}, **self.manual}


class Bot:
    """Runs the rotation until `stop` is set or the engine says to stop.

    `read` returns a State, `send(action, key)` presses a key, `focused` says
    whether keys can reach the game, `emit(kind, value)` reports to the window.
    """

    def __init__(self, cfg: Config, read: Callable[[], State], send: Callable[[str, str], None],
                 focused: Callable[[], bool], emit: Callable[[str, object], None],
                 live: bool, stop: threading.Event | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 found: dict[str, str | None] | None = None):
        self.read, self.send, self.focused, self.emit = read, send, focused, emit
        self.live, self.clock = live, clock
        self.stop = stop or threading.Event()
        self.engine = ShadowEngine(cfg)
        self.keys = KeyMap(cfg.keys, found)
        self.announced = False
        self.bags_full = False
        self.suggested: str | None = None
        self.lost_since: float | None = None
        self.lost_logged = False
        self.beat: int | None = None
        self.beat_at = 0.0

    def run(self) -> None:
        while not self.stop.is_set():
            if not self.step():
                break
            self.stop.wait(POLL_S)

    def _pause(self, reason: str) -> bool:
        self.engine.pause()
        self.emit("status", "Paused: " + reason)
        return True

    def step(self) -> bool:
        """One look at the game and at most one key. False means stop."""
        if not self.focused():
            self.lost_since = None
            return self._pause("click on the WoW window to continue")
        try:
            state = self.read()
        except BridgeNotFound as exc:
            return self._lost(str(exc))
        now = self.clock()
        if state.heartbeat != self.beat:
            self.beat, self.beat_at = state.heartbeat, now
        elif now - self.beat_at > FROZEN_S:
            return self._lost("The PriestBridge strip stopped updating")
        self.lost_since = None
        self.keys.learn(state)
        keys = self.keys.all()
        self.emit("state", (state, keys))
        if not self.keys.complete:
            self.emit("status", "Reading your action bars")
            return True
        if not self.announced:
            self.announced = True
            missing = [ACTION_LABELS[a] for a in ACTIONS if a not in keys]
            if missing:
                self.emit("log", "No key found for: " + ", ".join(missing))
            if self.live and "next_target" not in keys:
                self.emit("log", "Bind a key to Target Nearest Enemy, or the bot cannot pick targets.")
        decision = self.engine.decide(state, keys, now)
        if state.loot_blocked and not self.bags_full:
            self.emit("log", "Some loot was left behind. Your bags are probably full. Looting waits until they change.")
        self.bags_full = state.loot_blocked
        if decision.stop:
            if state.player_dead and self.live:
                self.emit("died", None)
            self.emit("log", "Stopped: " + decision.reason)
            self.emit("status", "Stopped: " + decision.reason)
            return False
        if decision.action is None:
            self.emit("status", decision.reason)
            return True
        label = ACTION_LABELS[decision.action]
        self.emit("status", f"{label}: {decision.reason}")
        if self.live:
            # The panic key may have been hit while we were deciding.
            if self.stop.is_set() or not self.focused():
                return True
            self.engine.pressed(decision.action, state, now)
            self.send(decision.action, keys[decision.action])
            self.emit("log", f"{label} [{keys[decision.action]}]: {decision.reason}")
        elif decision.action != self.suggested:
            self.suggested = decision.action
            self.emit("log", f"Would press {label} [{keys[decision.action]}]: {decision.reason}")
        return True

    def _lost(self, reason: str) -> bool:
        now = self.clock()
        if self.lost_since is None:
            self.lost_since, self.lost_logged = now, False
        if now - self.lost_since > 1 and not self.lost_logged:
            self.lost_logged = True
            self.emit("log", reason)
        if now - self.lost_since > LOST_STOP_S:
            self.emit("log", "Stopped: the addon strip did not come back")
            self.emit("status", "Stopped: the addon strip did not come back")
            return False
        return self._pause(reason)


class Watcher:
    """While the bot is idle, checks whether WoW and the addon are ready."""

    def __init__(self, cfg: Config, read: Callable[[], State], game_open: Callable[[], bool],
                 addon_current: Callable[[], bool], loot_rules: Callable[[], int],
                 clock: Callable[[], float] = time.monotonic):
        self.read, self.game_open, self.addon_current = read, game_open, addon_current
        self.loot_rules, self.clock = loot_rules, clock
        self.keys = KeyMap(cfg.keys)
        self.setup = Setup()
        self.state: State | None = None
        self.checked_at = float("-inf")
        self.beat: int | None = None
        self.beat_at = 0.0

    def look(self) -> float:
        """Update `setup` and `state`. Returns how long to wait before looking again."""
        now = self.clock()
        game, addon = self.setup.game_open, self.setup.addon_current
        if now - self.checked_at >= 2:
            self.checked_at = now
            game, addon = self.game_open(), self.addon_current()
        try:
            state = self.read()
            if state.heartbeat != self.beat:
                self.beat, self.beat_at = state.heartbeat, now
            elif now - self.beat_at > FROZEN_S:
                raise BridgeNotFound("The addon strip stopped updating")
        except BridgeNotFound as exc:
            self.state = None
            self.keys.found.clear()
            self.setup = Setup(game, addon, str(exc))
            return 1.5  # searching the whole desktop is slow, so do it rarely
        self.state = state
        self.keys.learn(state)
        self.setup = Setup(True, addon, None, self.keys.all() if self.keys.complete else None,
                           state.loot_rules == self.loot_rules())
        return .08
