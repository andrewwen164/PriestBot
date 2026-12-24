"""Bounded, measured 180-first search shared by target facing and aggro.

Different from the 12-sector *no-target* camera survey. This turns the player
IN PLACE, never walks blindly, and uses fresh addon facing telemetry to know
whether the turn actually happened and whether the whole circle was covered.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import pi, radians

from .patrol import Pose, wrap


@dataclass(frozen=True)
class SweepDecision:
    action: str | None
    reason: str
    duration_s: float | None = None
    done: bool = False
    checkpoint: bool = False  # inspect/Tab now, before beginning the next arc


class WideningTargetSweep:
    # First face directly behind (180 degrees, in measured bounded pulses).
    # Then sweep around the BACKWARD heading: R10, L20, R30, L40, ...
    # Larger later arcs deliberately reach both far sides. The final
    # left-140 -> right-200 arc plus the initial half-turn covers 360 degrees
    # even if there is no visible target to stop the scan early.
    ARCS = tuple((direction, radians(angle)) for direction, angle in (
        ('turn_right', 180), ('turn_right', 10), ('turn_left', 20),
        ('turn_right', 30), ('turn_left', 40), ('turn_right', 60),
        ('turn_left', 80), ('turn_right', 110), ('turn_left', 150),
        ('turn_right', 200), ('turn_left', 260), ('turn_right', 340)))
    MAX_PULSES = 75
    MAX_SECONDS = 65.

    def __init__(self, *, label: str = 'selected-target'):
        self.label = label
        self.reset()

    def reset(self) -> None:
        self.started_at: float | None = None
        self.arc = 0
        self.arc_progress = 0.
        self.last_facing: float | None = None
        self.last_tick: int | None = None
        self.sent_at: float | None = None
        self.pulses = 0
        self.stall_count = 0

    def step(self, pose: Pose | None, now: float) -> SweepDecision:
        name = f'Widening {self.label} sweep'
        if pose is None or not pose.valid():
            return SweepDecision(None, f'{name} needs fresh player facing; no blind turn', done=True)
        if self.started_at is None:
            self.started_at = now
        if now - self.started_at > self.MAX_SECONDS or self.pulses >= self.MAX_PULSES:
            return SweepDecision(None, f'{name} exhausted bounded time/turn budget', done=True)

        if self.sent_at is not None:
            if pose.tick == self.last_tick:
                if now - self.sent_at > 1.6:
                    return SweepDecision(None, f'{name} position telemetry stopped', done=True)
                return SweepDecision(None, 'Waiting for new facing reading after sweep turn')
            delta = abs(wrap(pose.facing - self.last_facing))
            if delta < .02:
                self.stall_count += 1
                if self.stall_count >= 3:
                    return SweepDecision(None, f'{name} not changing player facing', done=True)
            else:
                self.stall_count = 0
                self.arc_progress += delta
            self.sent_at = None

        if self.arc_progress >= self.ARCS[self.arc][1] - .055:
            self.arc += 1
            self.arc_progress = 0.
            if self.arc >= len(self.ARCS):
                return SweepDecision(None, f'Full 360-degree {name} completed without target', done=True)
            return SweepDecision(None,
                f'{name} checkpoint: finished arc {self.arc}/{len(self.ARCS)}; '
                'inspect target before next turn', checkpoint=True)

        direction, arc_size = self.ARCS[self.arc]
        remaining = max(.04, arc_size - self.arc_progress)
        # A measured turn stays below pi radians per pulse, so wrapped facing
        # differences unambiguously reflect its actual angular displacement.
        pulse = max(.06, min(.62, remaining / 3.2 * .90))
        self.last_facing = pose.facing
        self.last_tick = pose.tick
        self.sent_at = now
        self.pulses += 1
        return SweepDecision(direction,
                             f'{name} {self.arc+1}/{len(self.ARCS)}: '
                             f'{direction}, {self.arc_progress*180/pi:.0f}/'
                             f'{arc_size*180/pi:.0f} degrees', pulse)
