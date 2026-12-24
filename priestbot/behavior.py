"""High-level farming state and periodic search/patrol scheduling.

The combat rotation, navigation controller and Windows motor remain separate.
This supervisor never presses keys: it records mode transitions and determines
when a patrol should yield to another bounded surrounding-mob scan.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class StateTransition:
    previous: str
    current: str
    reason: str
    at: float


class BehaviorController:
    STATES = frozenset({'SEARCH', 'SURVEY', 'PATROL', 'RETURN',
                        'COMBAT', 'LOOT', 'REST', 'PAUSED'})

    def __init__(self):
        self.state = 'SEARCH'
        self.transitions: deque[StateTransition] = deque()
        self.next_patrol_survey_at: float | None = None

    def enter(self, state: str, reason: str, now: float) -> None:
        if state not in self.STATES:
            raise ValueError(f'Unknown behavior state: {state}')
        if state != self.state:
            self.transitions.append(StateTransition(self.state, state, reason, now))
            self.state = state

    def drain_transitions(self) -> tuple[StateTransition, ...]:
        events = tuple(self.transitions)
        self.transitions.clear()
        return events

    def schedule_patrol_survey(self, now: float, interval_s: float) -> None:
        """Start the interval after the completed sweep, not the first sector."""
        self.next_patrol_survey_at = now + max(20., min(600., interval_s))

    def patrol_survey_due(self, now: float, *, enabled: bool) -> bool:
        return (enabled and self.next_patrol_survey_at is not None and
                now >= self.next_patrol_survey_at)
