"""Plays a recorded session to the current version and shows where it decides differently.

    python -m priestbot.replay recordings/2026-12-26_22-05-51 [more sessions]

The recording cannot react to a new decision: it goes on with what really happened. So
this shows what the new version would have done at each moment, not how the fight would
have ended.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import sys

from . import __version__
from .config import Config
from .engine import ShadowEngine
from .input_control import FocusLost
from .movement import Decision
from .problems import Problem, Spotter
from .recording import FOCUS_LOST, Note, Pause, Tick, read
from .scorecard import Scorecard, describe

LOOK_AGE_MS = 1000     # how long an answer about the nameplate stays usable
LASTING_MS = 300       # a shorter difference is only timing
BEFORE_MS = 10_000     # of a problem, that is where its cause is


@dataclass
class Difference:
    """A stretch of time in which the two versions wanted something else."""
    begin: int
    end: int
    then: Counter = field(default_factory=Counter)
    now: Counter = field(default_factory=Counter)


@dataclass
class Replay:
    header: dict
    begin: int = 0
    ticks: int = 0
    different: int = 0
    guessed: int = 0     # looks for the nameplate that the recording has no answer to
    differences: list[Difference] = field(default_factory=list)
    problems: list[tuple[int, Problem]] = field(default_factory=list)  # found by today's rules
    noted: list[Note] = field(default_factory=list)                    # found or marked while playing
    score: dict = field(default_factory=dict)

    def near(self, ms: int) -> list[Difference]:
        return [d for d in self.differences if d.end >= ms - BEFORE_MS and d.begin <= ms]


class _Looks:
    """Answers the engine's question where the nameplate is, from the recording."""

    def __init__(self):
        self.answers, self.last, self.last_ms, self.ms, self.guessed = [], None, -LOOK_AGE_MS, 0, 0

    def at(self, tick: Tick) -> None:
        self.ms, self.answers = tick.ms, list(tick.looks)

    def finish(self) -> None:
        """Answers this version did not ask for are still the latest known."""
        for answer in self.answers:
            if answer != FOCUS_LOST:
                self.last, self.last_ms = answer, self.ms

    def __call__(self) -> float | None:
        if self.answers:
            answer = self.answers.pop(0)
            if answer == FOCUS_LOST:
                raise FocusLost
            self.last, self.last_ms = answer, self.ms
            return answer
        self.guessed += 1
        return self.last if self.ms - self.last_ms <= LOOK_AGE_MS else None


def words(d: Decision) -> str:
    return f"{d.action or 'wait'}{' + walk' if d.walk else ''} ({d.reason})"


def _same(a: Decision, b: Decision) -> bool:
    return (a.action, a.walk, a.stop) == (b.action, b.walk, b.stop)


def replay(path) -> Replay:
    header, events = read(Path(path))
    cfg = Config.from_dict({"version": Config.version, **header["settings"]})
    result, looks = Replay(header), _Looks()
    engine = None
    spotter, score = Spotter(header["live"]), Scorecard()
    current: Difference | None = None
    began = False
    for event in events:
        if not began:
            result.begin, began = event.ms, True
        for problem in spotter.see(event):
            result.problems.append((event.ms, problem))
            score.problem(problem.kind)
        score.see(event)
        if isinstance(event, Note):
            if event.kind == "problem":
                result.noted.append(event)
            continue
        if engine is None:
            engine = ShadowEngine(cfg, looks if header.get("moves", True) else None)
        if isinstance(event, Pause):
            engine.pause()
            current = None
            continue
        for name, value in (event.settings or {}).items():
            setattr(cfg, name, value)
        looks.at(event)
        now = event.ms / 1000
        try:
            decision = engine.decide(event.state, event.keys, now)
        except FocusLost:
            decision = None
        looks.finish()
        if event.pressed:  # the game answered this key, whatever we wanted now
            engine.pressed(event.pressed, event.state, now)
        if decision is None or event.decision is None:
            continue
        result.ticks += 1
        if _same(decision, event.decision):
            current = None
            continue
        result.different += 1
        if current is None:
            current = Difference(event.ms, event.ms)
            result.differences.append(current)
        current.end = event.ms
        current.then[words(event.decision)] += 1
        current.now[words(decision)] += 1
    result.differences = [d for d in result.differences if d.end - d.begin >= LASTING_MS]
    result.guessed, result.score = looks.guessed, score.result()
    return result


def _most(counter: Counter) -> str:
    return ", ".join(text for text, _ in counter.most_common(2))


def report(result: Replay) -> str:
    def clock(ms: int) -> str:
        seconds = (ms - result.begin) // 1000
        return f"{seconds // 60}:{seconds % 60:02d}"
    h = result.header
    lines = [f"{h['started']}  recorded with {h['version']}, replayed with {__version__}",
             "  " + describe(result.score),
             f"  {result.different} of {result.ticks} decisions differ, "
             f"in {len(result.differences)} places that last longer than a moment"]
    if result.guessed:
        lines.append(f"  {result.guessed} times this version looked for the nameplate when the old one did not")
    marked = [(n.ms, Problem(*n.text.split(": ", 1))) for n in result.noted if n.text.startswith("marked")]
    for ms, problem in sorted(result.problems + marked, key=lambda p: p[0]):
        lines.append(f"  {clock(ms)}  PROBLEM {problem.kind}: {problem.text}")
        near = result.near(ms)
        if not near:
            lines.append("         this version decides the same here")
        for d in near:
            lines.append(f"         {clock(d.begin)}-{clock(d.end)} then: {_most(d.then)}")
            lines.append(f"         {' ' * len(clock(d.begin) + clock(d.end))}  now: {_most(d.now)}")
    shown = {id(d) for ms, _ in result.problems + marked for d in result.near(ms)}
    others = [d for d in result.differences if id(d) not in shown]
    if others:
        lines.append("  Elsewhere:")
    for d in others[:20]:
        lines.append(f"  {clock(d.begin)}-{clock(d.end)} then: {_most(d.then)} | now: {_most(d.now)}")
    if len(others) > 20:
        lines.append(f"  and {len(others) - 20} more")
    return "\n".join(lines)


def main(paths: list[str]) -> None:
    if not paths:
        raise SystemExit(__doc__)
    for path in paths:
        print(report(replay(path)))


if __name__ == "__main__":
    main(sys.argv[1:])
