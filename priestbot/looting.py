"""Getting the loot from the last kill, also when the body lies further away.

WoW does most of the work: while a body is selected, the addon switches
click-to-move on, and then "Interact With Target" walks to the body and opens it.
If that does not move the character, it walks the way the enemy was last seen
and keeps trying.
"""
from __future__ import annotations

from math import cos, hypot, sin

from .config import Config
from .movement import NEVER, Decision, Mover
from .patrol import angle_to
from .protocol import Pose, State

GIVE_UP_S = 25.0
OPEN_LIMIT_S = 15.0
ANSWER_S = 1.0        # for the window to open or the character to start walking
STUCK_S = 1.5
FARTHEST = 40.0       # yards
WALKING_PRESS_S = .5


class Looter:
    def __init__(self, cfg: Config, mover: Mover):
        self.cfg, self.mover = cfg, mover
        self.game_walks = False   # WoW itself is walking us to the body
        self.seen: float | None = None  # direction in which the enemy was last seen
        self.finish()

    def finish(self) -> None:
        self.killed_at = NEVER
        self.presses = 0
        self.on_foot = False      # we walk, not the game
        self.pressed_at = NEVER
        self.active_at = NEVER    # last sign that the press did something
        self.opened_at: float | None = None
        self.last_pose: Pose | None = None
        self.start: Pose | None = None
        self.heading = 0.0

    def killed(self, s: State, now: float) -> None:
        self.finish()
        self.killed_at = now  # may be called twice for one kill, so `seen` stays
        self.start = s.pose
        if s.pose:
            self.heading = s.pose.facing if self.seen is None else self.seen

    @property
    def waiting(self) -> bool:
        return self.killed_at != NEVER

    def step(self, s: State, can, can_walk: bool, now: float) -> Decision | None:
        """The next thing to do for the loot, or None when there is nothing left to do."""
        if not self.waiting:
            return None
        if s.loot_open:
            self.game_walks = False
            if self.opened_at is None:
                self.opened_at = now
            if now - self.opened_at < OPEN_LIMIT_S:
                return Decision(None, "Looting")
            return self._give_up()
        if (not self.cfg.loot or not s.loot_rules or s.loot_blocked
                or now - self.killed_at > GIVE_UP_S):
            return self._give_up()
        if s.target_exists is False:
            if can("last_target") and can("interact"):
                return Decision("last_target", "Selecting the body to loot")
            return self._give_up()
        if not (s.target_exists and s.target_dead) or not can("interact"):
            return self._give_up()  # something alive is selected, or a key is missing
        if self.on_foot:
            return self._walk(s, can, now)
        return self._interact(s, can_walk, now)

    def _interact(self, s: State, can_walk: bool, now: float) -> Decision | None:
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
        if self.cfg.loot_walk and can_walk and self.start and s.pose and s.pose.map_id == self.start.map_id:
            self.on_foot = True
            self.mover.new_target()
            return Decision(None, "Walking to the body")
        return self._give_up()

    def _press(self, now: float, walk: bool = False) -> Decision:
        self.presses += 1
        self.pressed_at = self.active_at = now
        return Decision("interact", "Walking to the body" if walk else "Looting", walk=walk)

    def _walk(self, s: State, can, now: float) -> Decision | None:
        """Walk the way the enemy was last seen, trying the key on the way."""
        if s.pose is None or hypot(s.pose.x - self.start.x, s.pose.y - self.start.y) > FARTHEST:
            return self._give_up()
        if now >= self.mover.settled_at and now - self.pressed_at >= WALKING_PRESS_S and self.mover.spot:
            return self._press(now, walk=True)
        far = FARTHEST + 10
        angle = angle_to(s.pose, self.start.x + cos(self.heading) * far, self.start.y + sin(self.heading) * far)
        return self.mover.steer(s, angle, now, "Walking to the body", can) or self._give_up()

    def _give_up(self) -> None:
        self.finish()

    def stop_walking(self, keys) -> Decision | None:
        """Any movement key ends the walk the game started."""
        if not self.game_walks:
            return None
        self.game_walks = False
        if "forward" in keys and "+" not in keys["forward"]:
            return Decision("forward", "Stopping", seconds=.05)
        return None
