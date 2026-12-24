"""Keep the PriestBot worker running through recoverable engine safety decisions.

Engine safety reasons are still generated and enforced: no blind walking, no
attacks with invalid telemetry, no infinite 120s target engagement. This module
turns a *worker shutdown* into a safe pause, or a controlled target skip, and
reports why it happened. It never overrides F9 or failed motor key/button-up.
"""
from __future__ import annotations

from collections import deque

from .engine import Decision


class RecoveryCoordinator:
    """Stateful, bounded recovery decision with no direct game I/O."""

    def __init__(self):
        self.last_reason: str | None = None
        self.skip_times: deque[float] = deque()
        self.retry_after = float('-inf')
        self.warning_at = float('-inf')

    def resolve(self, decision: Decision, engine, obs, now: float) -> tuple[Decision, bool]:
        """Return (safe decision, newly-reported state).

        All input is ultimately dispatched by the ordinary focus-guarded motor.
        A previously rejected step can never be retried without a fresh engine
        observation. Stale or invalid HP never authorizes an action.
        """
        if not decision.stop:
            if self.last_reason is not None:
                self.last_reason = None
                return decision, True
            return decision, False

        reason = decision.reason
        changed = reason != self.last_reason
        self.last_reason = reason
        health = obs.hp
        mana = obs.mana

        # A hard patrol fault is terminal for this run, never an unreachable
        # enemy. Previously this fell through to clear_target() and restarted
        # SEARCH on every tick, visibly oscillating PAUSED <-> SEARCH even
        # after the navigation controller had explicitly stopped the patrol.
        if reason.startswith('PATROL PAUSED:'):
            return decision, changed

        # Confirmed death is terminal. The recovery coordinator must never
        # downgrade this stop to a low-health pause and keep the worker alive.
        if obs.player_dead is True or reason.startswith('DEAD:'):
            return decision, changed

        # A loot-policy mismatch (or a blocked, unfinished loot window) is a
        # configuration/safety fault, not an unreachable target. Never turn it
        # into clear_target, healing, or another recovery action. Keep the
        # worker alive to monitor telemetry and resume only after the live
        # addon and desktop policy agree again.
        if reason.startswith('LOOT FILTER STOPPED:'):
            return Decision(None, 'PAUSED: ' + reason), changed

        # No credible combat telemetry or no way to heal: keep monitoring,
        # avoid both movement and offensive actions until readings improve.
        if (not 0 <= health <= 1 or not 0 <= mana <= 1 or
                not 0 <= obs.target_hp <= 1 or health <= .02 or
                (health <= engine.cfg.danger_below and mana <= engine.cfg.heal_mana_min)):
            return Decision(None, 'PAUSED, watching health/telemetry: ' + reason), changed

        # Do not disable the cast-rate limiter. It expires on its own when the
        # rolling 60-second action queue ages out.
        if reason.startswith('Action-rate safety limit'):
            return Decision(None, 'WAITING for safe cast-rate window; worker still active'), changed

        # Missing status is not proof that the mob is untagged. Retry safely,
        # without changing target while we only have a transient interruption.
        if reason.startswith('Target tag unreadable') and now < self.retry_after:
            return Decision(None, 'WAITING for readable target tag; no attacks'), changed

        # Repeated empty searches are normal in farming. Let the respawn
        # scheduler run again instead of killing the entire worker.
        if reason.startswith('No reachable mobs for too long'):
            engine.no_target_since = now
            engine.no_target_attempts = 0
            engine.next_search_at = now + max(1., engine.cfg.respawn_wait_s)
            return Decision(None, 'RECOVERING: no mobs; waiting to search again'), changed

        # The target is not safely approach-able. Do not move while marker or
        # spell range is missing; reset only this encounter, not the whole
        # worker, GCD timers, buffs, or the safety timeouts.
        if now < self.retry_after:
            return Decision(None, 'RECOVERING: ' + reason + '; holding all movement'), changed
        if obs.casting is True:
            self.retry_after = now + .5
            return Decision(None, 'RECOVERING: waiting for current cast to finish'), changed

        # Slow down pathological skip/reacquire loops. This limits key spam
        # while keeping the worker alive and continuously watching health.
        while self.skip_times and now - self.skip_times[0] > 60.0:
            self.skip_times.popleft()
        if len(self.skip_times) >= 8:
            self.retry_after = now + 8.0
            return Decision(None, 'RECOVERING: repeated failed targets; cool down 8s'), changed

        # If low HP and enough mana for heal, defend BEFORE giving up target.
        # The engine maintains the same GCD, key-rate, and cast timings.
        if (engine.cfg.use_heal and health <= engine.cfg.heal_below and
                mana > engine.cfg.heal_mana_min and
                now >= max(engine.ready_at, engine.gcd_ready_at)):
            self.retry_after = now + 1.0
            return engine._act('heal', 'RECOVERING: self-heal before changing target', now), changed

        engine._clear_current_target()
        engine.failed_targets = 0
        engine.no_target_attempts = 0
        engine.no_target_since = None
        engine.camera_survey_needs_alignment = False
        engine.camera_survey_mouse_approach = False
        engine.ready_at = min(engine.ready_at, now)
        self.skip_times.append(now)
        self.retry_after = now + 1.0
        return engine._act('clear_target', 'RECOVERING: ' + reason + '; skipping target', now), changed


def downgrade_camera_survey_on_pointer_fault(engine, action: str, error: Exception) -> bool:
    """Disable only camera surveying after a native Win32 POINT mismatch.

    A failed camera drag should not make the worker spend forever retrying a
    broken mouse driver. The next search decision uses bounded character turns
    instead. This is a *session-only* flag, not a persisted user preference.
    Other input faults remain subject to the worker's existing safety handling.
    """
    import ctypes
    detail = str(error)
    if (action != 'camera_pan_right' or not isinstance(error, ctypes.ArgumentError)
            or not ('LP_POINT' in detail or 'pointer to POINT' in detail)):
        return False
    engine.camera_survey_unavailable = True
    engine.camera_survey_needs_alignment = False
    engine.camera_survey_mouse_approach = False
    engine.search_sweep_needs_tab = False
    return True
