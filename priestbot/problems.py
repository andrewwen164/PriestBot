"""Notices when something goes wrong. Pure logic: it sees only the recorded events, so it
finds the same problems while playing and later in a recording.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from math import hypot, pi, tau

from .keybindings import ACTION_LABELS
from .movement import TURN_SPEED
from .recording import Pause, Tick

QUIET_S = 4.0            # in a fight without casting anything
SPIN = tau               # and a full circle turned in that time
IDLE_S = 8.0
HURT = .03
BLIND_S = 3.0
STUCK_S = 4.0
STUCK_YARDS = 2.0
SAME_ERROR = 4           # times
SAME_ERROR_S = 15.0
REST_TRIES = 3           # presses of the drink or food key without sitting down
REST_ANSWER_S = 2.5
AGAIN_S = 60.0           # before the same kind is reported again
ERROR_TEXT = {"range": "out of range", "los": "no line of sight", "facing": "not facing the target",
              "resist": "resisted", "mana": "not enough mana"}


@dataclass(frozen=True)
class Problem:
    kind: str
    text: str


class Spotter:
    def __init__(self, live: bool = True):
        self.live = live   # in practice the player decides what happens
        self.last: Tick | None = None
        self.reported: dict[str, int] = {}
        self.blind_since: int | None = None
        self.errors: deque = deque()
        self.press: tuple[str, int] | None = None
        self.rest_presses = {"drink": [], "food": []}
        self.walk_from = None    # (x, y, ms) while the forward key is held
        self._calm(0, 1.0)

    def _calm(self, ms: int, hp: float) -> None:
        """Something useful happens, so start counting again."""
        self.quiet_from, self.quiet_hp = ms, hp
        self.turned = self.faced = 0.0

    def see(self, event) -> list[Problem]:
        if isinstance(event, Tick):
            found = self._tick(event)
        elif isinstance(event, Pause):
            found = self._pause(event)
        else:
            return []
        new = []
        for problem in found:
            if event.ms - self.reported.get(problem.kind, -10 ** 9) >= AGAIN_S * 1000:
                self.reported[problem.kind] = event.ms
                new.append(problem)
        return new

    def _pause(self, p: Pause) -> list[Problem]:
        self.last = self.walk_from = None
        if not p.blind:
            self.blind_since = None
            return []
        if self.blind_since is None:
            self.blind_since = p.ms
        if p.ms - self.blind_since < BLIND_S * 1000:
            return []
        if "/reload" in p.reason:
            return [Problem("old addon", p.reason)]
        return [Problem("blind", f"Could not see the game: {p.reason}")]

    def _tick(self, t: Tick) -> list[Problem]:
        old, self.last, self.blind_since = self.last, t, None
        d = t.decision
        found = []
        if d and d.stop:
            found.append(Problem("death", "You died") if t.state.player_dead or t.state.hp <= 0
                         else Problem("stopped", f"Stopped by itself: {d.reason}"))
        if old is None:
            self._calm(t.ms, t.state.hp)
            return found if self.live else []
        if not self.live:
            return []
        found += self._fight(old, t) + self._walking(t) + self._loot(old, t) + self._errors(old, t) + self._rest(t)
        return found

    def _fight(self, old: Tick, t: Tick) -> list[Problem]:
        s = t.state
        busy = s.gcd or s.casting or s.channeling or s.wanding or s.success_seq != old.state.success_seq
        if busy or s.typing or not s.combat or s.player_dead:
            self._calm(t.ms, s.hp)
            return []
        # Count the turns both ways, because either may be unknown.
        if t.pressed in ("turn", "turn_left"):
            self.turned += t.decision.seconds * TURN_SPEED if t.decision else 0
        if s.pose and old.state.pose:
            self.faced += abs((s.pose.facing - old.state.pose.facing + pi) % tau - pi)
        quiet = (t.ms - self.quiet_from) / 1000
        attacked = s.attackers or self.quiet_hp - s.hp >= HURT
        if not attacked or quiet < QUIET_S:
            return []
        if max(self.turned, self.faced) >= SPIN:
            return [Problem("spinning", f"Turned in place for {quiet:.0f} seconds while an enemy attacked")]
        if quiet >= IDLE_S:
            doing = f" It said: {t.decision.reason}" if t.decision else ""
            return [Problem("idle in fight", f"Did nothing for {quiet:.0f} seconds while an enemy attacked.{doing}")]
        return []

    def _walking(self, t: Tick) -> list[Problem]:
        pose = t.state.pose
        if not (t.decision and t.decision.walk and pose):
            self.walk_from = None
            return []
        if self.walk_from is None or hypot(pose.x - self.walk_from[0], pose.y - self.walk_from[1]) > STUCK_YARDS:
            self.walk_from = (pose.x, pose.y, t.ms)
        if t.ms - self.walk_from[2] < STUCK_S * 1000:
            return []
        return [Problem("stuck", f"Walked without getting anywhere: {t.decision.reason}")]

    def _loot(self, old: Tick, t: Tick) -> list[Problem]:
        found = []
        if t.state.loot_blocked and not old.state.loot_blocked:
            found.append(Problem("bags full", "An item did not fit. Your bags are probably full"))
        if left_behind(old, t):
            found.append(Problem("missed loot", "Left a body without looting it"))
        return found

    def _errors(self, old: Tick, t: Tick) -> list[Problem]:
        s, found = t.state, []
        if s.error_seq != old.state.error_seq and self.press and t.ms - self.press[1] < 2000:
            self.errors.append((t.ms, self.press[0], s.error))
            while t.ms - self.errors[0][0] > SAME_ERROR_S * 1000:
                self.errors.popleft()
            same = [e for e in self.errors if e[1:] == self.errors[-1][1:]]
            if len(same) >= SAME_ERROR:
                self.errors.clear()
                label, why = ACTION_LABELS.get(self.press[0], self.press[0]), ERROR_TEXT.get(s.error, "failed")
                found.append(Problem("same error", f"{label} failed {len(same)} times in a row: {why}"))
        if t.pressed:
            self.press = (t.pressed, t.ms)
        return found

    def _rest(self, t: Tick) -> list[Problem]:
        found = []
        for action, sitting in (("drink", t.state.drinking), ("food", t.state.eating)):
            presses = self.rest_presses[action]
            if sitting or t.state.combat:
                presses.clear()
            if t.pressed == action:
                presses.append(t.ms)
            if len(presses) >= REST_TRIES and t.ms - presses[-1] >= REST_ANSWER_S * 1000:
                presses.clear()
                found.append(Problem(f"no {action}", f"Pressed {ACTION_LABELS[action]} {REST_TRIES} times and nothing "
                                                     "happened. You may have run out"))
        return found


def left_behind(old: Tick, t: Tick) -> int:
    """How many bodies the bot gave up on since the last look."""
    if t.state.loot_seq != old.state.loot_seq or t.state.target_loot is False:
        return 0  # looted, or there was nothing on it
    return max(0, old.bodies + t.killed - t.bodies)
