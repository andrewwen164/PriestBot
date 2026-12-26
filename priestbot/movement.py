"""Turning and walking. Pure logic, used by the engine.

Every decision here either turns for a measured moment or keeps the forward key
held for as long as the engine keeps saying so. When nothing is said, the key is
released, so the character never walks on by itself.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import hypot, pi, radians
from typing import Callable

from .protocol import State

TURN_SPEED = pi          # radians per second with the turn keys
SETTLE_S = .15           # until a turn shows up in the next reading
LOOK_ANGLE = radians(60)
LOOKS = 6                # a full circle
WALK_LIMIT_S = 10.0      # about 70 yards
STUCK_S = 1.2
MAX_JUMPS = 3
MAX_SPINS = 12           # turns without getting anywhere
AHEAD = radians(7)       # close enough to straight ahead
WIDE = radians(40)       # stand still while turning further than this
NEVER = float("-inf")


@dataclass(frozen=True)
class Decision:
    action: str | None
    reason: str
    stop: bool = False
    walk: bool = False      # keep the forward key held
    seconds: float = 0.0    # how long to hold a turn key


class Mover:
    def __init__(self, look: Callable[[], float | None]):
        self.look = look     # angle to the target's nameplate, or None if it is not visible
        self.settled_at = NEVER
        self.jumps = 0
        self.spot = None     # (x, y, time) of the last real progress
        self.new_target()

    def new_target(self) -> None:
        self.started: float | None = None
        self.looks = 0
        self.missing_since: float | None = None
        self.halt()

    def halt(self) -> None:
        self.spot, self.jumps, self.spins = None, 0, 0

    def turn(self, angle: float, now: float, reason: str, walk: bool = False) -> Decision:
        seconds = min(.5, max(.03, abs(angle) / TURN_SPEED))
        self.settled_at = now + seconds + SETTLE_S
        return Decision("turn_left" if angle > 0 else "turn", reason, walk=walk, seconds=seconds)

    def steer(self, s: State, angle: float, now: float, reason: str, can) -> Decision | None:
        """Walk in a direction. None means it does not get anywhere."""
        wide = abs(angle) > WIDE
        if now < self.settled_at:
            return Decision(None, reason, walk=not wide)
        if wide:
            self.spot = None
            self.spins += 1
            if self.spins > MAX_SPINS:
                return None
            return self.turn(angle, now, reason)
        if s.pose is not None:
            here = (s.pose.x, s.pose.y)
            if self.spot is None:
                self.spot = (*here, now)
            elif hypot(here[0] - self.spot[0], here[1] - self.spot[1]) > 2:
                self.spot, self.jumps, self.spins = (*here, now), 0, 0
            elif now - self.spot[2] > STUCK_S:
                if self.jumps >= MAX_JUMPS or not can("jump"):
                    return None
                self.jumps += 1
                self.spot = (*here, now)
                return Decision("jump", "Jumping over something in the way", walk=True)
        if abs(angle) > AHEAD:
            return self.turn(angle, now, reason, walk=True)
        return Decision(None, reason, walk=True)

    def approach(self, s: State, now: float, can) -> Decision | None:
        """Walk to the target until it is in range. None means it cannot be reached."""
        if self.started is None:
            self.started = now
        if now - self.started > WALK_LIMIT_S:
            return None
        if now < self.settled_at:
            return Decision(None, "Walking to the target", walk=self.spot is not None)
        angle = self.look()
        if angle is None:
            if self.missing_since is None:
                self.missing_since = now
            if now - self.missing_since < .3:
                return Decision(None, "Looking for the target")
            if self.looks >= LOOKS:
                return None
            self.looks += 1
            self.spot = None
            return self.turn(LOOK_ANGLE, now, "Looking for the target")
        self.missing_since = None
        return self.steer(s, angle, now, "Walking to the target", can)
