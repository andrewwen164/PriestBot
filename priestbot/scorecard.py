"""How well a session went, in numbers that can be compared between versions."""
from __future__ import annotations

from .problems import left_behind
from .recording import Pause, Tick

LONGEST_LOOK_S = 1.0   # a bigger gap between two events counts only this much
COMPARE_WITH = 5       # sessions
MIN_MINUTES = 5.0      # shorter sessions say little
REST = ("Resting", "Mana is low", "Health is low", "Eating for Well Fed")


class Scorecard:
    def __init__(self):
        self.last = None
        self.seconds = dict.fromkeys(("fighting", "resting", "looting", "searching", "paused"), 0.0)
        self.idle = 0.0       # of the fighting: an enemy is there and nothing is being cast
        self.kills = self.looted = self.left = self.deaths = 0
        self.lowest = 1.0
        self.problems: dict[str, int] = {}

    def problem(self, kind: str) -> None:
        self.problems[kind] = self.problems.get(kind, 0) + 1

    def see(self, event) -> None:
        if not isinstance(event, (Tick, Pause)):
            return
        old, self.last = self.last, event
        if old is not None:
            self._time(old, min(LONGEST_LOOK_S, (event.ms - old.ms) / 1000))
        if isinstance(event, Pause):
            return
        s = event.state
        self.lowest = min(self.lowest, s.hp)
        self.kills += event.killed
        if isinstance(old, Tick):
            self.looted += s.loot_seq != old.state.loot_seq
            self.left += left_behind(old, event)
            self.deaths += s.player_dead and not old.state.player_dead

    def _time(self, event, seconds: float) -> None:
        if isinstance(event, Pause):
            self.seconds["paused"] += seconds
            return
        s = event.state
        reason = event.decision.reason if event.decision else ""
        if s.combat:
            self.seconds["fighting"] += seconds
            alive = s.target_exists and not s.target_dead
            if alive and not (s.gcd or s.casting or s.channeling or s.wanding):
                self.idle += seconds
        elif reason in REST or s.drinking or s.eating:
            self.seconds["resting"] += seconds
        elif event.bodies or s.loot_open:
            self.seconds["looting"] += seconds
        else:
            self.seconds["searching"] += seconds

    def result(self) -> dict:
        playing = sum(self.seconds.values()) - self.seconds["paused"]
        fighting = self.seconds["fighting"]
        return {
            "minutes": round(playing / 60, 1),
            "kills": self.kills,
            "kills_per_hour": round(self.kills * 3600 / playing, 1) if playing else 0,
            "looted": self.looted, "left_behind": self.left, "deaths": self.deaths,
            "lowest_health": round(self.lowest, 2),
            "seconds_per_fight": round(fighting / self.kills, 1) if self.kills else None,
            "idle_in_fights": round(self.idle / fighting, 3) if fighting else 0,
            "time": {name: round(value) for name, value in self.seconds.items()},
            "problem_counts": self.problems,
        }


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def describe(result: dict, earlier: list[dict] = ()) -> str:
    """One line for the log and the Sessions screen. `earlier` holds the sessions before it."""
    parts = [f"{result['minutes']:.0f} min", _count(result["kills"], "kill", "kills")]
    if result["minutes"] >= MIN_MINUTES:
        speed = f"{result['kills_per_hour']:.0f} per hour"
        before = [e["kills_per_hour"] for e in earlier if e["minutes"] >= MIN_MINUTES][:COMPARE_WITH]
        if before:
            speed += f" (before: {sum(before) / len(before):.0f})"
        parts.append(speed)
    parts.append(f"{result['looted']} looted")
    if result["left_behind"]:
        parts.append(f"{result['left_behind']} left")
    if result["deaths"]:
        parts.append(_count(result["deaths"], "death", "deaths"))
    parts.append(_count(sum(result["problem_counts"].values()), "problem", "problems"))
    return ", ".join(parts)
