"""Getting the loot from your kills, also when a body lies further away.

The last kill can be selected. While it is, the addon switches click-to-move on, and
"Interact With Target" walks to the body and opens it. If that does not move the
character, it walks the way the enemy was last seen and keeps trying.

When the next enemy attacks at once, the body before it can no longer be selected.
PriestBot remembers where it fell and goes back after the fight. There the same key
opens the nearest body, because the addon switches on WoW's own Interact Key.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import cos, hypot, sin

from .config import Config
from .movement import NEVER, Decision, Mover
from .patrol import angle_to
from .protocol import Pose, State

GIVE_UP_S = 25.0
OLD_GIVE_UP_S = 15.0  # for a body that cannot be selected
FORGET_S = 120.0
OPEN_LIMIT_S = 15.0
ANSWER_S = 1.0        # for the window to open or the character to start walking
STUCK_S = 1.5
FARTHEST = 40.0       # yards
WALKING_PRESS_S = .5
EMPTY_S = 1.0         # WoW needs a moment to say whether a body holds anything
SAME_KILL_S = 2.0
MAX_MISSES = 3        # old bodies in a row without loot, then only the last kill counts


@dataclass
class Body:
    pose: Pose | None     # where we stood
    heading: float        # and the direction of the enemy
    at: float
    old: bool = False     # another fight followed, so it cannot be selected any more


class Looter:
    def __init__(self, cfg: Config, mover: Mover):
        self.cfg, self.mover = cfg, mover
        self.game_walks = False   # WoW itself is walking us to the body
        self.seen: float | None = None  # direction in which the enemy was last seen
        self.killed_at = NEVER
        self.misses = 0
        self.bodies: list[Body] = []  # the last one is next
        self._start_over(NEVER)

    def _start_over(self, now: float) -> None:
        self.began = self.stepped_at = now
        self.presses = 0
        self.on_foot = False      # we walk, not the game
        self.there = False        # back at the place of an old fight
        self.pressed_at = NEVER
        self.active_at = NEVER    # last sign that the press did something
        self.opened_at: float | None = None
        self.last_pose: Pose | None = None

    def killed(self, s: State, now: float) -> None:
        # A wand that is still firing can make one kill look like two.
        if self.bodies and now - self.bodies[-1].at < SAME_KILL_S:
            return
        for body in self.bodies:
            body.old = True
        self.bodies = [b for b in self.bodies if self.cfg.loot_walk and b.pose and self.misses < MAX_MISSES]
        heading = 0.0
        if s.pose:
            heading = s.pose.facing if self.seen is None else self.seen
        self.bodies.append(Body(s.pose, heading, now))
        self.killed_at = now
        self._start_over(now)

    def looted(self) -> None:
        """A loot window closed."""
        if self.bodies:
            self.bodies.pop()
        self.misses = 0
        self._start_over(NEVER)

    @property
    def waiting(self) -> bool:
        return bool(self.bodies)

    def step(self, s: State, can, can_walk: bool, rested: bool, now: float) -> Decision | None:
        """The next thing to do for the loot, or None when there is nothing to do now."""
        while self.bodies:
            if now - self.stepped_at > 1:  # a fight or a rest came in between
                self._start_over(now)
            self.stepped_at = now
            body = self.bodies[-1]
            if s.loot_open:
                self.game_walks = False
                if self.opened_at is None:
                    self.opened_at = now
                if now - self.opened_at < OPEN_LIMIT_S:
                    return Decision(None, "Looting")
            elif not self.cfg.loot or not s.loot_rules or s.loot_blocked or not can("interact"):
                self.bodies.clear()
                return None
            elif s.target_exists and not s.target_dead:
                body.old = True  # something alive is selected, so fight first
                return None
            elif body.old and not rested:
                self.stepped_at = NEVER  # resting does not count as looking
                return None
            elif now - self.began <= (OLD_GIVE_UP_S if body.old else GIVE_UP_S) and now - body.at < FORGET_S:
                decision = self._go_back(s, body, can, can_walk, now) if body.old else self._last_kill(
                    s, body, can, can_walk, now)
                if decision:
                    return decision
            self._give_up(body)
        return None

    def _give_up(self, body: Body) -> None:
        self.misses += body.old
        self.bodies.remove(body)
        if self.misses >= MAX_MISSES:
            self.bodies = [b for b in self.bodies if not b.old]
        self._start_over(NEVER)

    def _last_kill(self, s: State, body: Body, can, can_walk: bool, now: float) -> Decision | None:
        if s.target_exists is False:
            return Decision("last_target", "Selecting the body to loot") if can("last_target") else None
        if s.target_loot is False:
            return Decision(None, "Looting") if now - body.at < EMPTY_S else None  # nothing on it
        if self.on_foot:
            return self._walk(s, body, can, now)
        return self._interact(s, body, can_walk, now)

    def _go_back(self, s: State, body: Body, can, can_walk: bool, now: float) -> Decision | None:
        if not self.on_foot:
            if self.pressed_at == NEVER:
                return self._press(now)  # it may lie right here
            if now - self.pressed_at < ANSWER_S:
                return Decision(None, "Looting")
            if not self._start_walking(s, body, can_walk):
                return None
        return self._walk(s, body, can, now)

    def _interact(self, s: State, body: Body, can_walk: bool, now: float) -> Decision | None:
        """Press the key and watch what the game does with it."""
        if self.pressed_at == NEVER:
            return self._press(now)
        moved = (s.pose and self.last_pose
                 and hypot(s.pose.x - self.last_pose.x, s.pose.y - self.last_pose.y) > .5)
        if moved or (s.moving and s.pose is None):
            self.active_at = now
            self.game_walks = self.cfg.loot_walk
        if moved or self.last_pose is None:
            self.last_pose = s.pose
        if now - self.active_at < (STUCK_S if s.moving else ANSWER_S):
            return Decision(None, "Walking to the body" if self.game_walks else "Looting")
        if self.presses < 2:
            return self._press(now)
        if self._start_walking(s, body, can_walk):
            return Decision(None, "Walking to the body")
        return None

    def _start_walking(self, s: State, body: Body, can_walk: bool) -> bool:
        self.on_foot = bool(self.cfg.loot_walk and can_walk and body.pose and s.pose
                            and s.pose.map_id == body.pose.map_id)
        self.mover.new_target()
        return self.on_foot

    def _press(self, now: float, walk: bool = False) -> Decision:
        self.presses += 1
        self.pressed_at = self.active_at = now
        return Decision("interact", "Walking to the body" if walk else "Looting", walk=walk)

    def _walk(self, s: State, body: Body, can, now: float) -> Decision | None:
        """Walk the way the enemy was last seen, trying the key on the way."""
        if s.pose is None:
            return None
        away = hypot(s.pose.x - body.pose.x, s.pose.y - body.pose.y)
        if away > (FARTHEST if self.there or not body.old else 2 * FARTHEST):
            return None
        if now >= self.mover.settled_at and now - self.pressed_at >= WALKING_PRESS_S and self.mover.spot:
            return self._press(now, walk=True)
        self.there = self.there or not body.old or away < 3
        if self.there:
            far = FARTHEST + 10
            x, y = body.pose.x + cos(body.heading) * far, body.pose.y + sin(body.heading) * far
        else:
            x, y = body.pose.x, body.pose.y
        return self.mover.steer(s, angle_to(s.pose, x, y), now, "Walking to the body", can)

    def stop_walking(self, keys) -> Decision | None:
        """Any movement key ends the walk the game started."""
        if not self.game_walks:
            return None
        self.game_walks = False
        if "forward" in keys and "+" not in keys["forward"]:
            return Decision("forward", "Stopping", seconds=.05)
        return None
