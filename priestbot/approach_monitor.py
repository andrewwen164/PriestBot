"""Pure, fail-closed continuous approach stop conditions.

Never equate visual proximity with spell range; addon spell-range is the
stopping signal, camera/nameplate vision only validates the direction.
"""
from __future__ import annotations

from math import hypot

from .patrol import from_observation


class ApproachProgressGuard:
    """Detect a blocked *verified* approach from fresh world-position samples.

    Remaining out of spell range is not by itself a stall: the character may
    simply have a long distance to run. Only lack of measured displacement
    while W/the mouse-forward motor is being held triggers jump recovery.
    """

    def __init__(self, *, stall_after_s: float = 1.8, progress_yards: float = .55):
        self.stall_after_s = max(.6, stall_after_s)
        self.progress_yards = max(.25, progress_yards)
        self.anchor = None
        self.anchor_at = None
        self.last_fresh_at = None

    def observe(self, obs, now: float) -> str | None:
        pose = from_observation(obs)
        if pose is None or not pose.valid():
            return 'approach position telemetry unavailable; W released'
        if self.anchor is None:
            self.anchor = pose
            self.anchor_at = now
            self.last_fresh_at = now
            return None
        if pose.map_id != self.anchor.map_id:
            return 'approach changed map; W released'
        if pose.tick == self.anchor.tick:
            if now - self.last_fresh_at >= 1.8:
                return 'approach position telemetry stale; W released'
            return None
        self.last_fresh_at = now
        if hypot(pose.x - self.anchor.x, pose.y - self.anchor.y) >= self.progress_yards:
            self.anchor = pose
            self.anchor_at = now
            return None
        if now - self.anchor_at >= self.stall_after_s:
            return 'approach stalled: no measured forward progress'
        return None


def stop_reason(obs, cfg, *, target_seq, spell_in_range):
    """Return why W must be released, or None while safely approaching."""
    if obs.target_exists is not True or obs.target_dead is not False:
        return 'target no longer confirmed living'
    if (target_seq is not None and obs.target_seq is not None and
            obs.target_seq != target_seq):
        return 'selected target changed'
    if cfg.skip_tapped_targets and obs.tap_denied is not False:
        return 'selected target tag denied or unreadable'
    if obs.hp <= cfg.danger_below:
        return 'player health dangerous'
    if cfg.use_heal and obs.hp <= cfg.heal_below and obs.mana > cfg.heal_mana_min:
        return 'player needs healing'
    if obs.casting is True:
        return 'cast began while walking'
    if spell_in_range is True:
        return 'opening spell in range'
    if spell_in_range is None:
        return 'opening spell range unreadable'
    if obs.vision_target_x is None or obs.vision_target_confidence < .85:
        return 'selected target marker lost; W released'
    if abs(obs.vision_target_x - .5) > .11:
        return 'target drifted off-center; correct facing'
    return None
