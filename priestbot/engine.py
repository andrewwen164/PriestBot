"""Pure deterministic decision engine: no game IO, testable with fake health bars.

Time is monotonic seconds. Produces at most one intent per tick. Scheduler enforces
minimum gap between intents and a maximum rate; no infinite fast loops.
"""
from __future__ import annotations
from dataclasses import dataclass
from collections import deque
from math import hypot
from .behavior import BehaviorController
from .target_sweep import WideningTargetSweep


# Keep this list in sync with the live input dispatch timing in app.py.
CAST_ACTIONS = frozenset(("shield", "renew", "fortitude", "inner_fire", "pain",
                          "smite", "mind_blast", "heal", "wand", "psychic_scream"))
GCD_BLOCKED_ACTIONS = CAST_ACTIONS | {"melee"}


def cast_reaction_delay_s(config, rng) -> float:
    """Bounded per-cast input timing variation, with millisecond resolution."""
    low = max(0, min(500, int(config.cast_jitter_min_ms)))
    high = max(low, min(500, int(config.cast_jitter_max_ms)))
    return rng.uniform(low, high) / 1000.0


@dataclass(frozen=True)
class Observation:
    hp: float
    mana: float
    target_hp: float
    casting: bool | None = None  # Optional addon event signal; None in manual mode.
    error: str | None = None  # range | los | facing | cooldown | failed | pain_resist | None
    error_seq: int | None = None  # 4-bit counter; only changes matter.
    # v0.8 extension: None means an older addon or manual mode.
    shield_aura: str | None = None  # present | absent | estimated | unknown
    pain_aura: str | None = None
    success_spell: str | None = None  # shield | pain | smite | mind_blast | heal
    success_seq: int | None = None
    target_seq: int | None = None
    fortitude_aura: str | None = None
    inner_fire_aura: str | None = None
    target_exists: bool | None = None  # explicit addon reading; None=unavailable
    target_dead: bool | None = None  # explicit addon reading; None=unavailable
    vision_target_x: float | None = None  # selected nameplate from game-window CV
    vision_target_confidence: float = 0.0
    mind_blast_range: bool | None = None
    pain_range: bool | None = None
    smite_range: bool | None = None
    shoot_range: bool | None = None
    mobs_visible: int | None = None  # only nameplates in current view; None=unknown
    mobs_engaged: int | None = None  # player present on mob threat table
    mobs_attacking: int | None = None  # player is primary threat target
    mobs_near8: int | None = None  # approximate 8yd via CheckInteractDistance
    target_attacking: bool | None = None  # selected hostile targeting player, None=unreadable
    tap_denied: bool | None = None  # optional UnitIsTapDenied (None = unreadable)
    well_fed_aura: str | None = None  # present | absent | unknown; None=legacy addon
    player_in_combat: bool | None = None  # explicitly readable UnitAffectingCombat
    gcd_active: bool | None = None  # C_Spell.GetSpellCooldown(61304).isActive; None=restricted/unavailable
    heal_casting: bool | str | None = None  # true=Heal start, false=no Heal, unknown=other, None=legacy addon
    player_world_x: float | None = None
    player_world_y: float | None = None
    player_world_map: int | None = None
    player_world_facing: float | None = None
    position_tick: int | None = None
    # Dedicated PriestBridge v0.34 event counters; None on old/missing addons.
    loot_open_seq: int | None = None
    loot_slot_seq: int | None = None
    loot_close_seq: int | None = None
    loot_filter_state: str | None = None  # v0.35 display-only addon status
    loot_filter_mask: int | None = None
    loot_filter_flags: int | None = None
    loot_filter_whitelist_sig: int | None = None  # v0.36 item whitelist sync
    player_dead: bool | None = None  # v0.36.8 explicitly confirmed player death


@dataclass(frozen=True)
class Decision:
    action: str | None
    reason: str
    stop: bool = False
    # Explicit pulse duration travels with the intent, so the Windows motor
    # uses precisely the duration the engine validated (not a stale config).
    duration_s: float | None = None
    continuous_range_walk: bool = False  # foreground motor hold with live range/vision probes
    mouse_forward: bool = False  # selected-nameplate visual approach via RMB+LMB, not W
    continuous_patrol_walk: bool = False  # follow A<->B trail while holding W, live steer/stop probes


class PriestEngine:
    def __init__(self, config):
        self.cfg = config
        self.reset()

    def reset(self):
        self.behavior = BehaviorController()
        self.target_sweep = WideningTargetSweep()
        # A readable nameplate does not prove the character is facing it:
        # camera freelook can show a mob behind the player. A game-confirmed
        # facing error therefore gets its own measured, behind-first search.
        self.facing_sweep = WideningTargetSweep(label='facing-error')
        self.ready_at = 0.0
        self.gcd_ready_at = 0.0
        self.observed_gcd_active = None
        self.heal_cast_started = False
        self.heal_cast_check_at = None
        self.wand_stop_sent_at = None
        self.last_action_decided_at = None
        self.last_action_kind = None
        self.last_cast_kind = None
        self.last_cast_press_at = float('-inf')
        self.observed_error_seq = None
        self.observed_success_seq = None
        self.observed_target_seq = None
        self.confirmed_shield_until = float('-inf')
        self.confirmed_pain_until = float('-inf')
        self.confirmed_fortitude_until = float('-inf')
        self.confirmed_inner_fire_until = float('-inf')
        self.last_confirmed_spell = None
        self.last_confirmed_at = None
        self.last_shield_confirmed_at = float('-inf')
        self.last_offensive_at = float("-inf")
        self.last_offensive_kind = None
        self.pending_skip_reason = None
        self.last_shield = float('-inf')
        self.last_renew = float('-inf')
        self.last_fortitude = float('-inf')
        self.last_inner_fire = float('-inf')
        # Bound repeated buff attempts within one idle/search/patrol episode.
        # Re-arm after a real target is acquired for a new pull.
        self.self_buff_idle_attempts = {}
        self.last_pain = float('-inf')
        self.last_pain_press_at = float('-inf')
        self.pain_resist_retries = 0
        self.pain_retry_pending = False
        self.pain_retry_at = float('-inf')
        self.pain_retry_reason = None
        self.pain_last_failed_press_at = float('-inf')
        self.pain_suppressed_for_target = False
        self.last_smite = float('-inf')
        self.last_psychic_scream = float('-inf')
        self.mb_opener_state = 'pending'  # pending | casting | done (per target)
        self.mb_attempted_at = None
        self.mb_next_attempt_at = float('-inf')
        self.mb_cooldown_until = float('-inf')  # persists across target changes
        self.mb_attempts = 0
        self.last_drink = float('-inf')
        self.last_food = float('-inf')
        self.food_started_at = None
        self.food_start_hp = None
        self.last_between_heal_at = float('-inf')
        self.heal_pending = False
        # One protective Shield attempt per low-HP episode, then Heal.
        # This suppresses repeated Shields on missing/restricted aura reads.
        self.heal_shield_attempted = False
        self.heal_shield_attempts = 0
        self.heal_shield_failed = False
        self.defense_wand_stop_wait_until = 0.0
        self.last_target_at = float('-inf')
        self.target_since = None
        self.last_progress_at = None
        self.last_target_hp = None
        # Track time spent *able to attack* without measured target damage.
        # Casted Heal temporarily pauses this clock (bounded by the existing
        # Heal pushback fallback); it never resets the accumulated stall time.
        self.offensive_stall_s = 0.0
        self.stall_clock_at = None
        self.heal_pause_from = None
        self.heal_pause_until = None
        self.failed_targets = 0
        self.no_target_attempts = 0
        self.no_target_since = None
        self.ambiguous_zero_since = None
        self.next_search_at = 0.0
        self.search_sweep_active = False
        self.search_sweep_turns_done = 0
        self.search_sweep_needs_tab = False
        self.camera_survey_needs_alignment = False
        self.camera_survey_unavailable = False  # runtime fallback for broken native cursor driver
        self.patrol_nav = None
        self.patrol_active = False
        self.patrol_resume_pending = False  # preserve A<->B objective across pulls
        self.patrol_probe_next = False
        self.multi_mob_recovery_until = float('-inf')
        self.multi_mob_risk_until = float('-inf')
        self.last_multi_mob_count = 0
        self.kite_next_at = float('-inf')
        self.kite_pulses = 0
        self.aggro_scan_count = 0
        self.aggro_tab_pending = None  # (target generation before Tab, decision time)
        self.aggro_search_started_at = None
        self.aggro_retry_at = float('-inf')
        self.aggro_clear_attempts = 0
        self.aggro_sweep = WideningTargetSweep(label='attacker')
        self.aggro_sweep_active = False
        self.committed_target_seq = None  # Last target we already initiated offense on.
        self.camera_survey_mouse_approach = False  # retained for old diagnostics and recovery
        self.vision_missing_since = None
        self.vision_last_turn_direction = 0
        self.vision_last_turn_duration = 0.0
        self.vision_turn_response_per_s = 1.6  # conservative initial calibration
        self.vision_recent_crossing = False
        self.vision_crossing_count = 0  # increase damping after repeated direction flips
        self.wand_active = False
        self.wand_resume_after_heal = False
        self.melee_active = False
        self.tap_unknown_since = None
        self.wand_start_at = None  # one wand activation after the Pain GCD
        self.drinking = False
        self.resting = False
        self.action_times = deque()
        self.status = "READY"
        self.pending_movement = None
        self.approach_pulses = 0
        self.turn_pulses = 0
        self.range_guided_approach = False
        self.approach_started_at = None
        self.approach_jump_pending = False
        self.approach_jump_attempts = 0
        self.approach_jump_origin = None
        self.approach_jump_sent_at = None
        self.approach_jump_sent_tick = None
        self.vision_last_turn_error = None
        self.vision_turn_no_progress = 0
        self.los_blocked_since = None
        self.los_retry_at = None
        self.los_retries = 0
        self.loot_stage = None  # pending | await_restore | interact | verify
        self.loot_started_at = None
        self.loot_restore_at = None
        self.loot_interact_at = None
        self.loot_interactions = 0
        self.loot_open_before = None
        self.loot_slot_before = None
        self.loot_close_before = None
        self.loot_open_observed = False
        self.loot_slots_observed = False
        self.loot_close_observed = False
        self.post_loot_clear_pending = False
        self.post_loot_clear_attempts = 0

    def _begin_loot(self, obs: Observation, now: float) -> None:
        """A previously attacked target vanished or was confirmed dead.

        Target loss ALONE is not death proof. Restore the last target and
        require a new, explicit dead-target signal before interacting.
        """
        if (not self.cfg.enable_autoloot or self.loot_stage is not None or
                self.cfg.telemetry_source != 'addon' or
                self.target_since is None or self.committed_target_seq is None or
                obs.target_seq is None or obs.target_exists is None or
                None in (obs.loot_open_seq, obs.loot_slot_seq, obs.loot_close_seq)):
            return
        self.loot_stage = 'pending'
        self.loot_started_at = now
        self.loot_restore_at = None
        self.loot_interact_at = None
        self.loot_interactions = 0
        self.loot_open_observed = False
        self.loot_slots_observed = False
        self.loot_close_observed = False
        self.loot_open_before = obs.loot_open_seq
        self.loot_slot_before = obs.loot_slot_seq
        self.loot_close_before = obs.loot_close_seq
        self.pending_skip_reason = None
        self.pending_movement = None

    def _finish_loot(self, now: float, reason: str, obs: Observation | None = None) -> Decision:
        self.loot_stage = None
        self.loot_started_at = None
        self.loot_restore_at = None
        self.loot_interact_at = None
        # Loot confirmation says NOTHING about the target frame closing.
        # Post-loot patrol must explicitly clear a still-selected corpse;
        # otherwise the continuous W motor sees target_exists=True and stops
        # forever without ever starting W. Defer the safe macro key to next tick,
        # preserving the result/log of this completed loot transaction.
        if (obs is not None and self.cfg.enable_patrol and
                obs.target_exists is True and obs.target_dead is True):
            self.post_loot_clear_pending = True
            self.post_loot_clear_attempts = 0
            self._clear_current_target()
        if (self.cfg.enable_patrol and
                self.cfg.patrol_route.get('mode') == 'ping_pong'):
            # Completing loot resumes the recorded route. The next patrol
            # observation still checks health, combat, pose and obstacles.
            self.patrol_active = True
            self.patrol_resume_pending = False
            self.search_sweep_active = False
            self.search_sweep_needs_tab = False
            self.behavior.schedule_patrol_survey(
                now, self.cfg.patrol_full_sweep_interval_s)
        self.behavior.enter('SEARCH', reason, now)
        return Decision(None, reason)

    def _loot_step(self, obs: Observation, now: float) -> Decision | None:
        """In-range, key-only corpse loot; never walks or targets a living mob.

        This runs after survival spells, before new pulls. All positive loot
        outcomes require fresh native counters, not a keypress assumption.
        """
        if self.loot_stage is None:
            return None
        elapsed = now - self.loot_started_at
        if elapsed > max(4., min(20., self.cfg.loot_timeout_s)):
            return self._finish_loot(now, 'LOOT SKIPPED: timed out; no blind corpse pursuit', obs)
        if obs.mobs_attacking is not None and obs.mobs_attacking > 0:
            self.loot_stage = None
            self.loot_started_at = None
            return None  # attacker-first controller takes over this tick
        if obs.target_exists is True and obs.target_dead is False:
            restore_requested = self.loot_stage == 'await_restore'
            self.loot_stage = None
            self.loot_started_at = None
            if restore_requested:
                self._clear_current_target()
                return self._act('clear_target',
                    'LOOT SKIPPED: Target Last Target selected a LIVING mob; clearing without attack', now)
            return None  # a new target was selected independently
        if (obs.player_in_combat is not False or obs.mobs_attacking is None or
                obs.casting is True):
            return Decision(None, 'LOOT WAIT: combat/threat/cast not conclusively clear')
        if (obs.hp <= self.cfg.heal_below and
                (not self.cfg.use_heal or obs.mana <= self.cfg.heal_mana_min)):
            return self._finish_loot(now, 'LOOT SKIPPED: low HP; survival priority', obs)
        if self.cfg.use_heal and obs.hp <= self.cfg.heal_below:
            return None  # continue through the existing Shield -> Heal logic
        if None in (obs.loot_open_seq, obs.loot_slot_seq, obs.loot_close_seq):
            return self._finish_loot(now, 'LOOT SKIPPED: v0.34 PriestBridge event counters unavailable', obs)

        self.behavior.enter('LOOT', 'attempting verified in-range corpse loot', now)
        if self.loot_stage == 'pending':
            if obs.target_exists is True and obs.target_dead is True:
                self.loot_stage = 'interact'
            elif now >= self.ready_at:
                self.loot_stage = 'await_restore'
                self.loot_restore_at = now
                result = self._act('last_target',
                    'LOOT: retarget last enemy with bound hyphen (-); verify DEAD before interact', now)
                self.ready_at = now + .35
                return result
            else:
                return Decision(None, 'LOOT WAIT: preparing to restore the corpse target')

        if self.loot_stage == 'await_restore':
            if obs.target_exists is True and obs.target_dead is True:
                self.loot_stage = 'interact'
            elif now - self.loot_restore_at >= max(.6, self.cfg.loot_restore_timeout_s):
                return self._finish_loot(now, 'LOOT SKIPPED: Target Last Target did not confirm a dead corpse', obs)
            else:
                return Decision(None, 'LOOT WAIT: checking that Target Last Target selected a dead corpse')

        if self.loot_stage == 'interact':
            if obs.target_exists is not True or obs.target_dead is not True:
                return self._finish_loot(now, 'LOOT SKIPPED: corpse target lost before interaction', obs)
            if now < self.ready_at:
                return Decision(None, 'LOOT WAIT: settling target selection before interact')
            self.loot_open_before = obs.loot_open_seq
            self.loot_slot_before = obs.loot_slot_seq
            self.loot_close_before = obs.loot_close_seq
            self.loot_open_observed = False
            self.loot_slots_observed = False
            self.loot_close_observed = False
            self.loot_interactions += 1
            self.loot_interact_at = now
            self.loot_stage = 'verify'
            result = self._act('loot_interact',
                f'LOOT: interact (0) with confirmed dead target; attempt '
                f'{self.loot_interactions}/{max(1, self.cfg.loot_max_interactions)}', now)
            self.ready_at = now + .4
            return result

        if self.loot_stage == 'verify':
            self.loot_open_observed |= obs.loot_open_seq != self.loot_open_before
            self.loot_slots_observed |= obs.loot_slot_seq != self.loot_slot_before
            self.loot_close_observed |= obs.loot_close_seq != self.loot_close_before
            if self.loot_open_observed and self.loot_close_observed:
                return self._finish_loot(now,
                    'LOOT COMPLETE: opened, slot(s) cleared and closed (addon-confirmed)'
                    if self.loot_slots_observed else
                    'LOOT CLOSED: opened and closed, but no item-slot clearance confirmed', obs)
            if now - self.loot_interact_at >= max(.9, self.cfg.loot_interact_timeout_s):
                if self.loot_open_observed:
                    if self.cfg.enable_loot_filter:
                        return Decision(None,
                            'LOOT FILTER STOPPED: loot window remained open; selected item may be blocked '
                            'by full bags or the addon could not finish. Inspect before continuing.', stop=True)
                    return self._finish_loot(now, 'LOOT UNCONFIRMED: window opened but close event missing', obs)
                if (self.loot_interactions < max(1, min(3, self.cfg.loot_max_interactions))
                        and obs.target_exists is True and obs.target_dead is True):
                    self.loot_stage = 'interact'  # one bounded in-range retry
                    return Decision(None, 'LOOT: no window opened; retrying once if corpse remains selected')
                return self._finish_loot(now, 'LOOT SKIPPED: no window opened; corpse may be out of range', obs)
            return Decision(None, 'LOOT WAIT: checking native loot-open/slot/close events')
        return self._finish_loot(now, 'LOOT SKIPPED: invalid loot state', obs)

    def _patrol_step(self, obs: Observation, now: float) -> Decision:
        """Never move without verified fresh world pose and walked-route calibration.

        Cover a meaningful route segment before performing a full mob survey.
        Combat, healing, tap rejection and emergency checks run before this.
        """
        from .patrol import PatrolNavigator, from_observation
        if not self.cfg.enable_patrol or not self.cfg.enable_movement:
            return Decision(None, 'PATROL PAUSED: enable experimental movement first')
        if not self.cfg.enable_vision_approach or self.cfg.input_mode != 'foreground':
            return Decision(None, 'PATROL PAUSED: foreground selected-target vision required')
        if self.cfg.telemetry_source != 'addon':
            return Decision(None, 'PATROL PAUSED: PriestBridge position required')
        if self.patrol_nav is None or self.patrol_nav.route != self.cfg.patrol_route:
            try:
                self.patrol_nav = PatrolNavigator(self.cfg.patrol_route,
                                                 radius=self.cfg.patrol_radius_yards)
            except ValueError as exc:
                return Decision(None, f'PATROL PAUSED: {exc}')
        if obs.player_in_combat is not False or obs.mobs_attacking not in (0, None):
            if self.patrol_nav is not None:
                self.patrol_nav.interrupt_for_combat()
            return Decision(None, 'PATROL PAUSED: combat or possible attackers nearby')
        if obs.hp <= self.cfg.heal_below or obs.mana < self.cfg.drink_below:
            return Decision(None, 'PATROL PAUSED: need to recover health/mana')
        step = self.patrol_nav.decide(from_observation(obs), now)
        if step.action is None:
            return Decision(None, step.reason)
        self.patrol_probe_next = False
        # Patrol is NOT vision approach; use W and recheck pose every hold.
        self.pending_movement = None
        return self._act(step.action, step.reason, now, duration_s=step.duration_s,
                         continuous_patrol_walk=(self.cfg.patrol_route.get('mode') == 'ping_pong'
                                                 and step.action == 'move_forward'
                                                 and self.patrol_nav.recovery_index is None))

    def _remember_patrol_origin(self, obs: Observation) -> None:
        """Anchor the recorded A-to-B route before the first offensive action.

        The first 360-degree survey can select a mob before patrol ever moves.
        If the first readable pose arrives after combat moves us away from
        Point B, bootstrap from a bounded nearest-route rejoin instead.
        This method is position bookkeeping only; no action is dispatched.
        """
        if not (self.cfg.enable_patrol and self.cfg.enable_movement and
                self.cfg.enable_vision_approach and
                self.cfg.input_mode == 'foreground' and
                self.cfg.telemetry_source == 'addon' and
                self.cfg.patrol_route.get('mode') == 'ping_pong'):
            return
        from .patrol import PatrolNavigator, from_observation
        pose = from_observation(obs)
        if pose is None:
            return
        if self.patrol_nav is None or self.patrol_nav.route != self.cfg.patrol_route:
            try:
                self.patrol_nav = PatrolNavigator(self.cfg.patrol_route,
                                                 radius=self.cfg.patrol_radius_yards)
            except ValueError:
                return  # Navigation will report the invalid route when attempted.
        if self.patrol_nav.paused_reason is None:
            self.patrol_nav.anchor_from_pose(pose)

    def _can_sector_sweep(self) -> bool:
        """Require the same guards for initial and periodic camera surveys."""
        return (self.cfg.enable_sector_search and self.cfg.enable_movement
                and self.cfg.input_mode == 'foreground'
                and self.cfg.telemetry_source == 'addon'
                and not self.cfg.enable_stationary_tracking)

    def _patrol_or_stationary_search(self, obs: Observation, now: float) -> Decision:
        """Patrol if safe; leave target search active when navigation cannot run."""
        decision = self._patrol_step(obs, now)
        if decision.reason.startswith('PATROL WAIT:'):
            # Restricted pose telemetry sometimes clears on the next frame.
            # Keep patrol armed, issue no inputs, and retry for up to 8s.
            self.behavior.enter('PAUSED', decision.reason, now)
            return decision
        if decision.reason.startswith('PATROL PAUSED:'):
            if ('need to recover health/mana' in decision.reason or
                    'combat or possible attackers' in decision.reason):
                self.behavior.enter('PAUSED', decision.reason, now)
                return decision
            # A hard navigation fault must not silently switch a recorded A/B
            # patrol into indefinite stationary Tab/360-degree searches. That
            # looked like a live, healthy worker while the character never
            # reached either endpoint. Release all inputs and report the exact
            # obstruction / stale-telemetry / missing-route reason instead.
            self.patrol_active = False
            self.search_sweep_active = False
            self.search_sweep_needs_tab = False
            self.behavior.enter('PAUSED', decision.reason, now)
            return Decision(None, decision.reason +
                            '; patrol stopped instead of repeating 360-degree searches. '
                            'Check movement bindings, PriestBridge position and route before restarting.',
                            stop=True)
        recovering = (self.patrol_nav is not None and
                      self.patrol_nav.recovery_index is not None)
        self.behavior.enter('RETURN' if recovering else 'PATROL',
                            decision.reason, now)
        return decision

    def _attacker_search_required(self, obs: Observation, has_target: bool) -> bool:
        """Avoid mistaking our own opener's combat flag for a second attacker.

        Keep an already-engaged target unless a *different* attacker is shown
        by readable nameplate counts or target-of-target data. A fresh Tab
        target never inherits the engagement exception. When threat is
        unreadable, continuing an existing pull is safer than Tab-pulling a
        second mob; the client cannot prove a hidden attacker exists.
        """
        under_attack = (obs.player_in_combat is True or
                        (obs.mobs_attacking is not None and obs.mobs_attacking > 0))
        if not under_attack or (has_target and obs.target_attacking is True):
            return False
        already_engaged = (has_target and obs.target_seq is not None and
                           self.committed_target_seq == obs.target_seq)
        if already_engaged:
            # If one mob is confirmed attacking AND this target is confirmed
            # not to be that mob, the attacker is elsewhere. Two or more
            # attackers prove a separate hostile even if this flag is unknown.
            count = obs.mobs_attacking
            other_attacker = (count is not None and
                              (count >= 2 or (count >= 1 and
                                              obs.target_attacking is False)))
            return other_attacker
        return True

    def _attacker_first_decision(self, obs: Observation, has_target: bool,
                                 now: float) -> Decision | None:
        """Verify the attacker; retry Tab and bounded turns without new pulls.

        Tab sometimes selects the same hostile repeatedly. A stale target
        counter or four unhelpful candidates must not create an endless pause.
        We can clear once, then sweep nearby sectors while still refusing to
        attack an unverified target. Combat/HP guards run before this method.
        """
        if not self._attacker_search_required(obs, has_target):
            self.aggro_scan_count = 0
            self.aggro_tab_pending = None
            self.aggro_search_started_at = None
            self.aggro_retry_at = float('-inf')
            self.aggro_clear_attempts = 0
            self.aggro_sweep.reset()
            self.aggro_sweep_active = False
            return None

        if self.aggro_search_started_at is None:
            self.aggro_search_started_at = now
        if now - self.aggro_search_started_at >= max(10., self.cfg.aggro_search_timeout_s):
            return Decision(None, 'AGGRO STOPPED: could not verify attacking mob '
                            'within bounded recovery window; select attacker manually',
                            stop=True)

        if self.wand_active or self.melee_active:
            if self.cfg.stop_wand_before_heal:
                return self._act('stop_wand',
                                 'Stop auto-attack before switching to mob targeting player', now)
            return self._act('clear_target',
                             'Clear unrelated auto-attack target before attacker search', now)

        if now < self.aggro_retry_at:
            return Decision(None, 'AGGRO RETRY: waiting before next verified attacker probe')

        if self.aggro_tab_pending is not None:
            previous, sent_at = self.aggro_tab_pending
            if obs.target_seq is None:
                self.aggro_tab_pending = None
                return self._attacker_survey_or_retry(obs, now,
                    'target-change telemetry unavailable after Tab')
            if obs.target_seq == previous:
                # After a measured sweep checkpoint the target can remain
                # unchanged. Check for a selection event briefly, then keep
                # scanning; do not restart the old clear-and-Tab loop.
                timeout = .8 if self.aggro_sweep_active else 2.0
                if now - sent_at >= timeout:
                    self.aggro_tab_pending = None
                    if (not self.aggro_sweep_active and has_target and
                            self.aggro_clear_attempts < 1 and now >= self.ready_at):
                        self.aggro_clear_attempts += 1
                        return self._act('clear_target',
                            'AGGRO RECOVER: Tab selected same mob; clearing target before retry', now)
                    return self._attacker_survey_or_retry(obs, now,
                        'Tab did not change target')
                return Decision(None, 'AGGRO: waiting for confirmed target change after Tab')
            self.aggro_tab_pending = None

        if self.aggro_sweep_active:
            return self._attacker_survey_or_retry(obs, now, 'continuing widening search')

        if has_target and obs.target_attacking is None:
            # Unknown threat is not permission to attack this mob, but it is
            # also not a reason to freeze forever. Try other candidates.
            if obs.target_seq is None:
                return self._attacker_survey_or_retry(obs, now,
                    'selected-target threat and generation unreadable')
        if self.aggro_scan_count >= 4:
            return self._attacker_survey_or_retry(obs, now,
                'four Tab probes without a verified attacker')
        if obs.target_seq is None:
            return self._attacker_survey_or_retry(obs, now,
                'target generation unreadable; no blind Tab cycling')
        if now < self.ready_at:
            return Decision(None, 'AGGRO: waiting to inspect next target safely')
        result = self._act('next_target',
                           'Known combat: searching for a verified mob attacking player', now)
        if result.action == 'next_target':
            self.aggro_tab_pending = (obs.target_seq, now)
            self.aggro_scan_count += 1
            # An attacker search is intentionally not an offensive stall.
            self.offensive_stall_s = 0.0
            self.stall_clock_at = now
        return result

    def _attacker_survey_or_retry(self, obs: Observation, now: float,
                                  cause: str) -> Decision:
        """Use the same measured 180-first sweep as off-screen target facing.

        Tab probes happen at angular checkpoints, never while a rotation is
        underway. A readable target-of-target/threat signal is still required
        before offense; the movement here is only an in-place turn.
        """
        if now < self.ready_at:
            return Decision(None, f'AGGRO RECOVER: waiting before {cause}')
        self.aggro_tab_pending = None
        self.aggro_scan_count = 0
        self.aggro_clear_attempts = 0
        can_turn = (self.cfg.enable_movement and
                    self.cfg.input_mode == 'foreground' and
                    self.cfg.telemetry_source == 'addon')
        if not can_turn:
            self.aggro_sweep.reset()
            self.aggro_sweep_active = False
            self.aggro_retry_at = now + max(.5, min(10., self.cfg.aggro_retry_pause_s))
            return Decision(None, f'AGGRO RETRY: {cause}; foreground movement '
                            'disabled; retrying Tab without blind turns')
        from .patrol import from_observation
        pose = from_observation(obs)
        if pose is None or not pose.valid():
            self.aggro_sweep.reset()
            self.aggro_sweep_active = False
            self.aggro_retry_at = now + max(.5, min(10., self.cfg.aggro_retry_pause_s))
            return Decision(None, 'AGGRO RETRY: missing valid player facing; '
                            'no blind turn; retrying stationary Tab')
        if not self.aggro_sweep_active:
            self.aggro_sweep.reset()
            self.aggro_sweep_active = True
        sweep = self.aggro_sweep.step(pose, now)
        if sweep.done:
            self.aggro_sweep_active = False
            self.aggro_sweep.reset()
            self.aggro_retry_at = now + max(.5, min(10., self.cfg.aggro_retry_pause_s))
            return Decision(None, f'AGGRO RETRY: {sweep.reason}; '
                            'no offense against unverified target')
        if sweep.checkpoint:
            if obs.target_seq is None:
                return Decision(None, 'AGGRO CHECK: reached sweep checkpoint, '
                                'but target generation unreadable; no blind Tab')
            result = self._act('next_target',
                f'AGGRO CHECK: {sweep.reason}; verifying attacker with Tab', now)
            if result.action == 'next_target':
                self.aggro_tab_pending = (obs.target_seq, now)
            return result
        if sweep.action:
            return self._act(sweep.action,
                f'AGGRO RECOVER: {sweep.reason}', now,
                duration_s=sweep.duration_s)
        return Decision(None, sweep.reason)

    def _clear_los_wait(self):
        self.los_blocked_since = None
        self.los_retry_at = None
        self.los_retries = 0

    def _advance_stall_clock(self, now: float) -> None:
        """Count offensive inactivity, but not a bounded casted Heal window.

        This is independent of the real-damage timestamp (for diagnostics)
        and of the absolute per-target emergency cap. Healing repeatedly may
        delay a stuck decision, but cannot reset prior offensive inactivity.
        """
        if self.target_since is None:
            return
        if self.stall_clock_at is None:
            self.stall_clock_at = now
            return
        start = self.stall_clock_at
        if now <= start:
            return
        paused = 0.0
        if self.heal_pause_from is not None and self.heal_pause_until is not None:
            paused = max(0.0, min(now, self.heal_pause_until) -
                         max(start, self.heal_pause_from))
        if (not self.range_guided_approach and
                self.target_sweep.started_at is None and
                self.pending_movement != 'vision_face' and
                now >= self.defense_wand_stop_wait_until):
            # Range-guided movement has its own bounded approach timeout;
            # the damage-stall clock starts/resumes when we're ready to fight.
            # A widening off-screen target search has its own 40s/30-turn cap
            # and must not trigger the unrelated no-damage watchdog mid-turn.
            self.offensive_stall_s += max(0.0, now - start - paused)
        self.stall_clock_at = now
        if self.heal_pause_until is not None and now >= self.heal_pause_until:
            self.heal_pause_from = None
            self.heal_pause_until = None

    def _finish_heal_pause(self, now: float) -> None:
        if self.heal_pause_until is not None:
            self.heal_pause_until = min(self.heal_pause_until, now)

    def _act(self, kind, reason, now, *, duration_s: float | None = None,
             continuous_range_walk: bool = False, continuous_patrol_walk: bool = False):
        # One shared GCD lock for every branch, including emergency healing.
        # The old Pain->wand fast path bypassed ready_at and could cast Heal
        # during Pain's GCD, producing a failed keypress and a 6.5s watchdog.
        if kind in GCD_BLOCKED_ACTIONS and self.observed_gcd_active is True:
            return Decision(None, f"Waiting for game-confirmed global cooldown before {kind}")
        if kind in GCD_BLOCKED_ACTIONS and now < self.gcd_ready_at:
            return Decision(None, f"Waiting for estimated global cooldown before {kind}")
        self.last_action_decided_at = now
        self.last_action_kind = kind
        self.ready_at = now + self.cfg.action_delay_s
        if kind in ('shield', 'heal', 'renew') and getattr(self, '_rapid_defense', False):
            # The independent GCD gate still enforces 1.5s; no extra 1.7s pause.
            self.ready_at = min(self.ready_at, now + self.cfg.wand_gcd_retry_s)
        # Movement steering has separate timeouts and must not consume the
        # spell/target actions-per-minute allowance.
        if kind in CAST_ACTIONS or kind == 'melee':
            # Tab search is navigation, not spell spam: a 12-sector sweep must
            # not exhaust the MAX_CAST_PER_MINUTE safety budget.
            self.action_times.append(now)
        if kind in CAST_ACTIONS:
            self.gcd_ready_at = now + self.cfg.wand_gcd_retry_s
            self.last_cast_kind = kind
            self.last_cast_press_at = now
        elif kind == 'wand':
            # Shoot can lock out Shield/Heal even when the optional 61304
            # GCD flag incorrectly reports ready. Respect its start window.
            self.gcd_ready_at = max(self.gcd_ready_at, now + self.cfg.wand_gcd_retry_s)
        if kind == "pain" and self.cfg.main_damage in ("wand", "mind_blast_wand"):
            # Do not press Shoot while Pain's GCD is still active: that
            # produces a failed attempt followed by an unconditional second
            # press, which can restart/cancel wand autos on some clients.
            # Instead, perform exactly ONE wand activation after the GCD.
            self.wand_start_at = max(self.gcd_ready_at,
                                     now + max(0.0, self.cfg.pain_to_wand_delay_s))
            # Other decisions (such as emergency healing) may still run;
            # the wand branch itself waits for wand_start_at.
            self.ready_at = now + max(0.0, self.cfg.pain_to_wand_delay_s)
        elif kind in ("shield", "renew", "fortitude", "inner_fire", "smite", "mind_blast", "heal", "psychic_scream", "melee", "next_target", "clear_target", "last_target"):
            self.wand_start_at = None
        if kind in ("pain", "smite", "mind_blast", "wand", "melee"):
            self.last_offensive_at = now
            self.last_offensive_kind = kind
            if self.observed_target_seq is not None:
                # Remains valid through Shield and Heal; invalidated by a
                # target-change event or an explicitly lost target.
                self.committed_target_seq = self.observed_target_seq
        if kind == "psychic_scream":
            # Keypress is not proof of fear success; use conservative cooldown.
            self.last_psychic_scream = now
            self.wand_active = False
            self.melee_active = False
        if kind == "shield":
            self.last_shield = now
        if kind == "renew":
            self.last_renew = now
        if kind == "fortitude":
            self.last_fortitude = now
        if kind == "inner_fire":
            self.last_inner_fire = now
        if kind == "stop_wand":
            # Must be bound in WoW to a dedicated /stopcasting macro.
            # Do not mistake this non-GCD action for a successful Heal.
            self.wand_active = False
            self.melee_active = False
            self.wand_start_at = None
            self.wand_stop_sent_at = now
            self.ready_at = now + max(.15, self.cfg.wand_stop_settle_s)
        if kind in ('patrol_jump', 'approach_jump'):
            # Jump attempts are capped inside PatrolNavigator and must be
            # followed by a fresh position/progress measurement.
            self.ready_at = now + .4
        if kind == "heal":
            # The next successful return to auto-attack is logged distinctly;
            # Heal itself never starts Wand while a cast/GCD is outstanding.
            self.wand_resume_after_heal = True
            self.heal_cast_started = False
            self.heal_cast_check_at = now
            # Heal ranks can be longer than the generic 1.7s action interval.
            # Avoid cancelling our own cast if the addon casting flag is lost.
            self.ready_at = max(self.ready_at, now + self.cfg.heal_cast_fallback_s)
            self.heal_pending = True
            if self.target_since is not None:
                self.heal_pause_from = now
                self.heal_pause_until = now + max(0.0, self.cfg.heal_cast_fallback_s)
        if kind == "pain":
            self.last_pain = now
            self.last_pain_press_at = now
            self.pain_retry_pending = False
            self.pain_retry_reason = None
        if kind == "smite":
            self.last_smite = now
        if kind == "mind_blast":
            self.mb_opener_state = 'casting'
            self.mb_attempted_at = now
            self.mb_attempts += 1
            # A completed Mind Blast cast (or a conservative timeout) is needed
            # before Pain. Do not apply the generic inter-spell delay.
            self.ready_at = now + self.cfg.mind_blast_cast_fallback_s
        if kind in ("shield", "renew", "fortitude", "inner_fire", "pain", "smite", "mind_blast", "heal"):
            # Casting interrupts previous wand/melee auto-attacks in some clients.
            self.wand_active = False
            self.melee_active = False
        if kind == "wand":
            self.wand_active = True
            self.melee_active = False
            self.wand_start_at = None
            self.wand_resume_after_heal = False
        if kind == "melee":
            self.melee_active = True
            self.wand_active = False
        if kind == "food":
            self.last_food = now
            self.food_started_at = now
        if kind == "drink":
            self.last_drink = now
            self.drinking = True
        if kind in ("next_target", "clear_target", "last_target"):
            self.wand_active = False
            self.melee_active = False
        if kind in ("move_forward", "turn_left", "turn_right", "strafe_left", "strafe_right"):
            steering_by_vision = self.pending_movement in ('vision_approach', 'vision_face')
            default_duration = (self.cfg.approach_pulse_s if kind == "move_forward"
                                else .24 if kind.startswith('strafe_') else self.cfg.turn_pulse_s)
            duration_cap = 1.4 if kind == "move_forward" else .4 if kind.startswith('strafe_') else 0.8
            # Only selected-nameplate steering may use a 25ms fine adjustment.
            # W, patrol turns and all legacy movement retain the 50ms floor.
            duration_floor = (.025 if steering_by_vision and kind in ('turn_left', 'turn_right')
                              else .05)
            duration = max(duration_floor, min(duration_cap,
                            (default_duration if duration_s is None else duration_s)))
            # The caller holds the key for this duration. Once released, allow
            # game position and range results to update before probing again.
            self.ready_at = now + duration + self.cfg.movement_probe_delay_s
            self.pending_movement = ('vision_approach' if steering_by_vision
                                     and self.range_guided_approach else None)
            if kind.startswith('strafe_'):
                # Kiting must not accidentally consume the turning/recovery budget.
                pass
            elif kind == "move_forward":
                self.approach_pulses += 1
            else:
                self.turn_pulses += 1
                if steering_by_vision and hasattr(self, '_vision_error_last_sample'):
                    self.vision_last_turn_error = self._vision_error_last_sample
                    self.vision_last_turn_direction = 1 if kind == 'turn_right' else -1
                    self.vision_last_turn_duration = duration
            # A previous out-of-range/facing attempt cannot be assumed to land.
            # Give the opener a fresh chance after this short motor action.
            if self.mb_opener_state == 'casting':
                self.mb_opener_state = 'pending'
                self.mb_attempted_at = None
                self.mb_next_attempt_at = float('-inf')
            self.wand_active = False
            self.melee_active = False
        self.status = reason
        return Decision(kind, reason, duration_s=(duration if kind in
                        ('move_forward', 'turn_left', 'turn_right',
                         'strafe_left', 'strafe_right') else None),
                        continuous_range_walk=continuous_range_walk,
                        continuous_patrol_walk=(continuous_patrol_walk and kind == 'move_forward'),
                        mouse_forward=(kind == 'move_forward' and
                          steering_by_vision and self.cfg.enable_movement and
                          self.cfg.enable_vision_approach and
                          self.cfg.input_mode == 'foreground' and
                          self.cfg.mouse_forward_after_camera_survey))

    def note_continuous_walk_complete(self, ended_at: float, *, reason: str = '') -> None:
        """Recheck after W releases, not after a scheduled 1.15s tap.

        A continuous hold may end early at range or last nearly the entire
        18s budget; the originally scheduled movement ready_at is then stale.
        """
        if self.last_action_kind == 'move_forward':
            self.ready_at = ended_at + self.cfg.movement_probe_delay_s
            self.last_action_decided_at = None
            if reason.startswith('approach stalled:'):
                self.approach_jump_pending = True
                self.approach_jump_attempts = 0
                self.approach_jump_origin = None
                self.approach_jump_sent_at = None
                self.approach_jump_sent_tick = None

    def _approach_jump_step(self, obs: Observation, now: float) -> Decision | None:
        """Recover blocked approach only with fresh pose, visible target, and range."""
        if not self.approach_jump_pending:
            return None
        if self.cfg.telemetry_source != 'addon' or self.cfg.input_mode != 'foreground':
            return Decision(None, 'APPROACH BLOCKED: jump requires foreground addon telemetry', stop=True)
        if self._pull_range(obs, obs.mana, now) is not False:
            self.approach_jump_pending = False
            self.approach_jump_origin = None
            return None  # Range success is processed by existing movement logic.
        from .patrol import from_observation
        pose = from_observation(obs)
        if pose is None or not pose.valid():
            return Decision(None, 'APPROACH BLOCKED: position unreadable; no blind jump', stop=True)
        if self.approach_jump_origin is None:
            self.approach_jump_origin = pose
        if pose.map_id != self.approach_jump_origin.map_id:
            return Decision(None, 'APPROACH BLOCKED: player changed map during recovery', stop=True)
        progress = hypot(pose.x - self.approach_jump_origin.x,
                         pose.y - self.approach_jump_origin.y)
        if progress >= .85:
            self.approach_jump_pending = False
            self.approach_jump_origin = None
            self.approach_jump_attempts = 0
            return Decision(None, 'APPROACH RECOVERED: verified forward progress after jumps')
        if self.approach_jump_sent_at is not None:
            if pose.tick == self.approach_jump_sent_tick:
                if now - self.approach_jump_sent_at >= 1.8:
                    return Decision(None, 'APPROACH BLOCKED: position stale after jump', stop=True)
                return Decision(None, 'APPROACH: waiting for fresh position after jump')
            self.approach_jump_sent_at = None
        limit = max(1, min(12, self.cfg.approach_jump_limit))
        if self.approach_jump_attempts >= limit:
            return Decision(None, f'APPROACH BLOCKED: {limit} jumps without progress; stopped', stop=True)
        self.approach_jump_attempts += 1
        result = self._act('approach_jump',
            f'APPROACH: obstacle recovery jump {self.approach_jump_attempts}/{limit}; '
            'recheck player position before repeating', now)
        if result.action == 'approach_jump':
            self.approach_jump_sent_at = now
            self.approach_jump_sent_tick = pose.tick
        return result

    def note_action_sent(self, kind: str, sent_at: float) -> None:
        """Rebase deadlines after the real, jittered keypress (not a dry run).

        Only the latest scheduled action may be acknowledged. All times stay
        monotonic; a short dispatch delay cannot make the next cast early.
        """
        if kind != self.last_action_kind or self.last_action_decided_at is None:
            return
        delay = max(0.0, sent_at - self.last_action_decided_at)
        self.last_action_decided_at = None
        if not delay:
            return
        self.ready_at += delay
        if self.action_times:
            self.action_times[-1] += delay
        if kind in CAST_ACTIONS or kind == 'wand':
            self.gcd_ready_at += delay
        if kind in CAST_ACTIONS:
            self.last_cast_press_at += delay
        if kind in ('pain', 'smite', 'mind_blast', 'wand', 'melee'):
            self.last_offensive_at += delay
        if kind == 'pain':
            self.last_pain += delay
            self.last_pain_press_at += delay
            if self.wand_start_at is not None:
                self.wand_start_at += delay
        elif kind == 'mind_blast' and self.mb_attempted_at is not None:
            self.mb_attempted_at += delay
        elif kind == 'smite':
            self.last_smite += delay
        elif kind == 'heal' and self.heal_pause_from is not None:
            if self.heal_cast_check_at is not None:
                self.heal_cast_check_at += delay
            # Match the actual delayed Windows dispatch, not merely the
            # scheduler decision; this adjustment is bounded by cast jitter.
            self.heal_pause_from += delay
            self.heal_pause_until += delay
        elif kind in ('shield', 'renew', 'fortitude', 'inner_fire', 'psychic_scream'):
            name = f'last_{kind}'
            setattr(self, name, getattr(self, name) + delay)

    def _queue_pain_retry(self, now: float, cause: str) -> None:
        """Schedule a bounded, GCD-safe retry after a correlated Pain failure.

        Spellcast-success alone means a cast was accepted, not that the target
        received the debuff. Conversely, a generic failed event may come from
        something else: callers must verify a fresh Pain press, a living target,
        and no positively confirmed Pain aura before using this helper.
        """
        # Multiple game error events may describe one failed cast. Never
        # charge the retry budget twice for the same actual keypress.
        if self.pain_last_failed_press_at == self.last_pain_press_at:
            return
        self.pain_last_failed_press_at = self.last_pain_press_at
        self.confirmed_pain_until = float('-inf')
        self.last_pain = float('-inf')
        self.pain_resist_retries += 1  # shared budget for misses and failed presses
        self.wand_start_at = None
        self.wand_active = False
        if self.pain_resist_retries <= self.cfg.pain_max_resist_retries:
            self.pain_retry_pending = True
            self.pain_retry_reason = cause
            self.pain_retry_at = max(self.last_pain_press_at + self.cfg.wand_gcd_retry_s,
                                     self.gcd_ready_at)
        else:
            self.pain_retry_pending = False
            self.pain_retry_reason = None
            self.pain_suppressed_for_target = True

    def _multi_pressure(self, obs: Observation) -> int:
        """Only readable, player-engaged hostiles count; visible nameplates don't."""
        if not self.cfg.multi_mob_defense_enabled:
            return 0
        counts = [int(n) for n in (obs.mobs_attacking, obs.mobs_engaged)
                  if type(n) is int and n >= 2]
        return max(counts, default=0)

    def _heal_threshold(self, obs: Observation, count: int | None = None) -> float:
        if count is None:
            count = self._multi_pressure(obs)
        # v0.38: user's requested 55% (or personalized heal_below) always
        # governs Heal. Multi-mob threat affects Shield/Fear/recovery, NOT HP.
        return self.cfg.heal_below

    def _should_psychic_scream(self, obs: Observation, now: float) -> bool:
        """Conservative emergency fear: needs *confirmed* attackers in 8 yd.

        A visible nameplate or unknown/secret threat signal is never enough.
        Fear can send enemies into other packs; user must explicitly opt in.
        """
        return (self.cfg.use_psychic_scream and
                obs.player_in_combat is True and
                type(obs.mobs_attacking) is int and obs.mobs_attacking >= 2 and
                type(obs.mobs_engaged) is int and obs.mobs_engaged >= 2 and
                type(obs.mobs_near8) is int and obs.mobs_near8 >= 2 and
                .0 < obs.hp <= self.cfg.psychic_scream_hp_below and
                obs.mana >= self.cfg.psychic_scream_mana_min and
                obs.casting is False and not self.heal_pending and
                now - self.last_psychic_scream >= self.cfg.psychic_scream_cooldown_s)

    def update(self, obs: Observation, now: float) -> Decision:
        if obs.player_dead is True:
            # This is stronger than optical 0% HP: death was confirmed by the
            # game's player-death event or readable native player status.
            # Stop before any offensive, healing, looting, or movement action.
            return Decision(None, 'DEAD: PriestBridge confirmed player death; farming stopped', stop=True)
        hp, mana, target = obs.hp, obs.mana, obs.target_hp
        multi_count = self._multi_pressure(obs)
        if multi_count >= 2:
            self.multi_mob_risk_until = now + 2.5
            self.last_multi_mob_count = multi_count
            # Keep safer pull requirements briefly after a dangerous encounter.
            self.multi_mob_recovery_until = now + 30.0
        elif (self.cfg.multi_mob_defense_enabled and
              now < self.multi_mob_risk_until and
              obs.player_in_combat is True and
              obs.mobs_attacking != 0):
            # Two-mob telemetry can flicker between readable and unknown.
            # Don't suddenly resume DPS in that brief gap while still fighting.
            multi_count = self.last_multi_mob_count
        heal_trigger = self._heal_threshold(obs, multi_count)
        self._rapid_defense = multi_count >= 2
        self._remember_patrol_origin(obs)
        self.observed_gcd_active = obs.gcd_active
        # A cast-start signal is evidence of a real Heal in progress, whereas
        # sending the key alone is not. Never mark a stale signal as proof.
        if (self.heal_pending and self.heal_cast_check_at is not None and
                now > self.heal_cast_check_at + .10 and
                (obs.heal_casting is True or
                 (obs.heal_casting is None and obs.casting is True))):
            self.heal_cast_started = True
        # Re-arm the defensive Shield -> Heal sequence only after a meaningful
        # recovery above the configured Heal trigger, avoiding repeated Shield
        # attempts while HP fluctuates around the threshold.
        if (hp > heal_trigger + .04 and not
                (multi_count >= 2 and hp <= self.cfg.multi_mob_shield_below)):
            self.heal_shield_attempted = False
            self.heal_shield_attempts = 0
            self.heal_shield_failed = False
            self.defense_wand_stop_wait_until = 0.0
        # A native 160-unit health bar can round a living mob's tiny HP to zero.
        # Never infer existence/death from a 5%, 2.5%, or even 0% visual cutoff.
        confirmed_gone = obs.target_exists is False or obs.target_dead is True
        has_target = not confirmed_gone and (obs.target_exists is True or target > 0)
        if confirmed_gone:
            self._begin_loot(obs, now)
        if (not (multi_count >= 2 and has_target and obs.target_attacking is True)
                and self._attacker_search_required(obs, has_target)):
            # Target-search time cannot be mistaken for a failed damage loop.
            self.offensive_stall_s = 0.0
            self.stall_clock_at = now
        self._advance_stall_clock(now)
        # Explicit client target-change events keep per-target DoT estimates from
        # leaking onto a different mob (even when both have full health).
        if obs.target_seq is not None:
            if self.observed_target_seq is None:
                self.observed_target_seq = obs.target_seq
            elif obs.target_seq != self.observed_target_seq:
                self.observed_target_seq = obs.target_seq
                self._clear_current_target()
                self.last_pain = float('-inf')
                self.confirmed_pain_until = float('-inf')
                if has_target and self.cfg.main_damage == 'mind_blast_wand':
                    self.ready_at = min(self.ready_at, now)
        # A successful spell event is stronger evidence than an attempted key.
        # Don't count a stale strip repeatedly, or infer spell success from
        # UNIT_SPELLCAST_START/STOP. Four-bit counters can overflow between scans.
        if obs.success_seq is not None:
            if self.observed_success_seq is None:
                self.observed_success_seq = obs.success_seq
            elif obs.success_seq != self.observed_success_seq:
                self.observed_success_seq = obs.success_seq
                self.last_confirmed_spell = obs.success_spell
                self.last_confirmed_at = now
                if obs.success_spell in ('pain', 'smite', 'mind_blast'):
                    self._clear_los_wait()
                    # A successfully cast offensive spell is evidence that
                    # the game accepted this facing. Cancel stale sweeps.
                    self.facing_sweep.reset()
                    if self.pending_movement == 'vision_face':
                        self.pending_movement = None
                if obs.success_spell == 'shield':
                    self.heal_shield_failed = False
                    self.last_shield_confirmed_at = now
                    self.last_shield = now
                    self.confirmed_shield_until = now + self.cfg.shield_duration_s
                elif obs.success_spell == 'fortitude':
                    self.confirmed_fortitude_until = now + self.cfg.fortitude_duration_s
                    self.last_fortitude = now
                elif obs.success_spell == 'inner_fire':
                    self.confirmed_inner_fire_until = now + self.cfg.inner_fire_duration_s
                    self.last_inner_fire = now
                elif obs.success_spell == 'heal' and self.heal_pending:
                    # A casted Heal/Lesser Heal has ACTUALLY completed; release
                    # the conservative pushback watchdog immediately. Renew has
                    # its own distinct code and cannot satisfy this condition.
                    self.heal_pending = False
                    self.heal_cast_started = False
                    self.heal_cast_check_at = None
                    self._finish_heal_pause(now)
                    self.ready_at = min(self.ready_at, now)
                elif obs.success_spell == 'pain' and has_target:
                    self.last_pain = now
                    self.confirmed_pain_until = now + self.cfg.pain_duration_s
                elif (obs.success_spell == 'mind_blast' and has_target and
                      self.cfg.main_damage == 'mind_blast_wand' and
                      self.mb_opener_state == 'casting'):
                    # Mind Blast's confirmed completion releases Pain at the
                    # next scan, without an artificial 1.7-second gap.
                    self.mb_opener_state = 'done'
                    self.mb_cooldown_until = now + self.cfg.mind_blast_cooldown_s
                    self.ready_at = min(self.ready_at, now)
                elif obs.success_spell == 'smite':
                    # The game confirmed completion. Allow another Smite after
                    # a small configurable network/GCD margin instead of always
                    # waiting the conservative rank-independent 2.7-second timer.
                    # The casting flag is checked before any action is issued.
                    self.last_smite = now - self.cfg.smite_interval_s + self.cfg.smite_post_success_s
        # A Heal keypress that never began casting is not a long cast. On
        # readable casting telemetry, retry after the normal brief backoff;
        # unknown casting state retains the conservative fallback.
        if (self.heal_pending and self.heal_cast_check_at is not None and
                obs.casting is False and obs.heal_casting is False and
                not self.heal_cast_started and
                now - self.heal_cast_check_at >= self.cfg.heal_start_grace_s):
            self.heal_pending = False
            self.heal_cast_check_at = None
            self._finish_heal_pause(now)
            self.ready_at = min(self.ready_at,
                                max(self.gcd_ready_at, now + self.cfg.failed_heal_retry_s))
        # Spell-success telemetry can be dropped or restricted while the
        # independent cast-start/end state stays readable. A completed
        # start -> end transition releases the old 6.5s emergency timeout;
        # it does NOT claim the heal succeeded or that HP was restored. An
        # implausibly early cast end could mean an interruption, not a Heal;
        # retain the old safety window until at least 2 seconds have elapsed.
        if (self.heal_pending and self.heal_cast_started and
                obs.casting is False and obs.heal_casting is False and
                self.heal_cast_check_at is not None and
                now - self.heal_cast_check_at >= 2.0):
            self.heal_pending = False
            self.heal_cast_started = False
            self.heal_cast_check_at = None
            self._finish_heal_pause(now)
            self.ready_at = min(self.ready_at, max(self.gcd_ready_at, now + .15))
        # An unconfirmed Heal must not leave heal_pending set forever. A
        # missing cast-completion event (common on restricted clients) may
        # outlive the watchdog and otherwise block future Shield protection.
        # Never clear it while the client still reports an active cast.
        if (self.heal_pending and self.heal_cast_check_at is not None and
                now - self.heal_cast_check_at >= self.cfg.heal_cast_fallback_s and
                obs.casting is not True and obs.heal_casting is not True):
            self.heal_pending = False
            self.heal_cast_check_at = None
            self.heal_cast_started = False
            self._finish_heal_pause(now)
        # If a recent related cast failed, do not treat the attempt timer as
        # proof that Pain or Shield actually landed. A GCD-safe retry follows.
        if not (0 <= hp <= 1 and 0 <= mana <= 1 and 0 <= target <= 1):
            return Decision(None, "Sensor readings out of range; paused", stop=True)
        if hp <= .02:
            return Decision(None, "DEAD or health bar not visible; stopped", stop=True)
        if hp <= self.cfg.danger_below and mana <= self.cfg.heal_mana_min:
            return Decision(None, "Critical health and insufficient mana; stopped", stop=True)
        # Opt-in loot policy must match the actual loaded WoW addon settings.
        # Fail closed before any more pulls; never silently loot all items if
        # the user forgot /reload or left native Auto Loot enabled.
        if self.cfg.enable_loot_filter:
            from .loot_policy import quality_mask, flags_mask, whitelist_signature
            if (obs.loot_filter_state not in ('ready', 'running') or
                    obs.loot_filter_mask != quality_mask(self.cfg) or
                    obs.loot_filter_flags != flags_mask(self.cfg) or
                    obs.loot_filter_whitelist_sig != whitelist_signature(self.cfg)):
                return Decision(None,
                    'LOOT FILTER STOPPED: addon quality/whitelist rules mismatch, blocked, or WoW Auto Loot ON. '
                    'Apply Looting settings, disable native Auto Loot, and /reload.', stop=True)
        elif obs.loot_filter_state in ('ready', 'running', 'blocked', 'unsafe'):
            return Decision(None,
                'LOOT FILTER STOPPED: WoW addon has selective loot enabled but PriestBot does not. '
                'Apply matching settings and /reload.', stop=True)
        # Optional claim guard runs before movement and all offensive actions.
        # Fail CLOSED for selected targets when enabled: no attacking on unknown.
        if ((self.cfg.skip_tapped_targets or self.cfg.enable_patrol) and has_target
                and not (multi_count >= 2 and obs.target_attacking is True)):
            # A mob actively hitting us during a multi-pull must be defended
            # against even if its tap flag is unknown/denied. Otherwise the
            # normal tap guard can freeze the entire defensive rotation.
            if obs.tap_denied is True:
                self.tap_unknown_since = None
                self._clear_current_target()
                return self._act('clear_target', 'Target tagged by another player; skipped without attack', now)
            if obs.tap_denied is None:
                if self.tap_unknown_since is None:
                    self.tap_unknown_since = now
                if now - self.tap_unknown_since >= max(.5, self.cfg.tap_unknown_grace_s):
                    return Decision(None, 'Target tag unreadable; update PriestBridge and verify /pb tap. Attack suppressed.', stop=True)
                return Decision(None, 'Checking whether selected target is tagged; no attack')
        self.tap_unknown_since = None
        if has_target:
            self.behavior.enter('COMBAT', 'selected target under combat/target evaluation', now)
        # Eating is a reserved between-pull state, NOT a cast loop. Do not
        # issue any input while waiting for the Classic Well Fed threshold.
        # Enemy acquisition, combat, or sudden HP loss cancels the wait.
        if self.food_started_at is not None:
            unsafe = (has_target or obs.player_in_combat is not False or
                      (obs.mobs_attacking is not None and obs.mobs_attacking > 0) or
                      hp <= self.cfg.heal_below or
                      (self.food_start_hp is not None and hp < self.food_start_hp - .04))
            if unsafe:
                self.food_started_at = None
                self.food_start_hp = None
                return Decision(None, 'Food interrupted by combat/target/health; resume survival logic next scan')
            if obs.well_fed_aura == 'present':
                self.food_started_at = None
                self.food_start_hp = None
            elif now - self.food_started_at < max(10.5, self.cfg.food_eat_s):
                return Decision(None, 'Eating for Well Fed; no movement, targets, or spell keys')
            else:
                self.food_started_at = None
                self.food_start_hp = None
                # The next attempt is subject to food_retry_s. Unknown is not
                # confirmation, and we never blind-spam the bound food key.
                return Decision(None, 'Eating period completed; Well Fed=' +
                                str(obs.well_fed_aura or 'unavailable') + '; checking later')
        # Only react to NEW event counters, never a stale on-screen error.
        # Tie range/LoS to an offensive action issued in the last four seconds;
        # unrelated UI errors must not cause unwanted target changes.
        if obs.error_seq is not None:
            if self.observed_error_seq is None:
                self.observed_error_seq = obs.error_seq
            elif obs.error_seq != self.observed_error_seq:
                self.observed_error_seq = obs.error_seq
                if (obs.error == 'pain_resist' and has_target and
                        self.target_since is not None and
                        obs.pain_aura != 'present' and
                        0 <= now - self.last_pain_press_at <= self.cfg.pain_resist_window_s):
                    # A freshly correlated UNIT_COMBAT miss/resist can override
                    # the success-timer and an *estimated* (not proven) aura.
                    self._queue_pain_retry(now, 'miss/resist')
                if (obs.error in ('failed', 'cooldown') and
                        0 <= now - self.last_cast_press_at <= 4):
                    if obs.error == 'cooldown':
                        # "Spell is not ready yet" can reveal an unreported GCD
                        # or a spell cooldown. Never follow a rejected Shield
                        # immediately with an unprotected Heal.
                        self.gcd_ready_at = max(self.gcd_ready_at,
                                                now + self.cfg.wand_gcd_retry_s)
                        self.ready_at = max(self.ready_at, self.gcd_ready_at)
                    # Attribute a generic failure to the MOST RECENT spell,
                    # not an older Pain followed by an attempted Heal.
                    if (self.last_cast_kind == 'shield' and
                            self.heal_shield_attempts > 0 and
                            not self._shield_is_active(obs, now)):
                        # The client does not name generic failures. This is
                        # a suspected Shield failure, never proof of its cause.
                        # Allow only one GCD-safe confirmation retry below;
                        # do not impose the 19s proactive Shield refresh gap.
                        self.heal_shield_failed = True
                    if self.last_cast_kind == 'heal' and self.heal_pending:
                        self.heal_pending = False
                        self.heal_cast_started = False
                        self.heal_cast_check_at = None
                        self._finish_heal_pause(now)
                        self.ready_at = min(self.ready_at,
                                            max(self.gcd_ready_at,
                                                now + self.cfg.failed_heal_retry_s))
                    elif self.last_cast_kind == 'pain':
                        if (has_target and self.target_since is not None and
                                obs.pain_aura != 'present' and
                                0 <= now - self.last_pain_press_at <= self.cfg.pain_failed_window_s):
                            # A generic failed/cooldown event immediately
                            # following Pain is NOT guaranteed to identify the
                            # spell. But if no debuff was positively observed,
                            # allow a bounded GCD-safe retry rather than going
                            # straight to Wand on an estimated success aura.
                            self._queue_pain_retry(now, 'unconfirmed failed cast')
                        elif obs.pain_aura != 'present':
                            # Older error strips may arrive late; allow the
                            # normal aura timer to expire, but don't invent a
                            # fresh resist or an unbounded immediate retry.
                            self.last_pain = float('-inf')
                    elif (self.last_cast_kind == 'mind_blast' and
                          self.mb_opener_state == 'casting'):
                        self.mb_opener_state = 'pending'
                        self.mb_next_attempt_at = now + self.cfg.mind_blast_retry_delay_s
                        self.ready_at = min(self.ready_at, self.mb_next_attempt_at)
                        if self.mb_attempts >= self.cfg.mind_blast_max_attempts:
                            self.pending_skip_reason = 'Repeated Mind Blast failures'
                if (obs.error in ("range", "los", "facing") and has_target and
                    self.target_since is not None and
                    0 <= now - self.last_offensive_at <= 4.0):
                    # Movement is ONLY triggered by a new game-reported error.
                    # Tab targeting alone gives no directional/distance fix.
                    reliable = self.cfg.telemetry_source == 'addon' and obs.target_seq is not None
                    fleeing = target <= self.cfg.flee_target_hp_below
                    stationary = self.cfg.enable_stationary_tracking and reliable
                    if obs.error == 'los' and stationary:
                        if self.los_blocked_since is None:
                            self.los_blocked_since = now
                        self.los_retries += 1
                        self.los_retry_at = now + self.cfg.los_retry_s
                        self.pending_movement = None
                        # A failed attempt is not a successful wand hit/cast.
                        self.wand_active = False
                        self.melee_active = False
                        if self.last_offensive_kind == 'smite':
                            self.last_smite = float('-inf')
                        elif self.last_offensive_kind == 'pain':
                            self.last_pain = float('-inf')
                        elif (self.last_offensive_kind == 'mind_blast' and
                              self.mb_opener_state == 'casting'):
                            self.mb_opener_state = 'pending'
                            self.mb_next_attempt_at = now + self.cfg.los_retry_s
                        if (now - self.los_blocked_since >= self.cfg.los_wait_s or
                                self.los_retries > self.cfg.los_max_retries):
                            self.pending_skip_reason = 'Line of sight never recovered'
                    elif (obs.error == 'facing' and stationary and fleeing and
                          self.turn_pulses < self.cfg.turn_max_pulses):
                        self.pending_movement = 'turn_right'
                    elif (obs.error == 'facing' and stationary and fleeing):
                        self.pending_skip_reason = 'Fleeing target facing correction limit reached'
                    elif self.cfg.enable_movement and reliable and not stationary:
                        if obs.error == 'range' and (self.approach_pulses < self.cfg.approach_max_pulses or self._pull_range(obs, mana, now) is False):
                            self.pending_movement = 'vision_approach'
                            if self._pull_range(obs, mana, now) is False:
                                self.range_guided_approach = True
                                if self.approach_started_at is None:
                                    self.approach_started_at = now
                        elif obs.error == 'facing':
                            # Do not steer by a visible nameplate: the camera
                            # may be pointing somewhere the character is not.
                            # The measured 180-first sweep has its own bounded
                            # turn budget, independent of fine-steering pulses.
                            self.pending_movement = 'vision_face'
                        else:
                            self.pending_skip_reason = {'range': 'Approach limit reached',
                                                        'facing': 'Facing search limit reached',
                                                        'los': 'Line of sight blocked'}[obs.error]
                    else:
                        self.pending_skip_reason = {'range': 'Out of range',
                                                    'los': 'Line of sight blocked',
                                                    'facing': 'Not facing target'}[obs.error]
        if self.pending_skip_reason is not None:
            self.pending_movement = None
            reason = self.pending_skip_reason
            self.pending_skip_reason = None
            self.failed_targets += 1
            self._clear_current_target()
            if self.failed_targets >= self.cfg.max_failed_targets:
                return Decision(None, "Repeated unreachable targets; stopped", stop=True)
            # Clear immediately, ignoring the regular spell action delay.
            return self._act("clear_target", reason + "; clearing target", now)
        if self.target_since is not None:
            if confirmed_gone:
                self._clear_current_target()
                # Corpse can remain selected; explicit state decides, never HP.
            elif self.last_target_hp is not None:
                # Once nearly dead, even a single pixel of a native 160-unit
                # bar is meaningful. Retain the original higher 1.5pp threshold
                # for healthy mobs to avoid treating tiny image noise as damage.
                progress_floor = min(.015, max(.006, self.last_target_hp * .075))
                if target < self.last_target_hp - progress_floor:
                    self.last_progress_at = now
                    self.last_target_hp = target
                    self.offensive_stall_s = 0.0
                    self.failed_targets = 0
                    self._clear_los_wait()
                # Emergency cap is ABSOLUTE. Repeated successful Heals or a
                # constantly dropping HP bar cannot keep a bugged fight alive
                # indefinitely. In contrast, 38s is no longer a hard stop.
                elapsed = now - self.target_since
                if elapsed >= self.cfg.target_timeout_s:
                    damage_age = now - self.last_progress_at
                    return Decision(None,
                                    f"Target combat emergency cap reached "
                                    f"({elapsed:.1f}s engaged; last significant HP drop "
                                    f"{damage_age:.1f}s ago; target {target:.1%} HP; "
                                    f"active no-damage {self.offensive_stall_s:.1f}s)",
                                    stop=True)
                # Stuck-target detection counts offensive opportunity, not time
                # legitimately spent casting Heal. Heal can only pause this
                # clock for one bounded cast, never reset existing stalled time.
                if (not self.range_guided_approach and
                        self.offensive_stall_s >= self.cfg.stuck_timeout_s):
                    stalled = self.offensive_stall_s
                    if target <= (1.0 / 160) and obs.target_dead is False:
                        return Decision(None,
                                        f'Low-HP living target stalled: '
                                        f'{stalled:.1f}s without damage outside Heal '
                                        f'(target {target:.1%} HP); stopped',
                                        stop=True)
                    self._clear_current_target()
                    self.failed_targets += 1
                    self.status = "Target not losing HP; skipping"
                    if self.failed_targets >= self.cfg.max_failed_targets:
                        return Decision(None,
                                        f'Too many stuck targets; stopped '
                                        f'({stalled:.1f}s active no-damage)', stop=True)
                    if now >= self.ready_at:
                        return self._act("clear_target",
                                         f"Clearing stalled target after {stalled:.1f}s "
                                         f"without damage outside Heal", now)
        # Explicit defensive handoff: abandon any queued offensive movement or
        # Shoot activation, stop active wand auto-casts with the verified
        # opt-in macro, then wait for a COMPLETE GCD window after the stop.
        # Do not mistake the estimated initial Shoot cooldown for readiness:
        # a later auto-shot can start another GCD immediately before stop.
        urgent_heal = (self.cfg.use_heal and hp <= heal_trigger and
                       mana > self.cfg.heal_mana_min and not self.heal_pending)
        proactive_shield = (multi_count >= 2 and self.cfg.use_shield and
                            hp <= self.cfg.multi_mob_shield_below and
                            mana >= max(self.cfg.shield_mana_min,
                                        self.cfg.prepull_shield_mana_min) and
                            self._should_shield(obs, now, mana, emergency=True))
        fear_needed = self._should_psychic_scream(obs, now)
        defensive = urgent_heal or proactive_shield or fear_needed
        if defensive:
            self.wand_start_at = None
            self.pending_movement = None
            self.range_guided_approach = False
            self.target_sweep.reset()
            self.vision_missing_since = None
            if self.wand_active and self.cfg.stop_wand_before_heal:
                result = self._act('stop_wand',
                    'DEFENSE STEP 1/5: STOP Wand now -> WAIT full GCD -> '
                    'Shield -> Heal -> resume Wand', now)
                if result.action == 'stop_wand':
                    self.defense_wand_stop_wait_until = max(
                        self.gcd_ready_at, now + self.cfg.wand_gcd_retry_s + .15)
                    self.gcd_ready_at = max(
                        self.gcd_ready_at, self.defense_wand_stop_wait_until)
                return result
            if now < self.defense_wand_stop_wait_until:
                remaining = self.defense_wand_stop_wait_until - now
                return Decision(None,
                    f'DEFENSE WAIT STEP 2/5: wand stopped; holding all inputs '
                    f'{remaining:.1f}s for Shield/Heal GCD')
            if self.cfg.stop_wand_before_heal and obs.gcd_active is True:
                return Decision(None, 'DEFENSE WAIT STEP 2/5: game still reports active GCD '
                                'after Wand stopped; Shield not sent')
        # Fear first if two+ attackers are *confirmed* within eight yards.
        # Instant AoE control can create a Heal window without raising Heal HP.
        # The shared GCD gate prevents casting during Shield/Pain GCD; a
        # failed/unconfirmed fear is NOT silently retried (30s conservative).
        if fear_needed:
            if now < self.ready_at:
                return Decision(None, 'PSYCHIC SCREAM: waiting for cast readiness')
            return self._act('psychic_scream',
                f'EMERGENCY FEAR: {obs.mobs_near8} verified attackers within ~8 yd; '
                'control then resume 55% Heal policy (fear not confirmed)', now)
        # A player spell already being cast should not be interrupted by
        # attack/pain/shield key presses. Health sensor emergencies still stop above.
        if obs.casting is True:
            return Decision(None, "Casting; waiting for completion")
        # Power Word: Shield is the default first defensive spell at ANY
        # low-HP Heal trigger (single or multiple attackers). A keypress is
        # not proof that the protective aura landed. The current game's GCD
        # and the shared estimated timer gate every attempt through _act().
        #
        # After a missing/unconfirmed first Shield, make at most ONE retry
        # if HP/mana permit. If still unprotected, go straight to Heal rather
        # than indefinitely sacrificing life to repeated Shield attempts.
        # Existing Shield, recent successful Shield/Weakened Soul, disabled
        # Shield, and inadequate mana reserve are immediate Heal fallbacks.
        if ((urgent_heal or proactive_shield) and
                self.cfg.use_shield and
                not self._shield_is_active(obs, now) and
                now - self.last_shield_confirmed_at >= self.cfg.shield_lockout_s and
                mana >= max(self.cfg.shield_mana_min,
                            self.cfg.prepull_shield_mana_min)):
            # A proactive Shield may have been pressed shortly BEFORE HP
            # crossed the Heal threshold, yet failed under a wand GCD. Do not
            # let the generic 19s refresh gap suppress emergency protection
            # when no successful Shield was observed. Still honor the GCD,
            # spell lockout, and a minimum gap between keypresses.
            recent_unconfirmed = (self.heal_shield_attempts == 0 and
                                  now - self.last_shield >= self.cfg.wand_gcd_retry_s and
                                  now - self.last_shield < self.cfg.shield_interval_s)
            first = (self.heal_shield_attempts == 0 and
                     (self._should_shield(obs, now, mana, emergency=True) or recent_unconfirmed))
            retry = (self.heal_shield_attempts == 1 and
                     hp > self.cfg.shield_retry_critical_hp)
            if first or retry:
                if now < self.ready_at:
                    return Decision(None, 'Waiting for Shield readiness before low-HP Heal')
                reason = ('MULTI-AGGRO: early Power Word: Shield before Heal/GCD; '
                          'avoid cast pushback' if proactive_shield and not urgent_heal else
                          'DEFENSE STEP 3/5: Shield AFTER Wand-stop full GCD, '
                          'before casted Heal; Heal follows only after Shield GCD'
                          if first else
                          'DEFENSE STEP 3/5: Shield still unconfirmed; '
                          'retrying ONCE after GCD before Heal')
                result = self._act('shield', reason, now)
                if result.action == 'shield':
                    self.heal_shield_attempted = True
                    self.heal_shield_attempts += 1
                    self.heal_shield_failed = False
                return result
        if self.loot_stage is not None:
            loot = self._loot_step(obs, now)
            if loot is not None:
                return loot
        # A selected corpse after looting or a kill is NOT a living target,
        # but the safety-critical patrol motor rejects *all* selected targets.
        # Clear it explicitly, verify the addon target state on the next tick,
        # and never issue W while the corpse remains selected. This also covers
        # patrol with autonomous looting disabled or unavailable.
        if (self.cfg.enable_patrol and self.loot_stage is None and
                obs.target_exists is True and obs.target_dead is True and
                not self.post_loot_clear_pending and
                obs.player_in_combat is False and obs.mobs_attacking in (0, None)):
            self.post_loot_clear_pending = True
            self.post_loot_clear_attempts = 0
            self._clear_current_target()
        if self.post_loot_clear_pending:
            if obs.target_exists is False:
                # Target clearance was confirmed; patrol and Tab can resume.
                self.post_loot_clear_pending = False
                self.post_loot_clear_attempts = 0
            elif obs.target_exists is True and obs.target_dead is False:
                # A new living target was independently selected; hand over
                # to combat, never clear the new threat by accident.
                self.post_loot_clear_pending = False
                self.post_loot_clear_attempts = 0
            elif (obs.target_exists is True and obs.target_dead is True and
                  obs.player_in_combat is False and
                  obs.mobs_attacking in (0, None)):
                if now < self.ready_at:
                    return Decision(None, 'POST-LOOT: waiting to confirm corpse target clearance')
                if self.post_loot_clear_attempts >= 2:
                    return Decision(None,
                        'POST-LOOT STOPPED: corpse still targeted after two clear-target '
                        'attempts; check the /cleartarget macro key and addon target telemetry',
                        stop=True)
                self.post_loot_clear_attempts += 1
                return self._act('clear_target',
                    'POST-LOOT: clear dead corpse before walking or Tab scanning '
                    f'(attempt {self.post_loot_clear_attempts}/2)', now)
            elif obs.target_exists is None or obs.target_dead is None:
                return Decision(None,
                    'POST-LOOT WAIT: target state unreadable; no patrol movement')
            # If combat started, defensive actions retain priority; the
            # selected corpse will be cleared once combat is safely over.
        # Target selection is checked BEFORE any movement, DoT, Mind Blast,
        # auto-attack, or fresh pull. At low HP the existing shield/heal code
        # below remains authoritative; the gate runs again once recovered.
        if not (self.cfg.use_heal and hp <= heal_trigger and
                mana > self.cfg.heal_mana_min):
            if multi_count >= 2 and has_target and obs.target_attacking is True:
                # Don't spend a dangerous multi-pull Tab-cycling away from a
                # verified attacker we can already kill. Survive/focus it first.
                self.aggro_tab_pending = None
                self.aggro_sweep_active = False
            else:
                aggro_decision = self._attacker_first_decision(obs, has_target, now)
                if aggro_decision is not None:
                    return aggro_decision
        if self.los_blocked_since is not None:

            # No chase: the bot is planted in its field. Wait for the fleeing
            # mob to become castable, then issue a bounded offensive probe.
            # Defensive self-healing is still allowed during LoS recovery.
            if (self.cfg.use_heal and hp <= heal_trigger and
                    mana > self.cfg.heal_mana_min and now >= self.ready_at):
                return self._act('heal', self._heal_with_shield_explanation(
                    'Healing while waiting for line of sight', obs, now, mana), now)
            if now - self.los_blocked_since >= self.cfg.los_wait_s:
                self.failed_targets += 1
                self._clear_current_target()
                return self._act('clear_target', 'Line of sight timeout; no pursuit', now)
            if now < self.los_retry_at:
                return Decision(None, 'Line of sight blocked; waiting in place')
            self.los_retry_at = now + self.cfg.los_retry_s
            self.wand_active = False
            self.melee_active = False
        # Move only when safe and only while target remains selected.  The
        # engine does not know the target bearing and cannot path around walls.
        if self.pending_movement is not None:
            if (has_target and self.pending_movement in ('vision_approach', 'vision_face')
                    and self.vision_missing_since is not None
                    and obs.vision_target_x is not None
                    and obs.vision_target_confidence >= .85):
                # Clear the offscreen sweep immediately on reacquisition, even
                # while a long initial 180-degree motor pulse is settling.
                self.target_sweep.reset()
                self.vision_missing_since = None
                self.vision_last_turn_error = None
                self.vision_turn_no_progress = 0
                self.vision_crossing_count = 0
                self.turn_pulses = 0
            # Range/facing errors can queue movement *before* the normal
            # target-acquisition branch below. Never allow that pending W
            # action to bypass post-camera body alignment.
            if (has_target and self.camera_survey_needs_alignment and
                    self.cfg.enable_vision_approach and
                    not (self.cfg.use_heal and hp <= heal_trigger and
                         mana > self.cfg.heal_mana_min)):
                if now < self.ready_at:
                    return Decision(None, 'Waiting to align body after camera survey')
                self.camera_survey_needs_alignment = False
                return self._act('align_body_to_camera',
                    'Camera target acquired; align body before pending movement', now)
            if self.pending_movement == 'vision_approach' and self.range_guided_approach:
                current_range = self._pull_range(obs, mana, now)
                if current_range is True:
                    self.pending_movement = None
                    self.range_guided_approach = False
                    self.approach_started_at = None
                    self.approach_jump_pending = False
                    self.approach_jump_origin = None
                elif current_range is None:
                    return Decision(None, 'Opening spell range unreadable during approach; stopped', stop=True)
                elif (self.approach_started_at is not None and
                      now - self.approach_started_at >= self.cfg.approach_timeout_s):
                    return Decision(None, 'Spell range never became reachable; approach timed out', stop=True)
            if not has_target:
                self.pending_movement = None
                self.approach_jump_pending = False
            elif self.pending_movement is None:
                pass  # Spell became reachable; proceed to normal rotation.
            elif (self.cfg.use_heal and hp <= heal_trigger and
                  mana > self.cfg.heal_mana_min):
                return self._act('heal', self._heal_with_shield_explanation(
                    'Healing before movement: HP low', obs, now, mana), now)
            elif hp <= self.cfg.danger_below:
                return Decision(None, 'Low health: movement stopped', stop=True)
            elif now >= self.ready_at:
                kind = self.pending_movement
                if kind == 'vision_face':
                    # A *game-confirmed* "not facing" error is stronger
                    # evidence than camera-space x. Turn the CHARACTER 180
                    # degrees first, then widen alternating arcs on each
                    # subsequent failed spell probe. Never reset the sweep
                    # merely because the nameplate remains visible.
                    from .patrol import from_observation
                    sweep = self.facing_sweep.step(from_observation(obs), now)
                    if sweep.done:
                        self.pending_movement = None
                        return Decision(None, sweep.reason + '; stopped safely', stop=True)
                    if sweep.checkpoint:
                        self.pending_movement = None
                        return Decision(None, sweep.reason + '; retry offensive spell')
                    if sweep.action:
                        result = self._act(sweep.action, sweep.reason, now,
                                           duration_s=sweep.duration_s)
                        # _act clears normal steering intent after each key
                        # hold; measured sweeps must persist until checkpoint.
                        if result.action:
                            self.pending_movement = 'vision_face'
                        return result
                    return Decision(None, sweep.reason)
                if kind in ('vision_approach', 'vision_face'):
                    # Do NOT send W or a turn on a guessed red bar. The addon
                    # marks the actual selected nameplate; CV sees that marker.
                    if not self.cfg.enable_vision_approach:
                        return Decision(None, 'Blind walking disabled: enable selected-nameplate vision', stop=True)
                    if (obs.vision_target_x is None or
                            obs.vision_target_confidence < .85):
                        if self.vision_missing_since is None:
                            self.vision_missing_since = now
                        elapsed = now - self.vision_missing_since
                        if elapsed >= max(0.5, self.cfg.vision_marker_grace_s):
                            # A selected enemy can be completely BEHIND us.
                            # Search in expanding left/right arcs, measured by
                            # fresh addon facing. No speculative W or camera
                            # drags, and no turns without readable telemetry.
                            from .patrol import from_observation
                            sweep = self.target_sweep.step(from_observation(obs), now)
                            if sweep.done:
                                self.pending_movement = None
                                return Decision(None, sweep.reason + '; safely skipping target', stop=True)
                            if sweep.action:
                                result = self._act(sweep.action, sweep.reason, now,
                                                   duration_s=sweep.duration_s)
                                self.pending_movement = kind
                                return result
                            return Decision(None, sweep.reason)
                        return Decision(None, 'Selected target temporarily out of view; waiting without moving')
                    if self.vision_missing_since is not None:
                        # The camera may have been moved manually while the
                        # marker was missing; discard stale turn feedback.
                        self.vision_last_turn_error = None
                        self.vision_turn_no_progress = 0
                        self.vision_recent_crossing = False
                        self.vision_crossing_count = 0
                        self.turn_pulses = 0  # sweeping uses a separate bounded budget
                        self.target_sweep.reset()
                    self.vision_missing_since = None
                    offset = obs.vision_target_x - .5
                    if self.vision_last_turn_error is not None:
                        previous = self.vision_last_turn_error
                        # Positive turn_right should move a right-hand target
                        # LEFT toward center; left is the inverse.
                        displacement = ((previous - offset) *
                                        self.vision_last_turn_direction)
                        crossed = previous * offset < 0
                        self.vision_recent_crossing = crossed
                        if crossed:
                            self.vision_crossing_count = min(5, self.vision_crossing_count + 1)
                        if displacement > .008 and self.vision_last_turn_duration > 0:
                            observed_rate = displacement / self.vision_last_turn_duration
                            # A short 50ms keypress can swing the marker across
                            # most of the screen. The old 5/s ceiling discarded
                            # precisely this evidence and overestimated the
                            # next correction. Clip plausible fast motion.
                            if 0.20 <= observed_rate <= 12.0:
                                self.vision_turn_response_per_s = (
                                    .55 * self.vision_turn_response_per_s +
                                    .45 * min(observed_rate, 8.0))
                        if displacement < .008 or abs(offset) >= abs(previous) - .010:
                            self.vision_turn_no_progress += 1
                        else:
                            self.vision_turn_no_progress = 0
                        self.vision_last_turn_error = None
                        if self.vision_turn_no_progress >= 5:
                            return Decision(None, 'Five steering corrections failed to converge; stopped safely', stop=True)
                    self._vision_error_last_sample = offset
                    if abs(offset) > .06:
                        if self.turn_pulses >= self.cfg.turn_max_pulses:
                            return Decision(None, 'Selected target steering turn limit reached', stop=True)
                        direction = 'turn_right' if offset > 0 else 'turn_left'
                        # Proportional, observed-response motor control. The old
                        # fixed 220ms turn swung x=.41 -> .80 -> .40 repeatedly.
                        # Each additional center crossing reduces subsequent
                        # pulse lengths rather than repeating a 50ms minimum.
                        rate = max(.35, self.vision_turn_response_per_s)
                        pulse = .65 * abs(offset) / rate
                        pulse *= .80 ** self.vision_crossing_count
                        floor = .025 if self.vision_crossing_count else .050
                        pulse = max(floor, min(max(.05, self.cfg.turn_pulse_s), .16, pulse))
                        result = self._act(direction,
                            f'Adaptive steering {direction}: x={obs.vision_target_x:.2f}, '
                            f'pulse={pulse*1000:.0f}ms, overshoots={self.vision_crossing_count}',
                            now, duration_s=pulse)
                        self.pending_movement = kind
                        return result
                    self.vision_crossing_count = 0  # centered; next target gets normal gain
                    if kind == 'vision_face':
                        # Face error at a nearly centered nameplate: bounded
                        # probe turn then retry the ranged spell. No W here.
                        if self.turn_pulses >= self.cfg.turn_max_pulses:
                            return Decision(None, 'Facing search limit reached; stopped', stop=True)
                        result = self._act('turn_right', 'Vision facing probe; target appears centered', now)
                        self.pending_movement = None
                        return result
                    if self.approach_jump_pending:
                        # W has already been released after verified lack of
                        # displacement; never issue another blind W hold first.
                        recovered = self._approach_jump_step(obs, now)
                        if recovered is not None:
                            return recovered
                    if (not self.range_guided_approach and
                            self.approach_pulses >= self.cfg.approach_max_pulses):
                        return Decision(None, 'Visual approach fallback limit reached; stopped', stop=True)
                    # Longer W holds when the addon confirms out-of-range.
                    # Unknown range uses the shorter pre-existing fallback.
                    long_step = max(.45, min(1.4, self.cfg.approach_long_step_s))
                    step = ((long_step if abs(offset) <= .03 else min(.70, long_step))
                            if self._pull_range(obs, mana, now) is False else self.cfg.approach_pulse_s)
                    continuous = (self.cfg.continuous_range_approach and
                                  self.range_guided_approach and
                                  self._pull_range(obs, mana, now) is False and
                                  abs(offset) <= .03 and
                                  obs.target_exists is True and
                                  obs.target_dead is False)
                    if continuous:
                        return self._act('move_forward',
                            ('Continuous camera-facing RMB+LMB approach' if
                             self.cfg.mouse_forward_after_camera_survey
                             else 'Continuous W approach') +
                            '; monitoring spell range and selected-target vision',
                            now, duration_s=step, continuous_range_walk=True)
                    return self._act('move_forward',
                        f"{'Both-mouse camera-facing' if self.cfg.mouse_forward_after_camera_survey else 'W'} forward hold {step:.2f}s, x={obs.vision_target_x:.2f}; recheck spell range",
                        now, duration_s=step)
                if kind == 'move_forward' and self.cfg.enable_movement:
                    return Decision(None, 'Blind forward step suppressed; vision required', stop=True)
                reason = ('Approaching target in one bounded forward step' if kind == 'move_forward'
                          else 'Turning right slightly to face target')
                return self._act(kind, reason, now)
            else:
                return Decision(None, 'Waiting before safe movement pulse')
        if now < self.ready_at:
            return Decision(None, self.status)
        while self.action_times and now-self.action_times[0] > 60:
            self.action_times.popleft()
        if len(self.action_times) >= self.cfg.max_cast_per_minute:
            return Decision(None, "Action-rate safety limit; stopped", stop=True)
        # If death is not readable and the optical bar reaches zero during
        # an existing fight, pause instead of tabbing into another attacker.
        if (target == 0 and not confirmed_gone and obs.target_dead is not False
                and self.target_since is not None):
            if self.ambiguous_zero_since is None:
                self.ambiguous_zero_since = now
            if now - self.ambiguous_zero_since >= 2.0:
                return Decision(None, 'Zero optical HP; unable to confirm death; stopped', stop=True)
            return Decision(None, 'Zero optical HP; waiting for death confirmation')
        self.ambiguous_zero_since = None
        if not has_target:
            self._clear_current_target()
            if self.patrol_resume_pending:
                self.patrol_resume_pending = False
                if self.cfg.enable_patrol:
                    # A finished pull returns directly to the route instead
                    # of restarting the complete 360-degree survey. Healing,
                    # drinking, combat and all movement guards still run.
                    self.patrol_active = True
                    self.search_sweep_active = False
                    self.search_sweep_needs_tab = False
                    self.behavior.schedule_patrol_survey(
                        now, self.cfg.patrol_full_sweep_interval_s)
            if not self.patrol_active and not self.search_sweep_active:
                self.behavior.enter('SEARCH', 'no selected living target', now)
            if self.no_target_since is None:
                self.no_target_since = now
            if not self.cfg.enable_patrol and now - self.no_target_since > self.cfg.max_no_target_s:
                return Decision(None, "No reachable mobs for too long; stopped", stop=True)
            recovery = now < self.multi_mob_recovery_until
            safe_pull_hp = .92 if recovery else self.cfg.heal_below
            if self.cfg.use_heal and hp <= safe_pull_hp and mana > self.cfg.heal_mana_min:
                if now - self.last_between_heal_at >= self.cfg.between_heal_retry_s:
                    self.last_between_heal_at = now
                    return self._act("heal", self._heal_with_shield_explanation(
                        "Healing between mobs", obs, now, mana), now)
                return Decision(None, "Waiting after between-mob healing attempt")
            if recovery and hp < .90:
                return Decision(None, 'MULTI-AGGRO RECOVERY: waiting for safer health before new pull')
            if recovery and mana < .55:
                self.resting = True
            if mana < self.cfg.drink_below:
                self.resting = True
            if self.resting:
                if mana >= self.cfg.resume_mana:
                    self.resting = False
                    self.drinking = False
                elif self.cfg.enable_drink:
                    self.behavior.enter('REST', 'recovering mana', now)
                    if now - self.last_drink >= 24:
                        return self._act("drink", "Drinking between mobs", now)
                    return Decision(None, "Recovering mana with water")
                else:
                    self.behavior.enter('REST', 'waiting for natural mana regeneration', now)
                    return Decision(None, "Waiting for natural mana regeneration")
            if (self.cfg.use_well_fed and obs.well_fed_aura == 'absent' and
                    obs.player_in_combat is False and
                    (obs.mobs_attacking is None or obs.mobs_attacking == 0) and
                    hp >= max(self.cfg.food_min_hp, self.cfg.heal_below) and
                    now - self.last_food >= max(30.0, self.cfg.food_retry_s) and
                    not self.drinking and not self.resting and obs.casting is not True):
                self.food_start_hp = hp
                return self._act('food', 'Well Fed missing; using bound stat food between pulls', now)
            # Buff upkeep must run BEFORE the patrol fast path. Previously
            # active A <-> B travel returned early and starved both buffs.
            # Never try a self buff while casting, fighting, or looting.
            upkeep = self._maybe_self_buff(obs, now, mana)
            if upkeep is not None:
                return upkeep
            if (self.cfg.enable_patrol and self.patrol_nav is not None and
                    self.patrol_nav.paused_reason):
                # A previously confirmed hard fault can also surface while
                # a survey is still active. Never restart the stationary
                # search state machine instead of addressing a broken route.
                fault = 'PATROL PAUSED: ' + self.patrol_nav.paused_reason
                self.patrol_active = False
                self.search_sweep_active = False
                self.search_sweep_needs_tab = False
                self.behavior.enter('PAUSED', fault, now)
                return Decision(None,
                    fault + '; patrol stopped instead of repeating 360-degree searches. '
                    'Check movement bindings, PriestBridge position and route before restarting.',
                    stop=True)
            if self.cfg.enable_patrol and self.patrol_active:
                # Long travel segments are separated by full surrounding mob
                # scans. Count observed displacement (not requested W holds),
                # and do not count off-route combat recovery as a stride.
                if self.patrol_nav is not None:
                    from .patrol import from_observation
                    self.patrol_nav.record_patrol_progress(from_observation(obs))
                stride_due = (self.patrol_nav is not None and
                              self.patrol_nav.recovery_index is None and
                              self.patrol_nav.stride_yards >= self.cfg.patrol_stride_yards)
                # The time-based survey is only a backup during *actual*
                # travel. A stationary endpoint, stale position, or broken
                # motor must not trigger 360 after 360 on the same spot.
                periodic_progress = (self.patrol_nav is not None and
                                     self.patrol_nav.recovery_index is None and
                                     self.patrol_nav.stride_yards >=
                                     min(5.0, max(2.0, self.cfg.patrol_stride_yards * .35)))
                periodic_due = (periodic_progress and
                                self.behavior.patrol_survey_due(
                                    now, enabled=self._can_sector_sweep()))
                patrol_scan_allowed = (self.cfg.enable_movement and
                                       self.cfg.input_mode == 'foreground' and
                                       self.cfg.telemetry_source == 'addon' and
                                       not self.cfg.enable_stationary_tracking)
                if ((stride_due and patrol_scan_allowed or periodic_due) and
                        obs.player_in_combat is False and
                        obs.mobs_attacking in (0, None)):
                    self.patrol_active = False
                    self.search_sweep_active = True
                    self.search_sweep_turns_done = 0
                    self.search_sweep_needs_tab = False
                    self.no_target_attempts = max(2, self.no_target_attempts)
                    distance_yards = self.patrol_nav.stride_yards if self.patrol_nav else 0.
                    if self.patrol_nav is not None:
                        self.patrol_nav.reset_stride()
                    self.behavior.enter('SURVEY',
                        f'completed {distance_yards:.1f}-yard patrol stride; 360-degree mob search'
                        if stride_due else 'periodic mob search while patrolling', now)
                else:
                    return self._patrol_or_stationary_search(obs, now)
            if now < self.next_search_at:
                return Decision(None, "Waiting for nearby mob respawns")
            # Tab alone preferentially searches the current view. After two
            # misses, survey sectors by rotating the CHARACTER in place and
            # pressing Tab after each short turn. Never spin while selected,
            # casting, resting, or in background/manual telemetry mode.
            can_sweep = (self._can_sector_sweep() or
                         (self.cfg.enable_patrol and self.search_sweep_active and
                          self.cfg.enable_movement and self.cfg.input_mode == 'foreground'
                          and self.cfg.telemetry_source == 'addon' and
                          not self.cfg.enable_stationary_tracking))
            if can_sweep and (self.search_sweep_active or self.no_target_attempts >= 2):
                self.search_sweep_active = True
                self.behavior.enter('SURVEY', 'searching all surrounding camera sectors', now)
                if self.search_sweep_needs_tab:
                    self.search_sweep_needs_tab = False
                    self.no_target_attempts += 1
                    result = self._act('next_target',
                        f'Scanning surrounding mobs, sector {self.search_sweep_turns_done}', now)
                    if (result.action == 'next_target' and self.cfg.camera_search_enabled
                            and not self.camera_survey_unavailable):
                        self.ready_at = now + max(.1, min(.6,
                            self.cfg.camera_survey_tab_settle_s))
                    return result
                if self.search_sweep_turns_done >= max(1, min(30, self.cfg.search_sweep_turns)):
                    self.search_sweep_active = False
                    self.search_sweep_turns_done = 0
                    self.no_target_attempts = 0
                    if self.cfg.enable_patrol and self.patrol_nav is not None and self.patrol_nav.paused_reason:
                        # Never claim to be searching for respawns if the
                        # requested route actually has a terminal navigator fault.
                        fault = 'PATROL PAUSED: ' + self.patrol_nav.paused_reason
                        self.patrol_active = False
                        self.behavior.enter('PAUSED', fault, now)
                        return Decision(None, fault + '; recorded route cannot resume', stop=True)
                    if self.cfg.enable_patrol:
                        self.patrol_active = True
                        if self.patrol_nav is not None:
                            self.patrol_nav.reset_stride()
                        self.next_search_at = now
                        self.behavior.schedule_patrol_survey(
                            now, self.cfg.patrol_full_sweep_interval_s)
                        self.behavior.enter('PATROL', 'sector sweep complete; continue recorded route', now)
                        return Decision(None, 'Completed mob scan; starting recorded patrol loop')
                    self.next_search_at = now + self.cfg.respawn_wait_s
                    if (isinstance(self.cfg.patrol_route, dict) and
                            self.cfg.patrol_route.get('mode') == 'ping_pong'):
                        reason = ('PATROL OFF: saved A <-> B route is disabled; '
                                  'enable the patrol checkbox in Setup & Tools')
                        self.behavior.enter('SEARCH', reason, now)
                        return Decision(None, reason)
                    self.behavior.enter('SEARCH', 'sector sweep complete; respawn retry scheduled', now)
                    return Decision(None, 'Completed bounded surrounding-mob scan; waiting for respawns')
                self.search_sweep_turns_done += 1
                self.search_sweep_needs_tab = True
                pulse = max(.08, min(.65, self.cfg.search_sweep_turn_s))
                if self.cfg.camera_search_enabled and not self.camera_survey_unavailable:
                    self.camera_survey_needs_alignment = True
                    self.camera_survey_mouse_approach = True
                    # Left-button drag rotates the camera only; body and W are
                    # untouched until a target is selected and vision takes over.
                    result = self._act('camera_pan_right',
                        f'Camera-only mob survey {self.search_sweep_turns_done}/'
                        f'{self.cfg.search_sweep_turns} (character stationary)', now)
                    if result.action == 'camera_pan_right':
                        self.ready_at = now + max(.1, min(.6,
                            self.cfg.camera_survey_pan_settle_s))
                    return result
                return self._act('turn_right',
                                 f'Legacy character sector {self.search_sweep_turns_done}/'
                                 f'{self.cfg.search_sweep_turns} (turn in place)',
                                 now, duration_s=pulse)
            if (self.cfg.enable_patrol and not self.cfg.enable_sector_search
                    and self.no_target_attempts >= 3):
                self.patrol_active = True
                self.behavior.schedule_patrol_survey(
                    now, self.cfg.patrol_full_sweep_interval_s)
                return self._patrol_or_stationary_search(obs, now)
            if self.no_target_attempts >= self.cfg.max_failed_targets:
                self.no_target_attempts = 0
                self.next_search_at = now + self.cfg.respawn_wait_s
                return Decision(None, "Waiting for mob respawns before searching again")
            # Other prep spells retain the first-search-attempt policy;
            # periodic Fortitude/Inner Fire upkeep is handled above, even
            # during patrol or after unsuccessful searches.
            if self.no_target_attempts == 0:
                if (self.cfg.use_renew and hp < self.cfg.renew_below and
                        mana >= self.cfg.renew_mana_min and
                        now - self.last_renew >= self.cfg.renew_interval_s):
                    # Time-based, not claimed as confirmed aura uptime. Do not
                    # refresh every tick while the HoT is still healing.
                    return self._act('renew', 'Renew between pulls: HP below threshold', now)
                if (mana >= self.cfg.prepull_shield_mana_min and
                        self._should_shield(obs, now, mana)):
                    return self._act('shield', 'Power Word: Shield before next pull', now)
            self.no_target_attempts += 1
            return self._act("next_target", "Searching for a hostile target", now)
        # Existing target may be acquired by tab (or manually).
        if self.target_since is None:
            self.self_buff_idle_attempts.clear()
            self.target_since = now
            self.last_progress_at = now
            self.last_target_hp = target
            self.offensive_stall_s = 0.0
            self.stall_clock_at = now
            self.heal_pause_from = None
            self.heal_pause_until = None
            self.wand_active = False
            self.melee_active = False
            self.last_smite = float('-inf')
            if self.cfg.main_damage == 'mind_blast_wand':
                # A newly acquired live target can be opened immediately, even
                # if the preceding Tab input used the generic action delay.
                self.ready_at = min(self.ready_at, now)
            self.last_pain = float('-inf')
            self.confirmed_pain_until = float('-inf')
            # Retain failures across consecutive unreachable pulls; reset on damage.
            self.no_target_attempts = 0
            self.no_target_since = None
            self.next_search_at = 0.0
            self.search_sweep_active = False
            self.search_sweep_turns_done = 0
            self.search_sweep_needs_tab = False
            self.vision_missing_since = None
            self.patrol_active = False
            self.patrol_probe_next = False
            if (self.cfg.enable_patrol and
                    self.cfg.patrol_route.get('mode') == 'ping_pong'):
                self.patrol_resume_pending = True
            # Preserve travel direction during combat. If a pull displaces us,
            # rejoin the closest recorded waypoint before resuming the route.
            if self.patrol_nav is not None:
                if self.patrol_nav.route.get('mode') == 'ping_pong':
                    self.patrol_nav.interrupt_for_combat()
                else:
                    # Legacy closed loops did not record dense breadcrumbs.
                    # Preserve their previous safe reset-on-combat semantics.
                    self.patrol_nav = None
        # Survival always outranks attack.
        if self.cfg.use_heal and hp <= heal_trigger and mana > self.cfg.heal_mana_min:
            return self._act("heal", self._heal_with_shield_explanation(
                (f"MULTI-AGGRO ({multi_count}): priority Heal after GCD readiness"
                 if multi_count >= 2 else "DEFENSE STEP 4/5: casting Heal after GCD readiness"),
                obs, now, mana), now)
        if hp <= self.cfg.danger_below and mana < self.cfg.heal_mana_min:
            return Decision(None, "Unable to heal at critical health", stop=True)
        if self.camera_survey_needs_alignment and self.cfg.enable_vision_approach:
            # A centered enemy after camera freelook is NOT necessarily in
            # front of the character. This one-time RMB mouselook alignment
            # must precede any W step or offensive spell.
            if now < self.ready_at:
                return Decision(None, 'Waiting to align character heading after camera scan')
            self.camera_survey_needs_alignment = False
            return self._act('align_body_to_camera',
                             'Target found by camera; align character facing to camera before attack', now)
        # Restricted aura APIs can report a false "absent" for an active aura.
        # A confirmed successful cast on this target is more reliable than a
        # nil-by-name query. Never let a false absence erase the cast estimate.
        # Estimates are intentionally time-limited and reset on target change.
        # Shield can be absorbed before its nominal duration; retain the
        # existing conservative 15s Weakened Soul rule for an explicit absent
        # reading from an older addon. The updated addon reports unknown when
        # lookup cannot be trusted, preserving the full confirmed estimate.
        pain_present = (obs.pain_aura in ('present', 'estimated') or
                        now < self.confirmed_pain_until)
        pain_gap = (self.cfg.aura_retry_s if obs.pain_aura == 'absent' else self.cfg.pain_interval_s)
        if self._should_shield(obs, now, mana):
            return self._act("shield", "Shield missing/expired; attempting Power Word: Shield", now)
        # v0.28: range is the goal, not a small pulse quota. Only the
        # currently selected target's verified nameplate can guide travel.
        # Begin approaching before the first offensive cast, never during a
        # stationary farmer mode or when the range API has no clear answer.
        if (self.cfg.enable_movement and self.cfg.enable_vision_approach and
                not self.cfg.enable_stationary_tracking and
                self.cfg.telemetry_source == 'addon' and
                self.cfg.main_damage != 'melee' and
                self.target_since is not None and
                self.last_offensive_at < self.target_since and
                self._pull_range(obs, mana, now) is False):
            self.range_guided_approach = True
            if self.approach_started_at is None:
                self.approach_started_at = now
            self.pending_movement = 'vision_approach'
            return Decision(None, 'Opening spell out of range; aligning selected target')
        if (multi_count >= 2 and self.cfg.defensive_kiting_enabled and
                self.cfg.input_mode == 'foreground' and
                obs.player_in_combat is True and obs.target_exists is True and
                obs.mobs_attacking is not None and obs.mobs_attacking >= 2 and
                obs.mobs_near8 is not None and obs.mobs_near8 >= 2 and
                obs.shield_aura == 'present' and
                (obs.pain_aura == 'present' or now < self.confirmed_pain_until) and
                heal_trigger < hp < self.cfg.multi_mob_shield_below and
                obs.casting is False and obs.gcd_active is False and
                now >= self.kite_next_at and self.kite_pulses < 2 and
                not self.heal_pending and not self.wand_active):
            from .patrol import safe_kite_strafe, from_observation
            action = safe_kite_strafe(self.patrol_nav, from_observation(obs))
            if action:
                self.kite_pulses += 1
                self.kite_next_at = now + 4.0
                return self._act(action, 'MULTI-AGGRO KITE: short safe strafe '
                                 'along verified trail; hold spells until movement stops',
                                 now, duration_s=.24)
        if self.pain_retry_pending:
            # Only a positively readable debuff cancels a failure signal;
            # estimated aura reflects cast acceptance, not application.
            if (obs.pain_aura == 'present' or not self.cfg.use_pain or
                    target < self.cfg.pain_min_target_hp):
                self.pain_retry_pending = False
                self.pain_retry_reason = None
            elif mana < self.cfg.dot_mana_min:
                self.pain_retry_pending = False
                self.pain_retry_reason = None
                self.pain_suppressed_for_target = True
            elif now < self.pain_retry_at:
                return Decision(None, 'Waiting for Pain GCD before bounded failure retry')
            else:
                cause = self.pain_retry_reason or 'miss/resist'
                return self._act('pain', f'Recasting Shadow Word: Pain after {cause} '
                                 f'(retry {self.pain_resist_retries}/{self.cfg.pain_max_resist_retries})', now)
        if multi_count >= 2 and self.cfg.main_damage == 'mind_blast_wand':
            # Mana and uninterrupted GCDs are much more valuable for Shield/Heal.
            # SW:P and Wand remain available; do not restart an expensive opener.
            self.mb_opener_state = 'done'
        if self.cfg.main_damage == 'mind_blast_wand' and self.mb_opener_state != 'done':
            if self.mb_opener_state == 'casting':
                # v0.8+ addons identify confirmed completions above. If the
                # success event is lost, fall back after the cast + margin.
                # A known failed cast instead sets this state back to pending.
                if now < self.mb_attempted_at + self.cfg.mind_blast_cast_fallback_s:
                    return Decision(None, 'Waiting for Mind Blast to finish')
                self.mb_opener_state = 'done'
                self.mb_cooldown_until = now + self.cfg.mind_blast_cooldown_s
                self.ready_at = min(self.ready_at, now)
            else:
                if mana < self.cfg.mind_blast_mana_min:
                    # If mana is too low for MB, keep fighting with wand instead
                    # of stalling indefinitely on a target.
                    self.mb_opener_state = 'done'
                elif now < self.mb_cooldown_until:
                    return Decision(None, 'Waiting for Mind Blast cooldown before opening')
                elif now < self.mb_next_attempt_at:
                    return Decision(None, 'Retrying Mind Blast after failed cast')
                else:
                    return self._act('mind_blast', 'Opening target with Mind Blast', now)
        if (self.cfg.use_pain and target >= self.cfg.pain_min_target_hp and
                not self.pain_suppressed_for_target and
                not pain_present and now - self.last_pain >= pain_gap and
                mana >= self.cfg.dot_mana_min):
            return self._act("pain", "Pain missing/expired; attempting Shadow Word: Pain", now)
        if self.cfg.main_damage == "smite":
            if mana >= self.cfg.smite_mana_min:
                if now - self.last_smite >= self.cfg.smite_interval_s:
                    return self._act("smite", "Casting Smite", now)
                return Decision(None, "Waiting for next Smite")
            if self.cfg.melee_when_oom:
                if not self.melee_active:
                    return self._act("melee", "Low mana; switching to melee auto-attack", now)
                return Decision(None, "Low mana; melee auto-attacking")
            return Decision(None, "Mana too low for Smite; monitoring")
        if self.cfg.main_damage in ("wand", "mind_blast_wand"):
            if not self.wand_active:
                if self.wand_start_at is not None and now < self.wand_start_at:
                    return Decision(None, "Waiting for Pain GCD before wanding")
                reason = ("DEFENSE STEP 5/5: resuming Wand after Heal"
                          if self.wand_resume_after_heal else
                          "Starting wand once after Pain GCD" if self.wand_start_at is not None
                          else "Starting wand auto-attack")
                return self._act("wand", reason, now)
            return Decision(None, "Wanding; watching target HP")
        if self.cfg.main_damage == "melee":
            if not self.melee_active:
                return self._act("melee", "Starting melee auto-attack", now)
            return Decision(None, "Melee auto-attacking")
        return Decision(None, "Unknown damage mode; stopped", stop=True)

    def _shield_is_active(self, obs: Observation, now: float) -> bool:
        """Only an actually readable buff confirms Shield is still present.

        Spell-success estimates can survive after the absorb is depleted.
        They are useful for the Weakened Soul time lock, not for protection.
        """
        return obs.shield_aura == 'present'

    def _pull_range(self, obs: Observation, mana: float, now: float) -> bool | None:
        """Read the ranged spell the active rotation will try first."""
        needs_pain = (self.cfg.use_pain and obs.target_hp >= self.cfg.pain_min_target_hp and
                      mana >= self.cfg.dot_mana_min and
                      obs.pain_aura not in ('present', 'estimated') and
                      now >= self.confirmed_pain_until)
        if self.cfg.main_damage == 'mind_blast_wand':
            if (self.mb_opener_state != 'done' and
                    mana >= self.cfg.mind_blast_mana_min and
                    now >= self.mb_cooldown_until):
                return obs.mind_blast_range
            return obs.pain_range if needs_pain else obs.shoot_range
        if self.cfg.main_damage == 'wand':
            return obs.pain_range if needs_pain else obs.shoot_range
        if self.cfg.main_damage == 'smite':
            return obs.pain_range if needs_pain else obs.smite_range
        return None

    def _heal_with_shield_explanation(self, label: str, obs: Observation,
                                      now: float, mana: float) -> str:
        """Explain why emergency Shield was not pressed before this Heal.

        An issued Shield key is NOT proof that its protective aura landed.
        Explanations are logged on the subsequent Heal action, not every scan.
        """
        if not self.cfg.use_shield:
            detail = 'Shield skipped: disabled in Farm settings'
        elif obs.shield_aura == 'present':
            detail = 'Shield skipped: aura confirmed present'
        elif now - self.last_shield_confirmed_at < self.cfg.shield_lockout_s:
            detail = ('Shield not recast: prior successful Shield within 15s '
                      '(likely Weakened Soul); current absorb not verified')
        elif self.heal_shield_attempts >= 2:
            detail = ('Shield skipped: already attempted twice this low-HP episode '
                      'without confirmation; proceeding to Heal, not guaranteed protected')
        elif self.heal_shield_attempted:
            detail = ('Shield skipped: already attempted this low-HP episode; '
                      'success not guaranteed; emergency fallback')
        elif mana < max(self.cfg.shield_mana_min, self.cfg.prepull_shield_mana_min):
            detail = 'Shield skipped: mana reserve for Shield plus Heal not met'
        elif now - self.last_shield < self.cfg.aura_retry_s:
            detail = 'Shield skipped: recent Shield keypress; retry interval not elapsed'
        elif obs.shield_aura == 'estimated':
            detail = 'WARNING: Shield aura estimated but not confirmed; protection uncertain'
        elif not self._should_shield(obs, now, mana, emergency=True):
            detail = 'Shield skipped: not eligible; verify aura and settings'
        else:
            # A second safety net: diagnostics must expose an unexpected
            # shield-ready-to-heal fallthrough rather than suggesting a buff.
            detail = 'WARNING: Shield eligible but not attempted before Heal'
        return f'{label} ({detail})'

    def _should_shield(self, obs: Observation, now: float, mana: float,
                       *, emergency: bool = False) -> bool:
        """Prefer verified protection in emergencies; avoid idle recast spam.

        Outside emergencies, retain the last successful cast's duration
        estimate when aura inspection is restricted. In an emergency that
        estimate cannot prove the absorb survived incoming damage.
        """
        if emergency:
            shield_present = self._shield_is_active(obs, now)
            shield_gap = self.cfg.aura_retry_s
        else:
            shield_present = (obs.shield_aura in ('present', 'estimated') or
                              (obs.shield_aura in (None, 'unknown') and
                               now < self.confirmed_shield_until))
            shield_gap = (self.cfg.aura_retry_s if obs.shield_aura == 'absent'
                          else self.cfg.shield_interval_s)
        return (self.cfg.use_shield and not shield_present and
                now - self.last_shield >= shield_gap and
                now - self.last_shield_confirmed_at >= self.cfg.shield_lockout_s and
                mana >= self.cfg.shield_mana_min)

    def _maybe_self_buff(self, obs: Observation, now: float, mana: float) -> Decision | None:
        """Out-of-combat self-buff upkeep, including moving A/B patrols.

        Calling this before patrol navigation allows a missing buff to be
        restored during patrol; unlike the old first-Tab-only check, buffing
        doesn't depend on `no_target_attempts == 0`. A failed keybind with a
        readable absent aura may retry after a bounded 20s, not every tick.
        The idle retry guard resets on a newly acquired living target.
        """
        if (obs.player_in_combat is True or
                (obs.mobs_attacking is not None and obs.mobs_attacking > 0) or
                (obs.mobs_engaged is not None and obs.mobs_engaged > 0) or
                obs.casting is True or self.loot_stage is not None or
                self.heal_pending or self.drinking or self.resting):
            return None
        for kind, aura, label in (
                ('fortitude', obs.fortitude_aura, 'Power Word: Fortitude'),
                ('inner_fire', obs.inner_fire_aura, 'Inner Fire')):
            if not self._should_self_buff(kind, aura, now, mana):
                continue
            if now - self.self_buff_idle_attempts.get(kind, float('-inf')) < max(
                    20.0, self.cfg.self_buff_retry_s):
                continue
            result = self._act(kind, f'{label} missing; refreshing out of combat', now)
            # Don't count attempts while GCD prevents the keypress.
            if result.action == kind:
                self.self_buff_idle_attempts[kind] = now
            return result
        return None

    def _should_self_buff(self, kind: str, aura: str | None, now: float, mana: float) -> bool:
        """Refresh optional buffs during the prep window, never mid-pull.

        A readable missing aura overrides the duration estimate (e.g. Inner
        Fire charges depleted). An unreadable aura honors the last confirmed
        cast estimate to avoid spamming while the client hides combat auras.
        """
        if not getattr(self.cfg, f'use_{kind}') or mana < self.cfg.self_buff_mana_min:
            return False
        if aura in ('present', 'estimated'):
            return False
        if aura != 'absent' and now < getattr(self, f'confirmed_{kind}_until'):
            return False
        last = getattr(self, f'last_{kind}')
        interval = (self.cfg.self_buff_retry_s if aura == 'absent'
                    else getattr(self.cfg, f'{kind}_duration_s'))
        return now - last >= interval

    def _clear_current_target(self):
        self.kite_pulses = 0
        self.kite_next_at = float('-inf')
        self.committed_target_seq = None
        self._clear_los_wait()
        self.last_pain_press_at = float('-inf')
        self.pending_movement = None
        self.approach_jump_pending = False
        self.approach_jump_attempts = 0
        self.approach_jump_origin = None
        self.approach_jump_sent_at = None
        self.approach_jump_sent_tick = None
        self.approach_pulses = 0
        self.turn_pulses = 0
        self.range_guided_approach = False
        self.approach_started_at = None
        self.vision_last_turn_error = None
        self.vision_last_turn_direction = 0
        self.vision_last_turn_duration = 0.0
        self.vision_turn_response_per_s = 1.6
        self.vision_recent_crossing = False
        self.vision_crossing_count = 0
        self.vision_turn_no_progress = 0
        self.vision_missing_since = None
        self.target_sweep.reset()
        self.facing_sweep.reset()
        self.mb_opener_state = 'pending'
        self.mb_attempted_at = None
        self.mb_next_attempt_at = float('-inf')
        self.mb_attempts = 0
        self.wand_start_at = None
        self.pain_resist_retries = 0
        self.pain_retry_pending = False
        self.pain_retry_at = float('-inf')
        self.pain_retry_reason = None
        self.pain_last_failed_press_at = float('-inf')
        self.pain_suppressed_for_target = False
        self.target_since = None
        self.last_progress_at = None
        self.last_target_hp = None
        self.offensive_stall_s = 0.0
        self.stall_clock_at = None
        self.heal_pause_from = None
        self.heal_pause_until = None
        self.ambiguous_zero_since = None
        self.tap_unknown_since = None
        self.wand_active = False
        self.wand_resume_after_heal = False
        self.melee_active = False
