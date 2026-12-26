"""A walked route: recording it, and the way along it from end to end and back."""
from __future__ import annotations

from math import atan2, hypot, pi, tau

from .protocol import Pose

SPACING = 2.0        # yards between recorded points
MAX_JUMP = 12.0      # a bigger gap is a teleport, not walking
MIN_LENGTH = 15.0
MAX_POINTS = 5000
REACHED = 2.5
AHEAD = 5.0          # walk towards a point this far along, for a smooth line
MAX_AWAY = 45.0      # do not walk back to the route from further away


def angle_to(pose: Pose, x: float, y: float) -> float:
    """How far to turn to look at a point. Positive is left."""
    return (atan2(y - pose.y, x - pose.x) - pose.facing + pi) % tau - pi


def usable(route: dict) -> bool:
    return isinstance(route, dict) and len(route.get("points") or ()) >= 2 and "map" in route


def length(route: dict) -> float:
    points = route.get("points") or []
    return sum(hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:]))


class Recorder:
    """Collects points while the player walks."""

    def __init__(self):
        self.map: int | None = None
        self.points: list[list[float]] = []

    @property
    def route(self) -> dict:
        return {"map": self.map, "points": self.points}

    def add(self, pose: Pose) -> None:
        if self.map is None:
            self.map = pose.map_id
        if pose.map_id != self.map:
            raise ValueError("You entered another zone. A route must stay in one.")
        if self.points:
            gap = hypot(pose.x - self.points[-1][0], pose.y - self.points[-1][1])
            if gap < SPACING:
                return
            if gap > MAX_JUMP:
                raise ValueError("Your position jumped, so the way between is unknown.")
        if len(self.points) >= MAX_POINTS:
            raise ValueError("The route is too long.")
        self.points.append([round(pose.x, 1), round(pose.y, 1)])

    def finish(self) -> dict:
        if length(self.route) < MIN_LENGTH:
            raise ValueError(f"The route is too short. Walk at least {MIN_LENGTH:.0f} yards.")
        return self.route


class Follower:
    """Chooses the next point of the route to walk to."""

    def __init__(self, route: dict):
        self.map, self.points = route["map"], route["points"]
        self.at: int | None = None
        self.step = 1

    def _distance(self, pose: Pose, i: int) -> float:
        return hypot(self.points[i][0] - pose.x, self.points[i][1] - pose.y)

    def rejoin(self) -> None:
        """After a fight, continue from the nearest point in the same direction."""
        self.at = None

    def aim(self, pose: Pose) -> tuple[float, float]:
        if pose.map_id != self.map:
            raise ValueError("Your patrol route is in another zone.")
        if self.at is None:
            self.at = min(range(len(self.points)), key=lambda i: self._distance(pose, i))
            if self._distance(pose, self.at) > MAX_AWAY:
                self.at = None
                raise ValueError("You are too far from your patrol route.")
        # A corner may be passed on the inside, so also accept being closer to a later point.
        ahead = range(self.at, self.at + 6 * self.step, self.step)
        self.at = min((i for i in ahead if 0 <= i < len(self.points)),
                      key=lambda i: self._distance(pose, i))
        if not 0 <= self.at + self.step < len(self.points) and self._distance(pose, self.at) <= REACHED:
            self.step = -self.step
        goal, ahead = self.at, 0.0
        while 0 <= goal + self.step < len(self.points):
            a, b = self.points[goal], self.points[goal + self.step]
            ahead += hypot(b[0] - a[0], b[1] - a[1])
            if ahead > AHEAD:
                break
            goal += self.step
        return tuple(self.points[goal])
