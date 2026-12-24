from __future__ import annotations
from dataclasses import dataclass, asdict, field
from pathlib import Path
import json
from math import isfinite
from .loot_policy import RECOMMENDED_WHITE_DROPS

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.json"

@dataclass
class Rect:
    left: int
    top: int
    width: int
    height: int

@dataclass
class Config:
    # Foreground process, not just title: avoids sending keystrokes to Codex.
    allowed_processes: list[str] = field(default_factory=lambda: ["wow.exe", "wowclassic.exe", "wowt.exe", "wowb.exe"])
    telemetry_source: str = "addon"  # addon default; manual remains optional
    input_mode: str = "foreground"  # foreground | background; opt-in only
    discord_death_alerts: bool = False  # opt-in; confirmed player death only
    discord_webhook_url: str = ""  # local secret: never include in diagnostics/logs
    player_health: Rect | None = None
    player_mana: Rect | None = None
    target_health: Rect | None = None
    # Bind in game: 1 shield, 2 heal, 3 Pain, 4 Smite, 5 drink, 6 melee,
    # 7 wand, 8 Mind Blast, 9 Renew. The three optional buffs require verified slots.
    keys: dict[str, str] = field(default_factory=lambda: {
        "shield": "1", "heal": "2", "pain": "3", "smite": "4",
        "drink": "5", "melee": "6", "wand": "7", "mind_blast": "8", "renew": "9",
        "next_target": "tab", "clear_target": "shift+f12",
        "last_target": "-", "loot_interact": "0",
        "move_forward": "w", "turn_left": "left", "turn_right": "right",
        "fortitude": "shift+1", "inner_fire": "shift+2", "food": "shift+5",
        "stop_wand": "shift+6", "psychic_scream": "shift+8"})
    # v0.33: walked outdoor loop only. No generated/random paths.
    enable_patrol: bool = False
    patrol_radius_yards: float = 25.0
    patrol_route: dict = field(default_factory=dict)
    # v0.16: opt-in, bounded motor movement (does not know enemy bearing).
    enable_movement: bool = False
    enable_vision_approach: bool = False  # only pursue a visually verified selected nameplate
    enable_sector_search: bool = False  # opt-in: survey sectors between Tab presses
    camera_search_enabled: bool = True  # v0.31: left mouse drag rotates only the camera
    mouse_forward_after_camera_survey: bool = True  # legacy persisted field: use RMB+LMB for EVERY vision-guided approach
    camera_search_pixels: int = 150  # increased sweep angle per sector; adjust for sensitivity
    search_sweep_turns: int = 12  # 12 viewing sectors, approximate circle only
    search_sweep_turn_s: float = 0.30  # calibrate to character turn speed; 12*.30=3.6s
    camera_survey_pan_settle_s: float = 0.20  # pan -> Tab as soon as the camera settles
    camera_survey_tab_settle_s: float = 0.24  # Tab -> next pan; no spell timing changes
    aggro_search_timeout_s: float = 85.0  # allow measured full-circle recovery, then stop safely
    aggro_retry_pause_s: float = 2.0  # pause after a completed/blocked attacker survey
    patrol_full_sweep_interval_s: float = 75.0  # repeat surrounding search while patrolling
    patrol_stride_yards: float = 10.0  # measured trail travel between 360-degree mob surveys
    patrol_moving_scan_enabled: bool = True  # acquire targets with Tab while W stays held
    patrol_moving_scan_interval_s: float = 0.75  # bounded Tab cadence during verified patrol motion
    multi_mob_defense_enabled: bool = True  # earlier protection when 2+ attackers are confirmed
    multi_mob_heal_below: float = 0.55  # retired override; single Heal threshold applies to all fights
    multi_mob_shield_below: float = 0.94
    use_psychic_scream: bool = False  # explicit opt-in AFTER a verified WoW macro/key bind
    psychic_scream_hp_below: float = 0.65
    psychic_scream_mana_min: float = 0.25
    psychic_scream_cooldown_s: float = 31.5  # conservative cooldown guard incl input latency
    defensive_kiting_enabled: bool = False  # opt-in: short strafes ONLY on verified recorded trail
    vision_marker_grace_s: float = 3.5  # no movement if target temporarily invisible
    # Attended stationary farming: turn in place on confirmed fleeing-mob
    # facing errors and wait briefly on LoS. Never pursue an LoS target.
    enable_stationary_tracking: bool = False  # explicitly opt in after dry-run
    flee_target_hp_below: float = 0.40
    los_wait_s: float = 8.0
    los_retry_s: float = 2.0
    los_max_retries: int = 3
    approach_pulse_s: float = 0.45   # hold W for one short pulse
    approach_max_pulses: int = 6     # legacy fallback if spell range unreadable
    approach_timeout_s: float = 18.0  # safety budget; range determines successful stop
    turn_pulse_s: float = 0.22       # hold turn-right for one short pulse
    turn_max_pulses: int = 10        # no unlimited spinning
    movement_probe_delay_s: float = 0.15
    approach_long_step_s: float = 1.15  # duration of each W hold; recheck afterward
    continuous_range_approach: bool = True  # hold W while live addon range + nameplate vision stay valid
    range_probe_interval_s: float = 0.20  # sample addon range/vision during continuous W
    approach_stall_s: float = 1.8  # verified motionless approach -> bounded obstacle hops
    approach_jump_limit: int = 6  # never jump indefinitely into an obstacle
    skip_tapped_targets: bool = False  # user opt-in after /pb tap works
    tap_unknown_grace_s: float = 1.5  # stop safely if API absent/restricted
    # The level-5 default uses Shadow Word: Pain + Smite + Lesser Heal.
    # Change main_damage to "wand" once you obtain a wand, or "melee" for auto-attacks.
    main_damage: str = "smite"  # smite | wand | mind_blast_wand | melee
    use_shield: bool = False  # train at level 6
    use_pain: bool = True
    use_heal: bool = True
    use_renew: bool = False  # opt-in: verify self-cast action-bar key first
    use_fortitude: bool = False  # opt-in: maintain self buff between pulls only
    use_inner_fire: bool = False  # opt-in: maintain self buff between pulls only
    use_well_fed: bool = False  # opt-in: stat food on action-bar key between pulls
    food_eat_s: float = 11.0  # Classic Well Fed requires ~10 uninterrupted seconds of eating
    food_retry_s: float = 65.0  # never spam or continuously consume food on failures
    food_min_hp: float = 0.65  # only eat at reasonably safe health between fights
    melee_when_oom: bool = True
    mind_blast_mana_min: float = 0.20  # skip MB opener if mana is too low
    mind_blast_cooldown_s: float = 8.0  # adjustable for Improved Mind Blast talent
    mind_blast_cast_fallback_s: float = 2.1  # cast duration + margin when events are unavailable
    mind_blast_retry_delay_s: float = 2.0
    mind_blast_max_attempts: int = 3
    smite_mana_min: float = 0.30  # don't spam Smite with almost no mana
    smite_interval_s: float = 2.7  # fallback if no successful-cast event is available
    smite_post_success_s: float = 0.20  # small margin after confirmed cast completion
    heal_below: float = 0.55  # shared 55% Heal trigger even against multiple mobs
    heal_cast_fallback_s: float = 6.5  # allow for cast pushback if casting telemetry goes stale
    fortitude_duration_s: float = 1800.0  # 30min estimate if aura API is restricted
    inner_fire_duration_s: float = 600.0  # conservative fallback; actual buff may lose charges sooner
    self_buff_retry_s: float = 4.0  # if missing, avoid repeated presses on failures/GCD
    self_buff_mana_min: float = 0.50  # retain reserve for emergency healing
    renew_below: float = 0.80  # between pulls only; never at 90-100% HP
    renew_mana_min: float = 0.35
    renew_interval_s: float = 15.0  # conservative HoT refresh/attempt spacing
    danger_below: float = 0.18
    heal_mana_min: float = 0.16
    shield_mana_min: float = 0.25
    prepull_shield_mana_min: float = 0.50  # reserve mana for an emergency casted heal
    dot_mana_min: float = 0.34
    drink_below: float = 0.28
    resume_mana: float = 0.77
    shield_interval_s: float = 19.0
    pain_interval_s: float = 16.0
    # Aura durations are estimates ONLY when the client restricts direct reads.
    pain_duration_s: float = 18.0
    shield_duration_s: float = 30.0
    shield_lockout_s: float = 15.0  # Weakened Soul: don't repeatedly try to shield
    shield_retry_critical_hp: float = 0.30  # below this, do not risk a second unconfirmed Shield attempt
    aura_retry_s: float = 2.6
    stuck_timeout_s: float = 13.0  # offensive time without meaningful target damage; Heal time excluded
    target_timeout_s: float = 120.0  # absolute per-target emergency cap even if damage continues
    max_failed_targets: int = 12
    respawn_wait_s: float = 20.0
    max_no_target_s: float = 300.0
    max_cast_per_minute: int = 36
    action_delay_s: float = 1.7
    # Extra per-keypress reaction time in LIVE mode. The engine's monotonic
    # cooldowns are rebased to the actual dispatch time, not the scan time.
    cast_jitter_min_ms: int = 45
    cast_jitter_max_ms: int = 180
    stop_wand_before_heal: bool = False  # opt-in ONLY after binding shift+6 in WoW to /stopcasting
    wand_stop_settle_s: float = 0.25
    heal_start_grace_s: float = 1.25
    failed_heal_retry_s: float = 0.65  # short backoff on a confirmed failed keypress
    pain_min_target_hp: float = 0.35  # cast/retry Pain only at 35% target HP or higher
    # v0.13: press Shoot ONCE, after Pain's global cooldown; no blind second
    # input. Name retained so existing config.json upgrades preserve tuning.
    pain_to_wand_delay_s: float = 0.0
    # Classic Priest global cooldown. A resisted Pain can be retried as soon as
    # this expires, with no additional arbitrary action delay.
    wand_gcd_retry_s: float = 1.5
    pain_max_resist_retries: int = 2  # per target; never loop on immune mobs
    pain_resist_window_s: float = 1.25  # match a fresh miss to the cast only
    pain_failed_window_s: float = 2.25  # generic failed events may arrive later; last Pain cast only
    # Between-mob healing gets a short retry guard rather than spamming the
    # heal key every generic action interval while a cast is failing.
    between_heal_retry_s: float = 4.0
    scan_period_s: float = 0.3
    # v0.14: pause all inputs on first unreadable addon frame, then stop if
    # telemetry does not regain two consecutive clean readings within 1.5s.
    telemetry_grace_s: float = 1.5
    telemetry_recovery_frames: int = 2
    capture_monitor: int = 0  # full virtual desktop coordinates used in calibration
    enable_drink: bool = False  # off until a suitable water item is bound
    # Opt-in, in-range only. Never move blindly toward an untargeted corpse.
    enable_autoloot: bool = False
    # v0.35: OFF until the corresponding policy is installed in PriestBridge.
    # Keys are the WoW item quality IDs (poor..legendary).
    enable_loot_filter: bool = False
    loot_quality: dict[str, bool] = field(default_factory=lambda: {
        "0": False, "1": False, "2": True, "3": True, "4": True, "5": True})
    loot_take_money: bool = True
    loot_take_quest: bool = True
    # v0.36.1: first install receives curated white mob-drop exceptions. The
    # filter itself remains OFF unless the user already opted in.
    loot_whitelist: list[str] = field(default_factory=lambda: list(RECOMMENDED_WHITE_DROPS))
    loot_whitelist_preset_version: int = 1  # one-time migration, never re-add after manual clearing
    loot_timeout_s: float = 12.0
    loot_restore_timeout_s: float = 2.8
    loot_interact_timeout_s: float = 3.2
    loot_max_interactions: int = 2
    # v0.17: recording and training are opt-in by the owning user and persist.
    learning_record_gameplay: bool = True
    learning_record_corrections: bool = True
    learning_record_mouse: bool = True  # game-only LMB/RMB/middle/X/scroll
    learning_record_all_keys: bool = True  # opt-in demo, game-only; chat guard
    learning_auto_train: bool = True
    learning_demo_keys: dict[str, str] = field(default_factory=lambda: {
        "move_forward": "w", "turn_left": "left", "turn_right": "right",
        "move_backward": "s", "strafe_left": "q", "strafe_right": "e",
        "jump": "space", "auto_run": "num_lock"})
    dry_run: bool = True  # deliberately requires a manual checkbox before live keys

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        copy = dict(data)
        # v0.24.1: installed config.json preserves the old default across ZIP
        # upgrades. Migrate that default to the requested 60% while respecting
        # explicitly customized thresholds other than 45%.
        # v0.38: previous shipped defaults .45/.60 become the requested 55%.
        # Explicitly customized thresholds other than those defaults survive.
        if copy.get('heal_below') in (0.45, 0.60):
            copy['heal_below'] = 0.55
        # The multi-aggro Heal boost has been retired: preserve the legacy field
        # for config compatibility, but migrate the old .78/.86 policy value.
        if copy.get('multi_mob_heal_below') == .78:
            copy['multi_mob_heal_below'] = .55
        if copy.get('wand_gcd_retry_s') == 1.6:
            # Prior versions used an extra 0.1s cushion. Use one actual GCD.
            copy['wand_gcd_retry_s'] = 1.5
        if copy.get('heal_cast_fallback_s') == 3.2:
            # Migrate the earlier default; do not rewrite user-customized waits.
            copy['heal_cast_fallback_s'] = 6.5
        if copy.get('target_timeout_s') == 38.0:
            # v0.30.1: old hard cutoff stopped healthy combat despite fresh HP
            # damage. Only migrate the old default; preserve custom limits.
            copy['target_timeout_s'] = 120.0
        if copy.get('camera_search_pixels') == 100:
            # v0.31.8: old installed default needs the faster, broader sweep.
            # Preserve custom drag distances other than the previous default.
            copy['camera_search_pixels'] = 150
        if copy.get('pain_min_target_hp') in (0.40, 0.55):
            # v0.36.6: migrate both prior shipped defaults to 35%. Installed
            # configs serialize defaults, so changing only the dataclass would
            # leave upgraded users at 40%. Preserve other custom cutoffs.
            copy['pain_min_target_hp'] = 0.35
        if copy.get('aggro_search_timeout_s') == 35.0:
            # The 180-first widening attacker sweep needs more time than the
            # old 12-sector turns, especially with Tab checkpoint probes.
            copy['aggro_search_timeout_s'] = 85.0
        for key in ("player_health", "player_mana", "target_health"):
            if isinstance(copy.get(key), dict):
                copy[key] = Rect(**copy[key])
        if isinstance(copy.get("keys"), dict):
            original = copy["keys"]
            copy["keys"] = dict(cls().keys)
            copy["keys"].update(original)
            # v0.38: reserve an unused Psychic Scream key without touching
            # existing custom binds. Feature stays OFF until explicitly enabled.
            if 'psychic_scream' not in original:
                occupied = {str(v).strip().lower() for k,v in copy['keys'].items() if k != 'psychic_scream'}
                choices = ('shift+8','shift+9','ctrl+8','ctrl+9','ctrl+shift+8','alt+8')
                free = next((k for k in choices if k not in occupied), None)
                if free is None:
                    raise ValueError('No unused Psychic Scream binding; free a key before upgrading')
                copy['keys']['psychic_scream'] = free
            # Reserve the new loot keys only AFTER migrating older spell
            # bindings. Earlier installs expect their old free 0 key to be
            # offered to Renew/Mind Blast before optional looting exists.
            for new_action in ('last_target', 'loot_interact'):
                if new_action not in original:
                    copy['keys'].pop(new_action, None)
            # v0.10 adds Mind Blast without replacing existing custom keys.
            # Pick an unused key if the user's old layout already occupies 8.
            if "mind_blast" not in original:
                occupied = {str(v).strip().lower() for v in original.values()}
                copy["keys"]["mind_blast"] = next(
                    k for k in ("8", "9", "0", "q", "e", "r", "t", "y", "u", "b", "v", "f10", "f11", "f12")
                    if k not in occupied
                )
            # Add Renew without changing any of the user's existing bindings.
            # Keep it opt-in: an unverified action-bar slot must not be pressed.
            if "renew" not in original:
                occupied = {str(v).strip().lower() for action, v in copy["keys"].items()
                            if action != "renew"}
                choice = next((k for k in ("9", "0", "r", "t", "y", "u", "b", "v", "f10", "f11", "f12",
                                          "shift+9", "ctrl+9", "shift+r") if k not in occupied), None)
                if choice is None:
                    raise ValueError('No unused key for Renew; configure one before enabling it')
                copy["keys"]["renew"] = choice
            # Buff upkeep is off by default. Reserve non-colliding keys without
            # altering the user's current action-bar layout.
            for kind, choices in (("fortitude", ("shift+1", "shift+3", "ctrl+1", "f10", "shift+f1")),
                                  ("inner_fire", ("shift+2", "shift+4", "ctrl+2", "f11", "shift+f2")),
                                  ( "food", ("shift+5", "ctrl+5", "shift+6", "ctrl+6", "f12")),
                                  ("stop_wand", ("shift+6", "ctrl+6", "shift+7", "ctrl+7", "f12"))):
                if kind not in original:
                    occupied = {str(v).strip().lower() for action, v in copy["keys"].items()
                                if action != kind}
                    choice = next((v for v in choices if v not in occupied), None)
                    if choice is None:
                        raise ValueError(f'No unused key for {kind}; configure one before enabling it')
                    copy["keys"][kind] = choice
            # v0.34: new in-range looting binds. Never overwrite an older
            # user's action-bar key; new interactions remain opt-in.
            for kind, choices in (("last_target", ("-", "ctrl+-", "shift+-", "alt+-")),
                                  ("loot_interact", ("0", "ctrl+0", "shift+0", "alt+0"))):
                if kind not in original:
                    occupied = {str(v).strip().lower() for action, v in copy["keys"].items()
                                if action != kind}
                    choice = next((v for v in choices if v not in occupied), None)
                    if choice is None:
                        raise ValueError(f'No unused key for {kind}; configure one before enabling looting')
                    copy["keys"][kind] = choice
            # New movement keys must not silently collide with an existing
            # user's customized spell bindings. They are not used unless the
            # user explicitly opts into movement.
            occupied = {str(v).strip().lower() for k,v in copy["keys"].items()
                        if k in original or k not in ("move_forward", "turn_left", "turn_right")}
            for kind, options in (("move_forward", ("w", "up", "i", "g", "b")),
                                  ("turn_left", ("left", "a", "k", "n")),
                                  ("turn_right", ("right", "d", "l", "h", "j"))):
                if kind not in original:
                    choice = next((v for v in options if v not in occupied), None)
                    if choice is None:
                        raise ValueError(f"No unused default key for {kind}; set it manually")
                    copy["keys"][kind] = choice
                occupied.add(str(copy["keys"][kind]).lower())
            # v0.1 used key 4 for wand, but v0.2 uses key 4 for Smite.
            if "smite" not in original and original.get("wand") == "4":
                copy["keys"]["wand"] = "7"
        if isinstance(copy.get("learning_demo_keys"), dict):
            merged = dict(cls().learning_demo_keys)
            merged.update(copy["learning_demo_keys"])
            copy["learning_demo_keys"] = merged
        # Corrupt, older or incomplete policies must never silently enable
        # lower qualities. Preserve only explicit booleans for known qualities.
        defaults = cls().loot_quality
        policy = copy.get("loot_quality")
        if isinstance(policy, dict):
            copy["loot_quality"] = {
                quality: value if type(value := policy.get(quality)) is bool else default
                for quality, default in defaults.items()}
        else:
            copy["loot_quality"] = defaults
        from .loot_policy import MAX_WHITELIST_ENTRIES, normalize_whitelist
        previous = normalize_whitelist(copy.get('loot_whitelist', []))
        if 'loot_whitelist_preset_version' not in copy:
            # v0.36.0 already saved an empty/custom list. Merge the requested
            # high-value whites ONCE, preserving user additions and choices.
            # A nearly full custom list must never prevent startup.
            already = {name.lower() for name in previous}
            missing = [name for name in RECOMMENDED_WHITE_DROPS if name.lower() not in already]
            room = MAX_WHITELIST_ENTRIES - len(previous)
            previous = normalize_whitelist(previous + missing[:room])
            copy['loot_whitelist_preset_version'] = 1
        copy['loot_whitelist'] = previous
        for name in ('enable_loot_filter', 'loot_take_money', 'loot_take_quest'):
            if name in copy and type(copy[name]) is not bool:
                copy[name] = getattr(cls(), name)
        if type(copy.get('discord_death_alerts', False)) is not bool:
            copy['discord_death_alerts'] = False
        if not isinstance(copy.get('discord_webhook_url', ''), str):
            copy['discord_webhook_url'] = ''
        if 'patrol_stride_yards' in copy:
            value = copy['patrol_stride_yards']
            if (type(value) not in (int, float) or not isfinite(value)
                    or value <= 0):
                copy['patrol_stride_yards'] = 10.0
        for field in ('multi_mob_defense_enabled', 'defensive_kiting_enabled',
                      'use_psychic_scream'):
            if field in copy and type(copy[field]) is not bool:
                copy[field] = getattr(cls(), field)
        for field in ('multi_mob_heal_below', 'multi_mob_shield_below'):
            value = copy.get(field, getattr(cls(), field))
            if type(value) not in (int, float) or not isfinite(value) or not .50 <= value <= .98:
                copy[field] = getattr(cls(), field)
        for field, low, high in (('psychic_scream_hp_below', .30, .85),
                                 ('psychic_scream_mana_min', .15, .80),
                                 ('psychic_scream_cooldown_s', 30.0, 120.0)):
            value = copy.get(field, getattr(cls(), field))
            if type(value) not in (int, float) or not isfinite(value) or not low <= value <= high:
                copy[field] = getattr(cls(), field)
        if type(copy.get('patrol_moving_scan_enabled', True)) is not bool:
            copy['patrol_moving_scan_enabled'] = True
        value = copy.get('patrol_moving_scan_interval_s', 0.75)
        if (type(value) not in (int, float) or not isfinite(value)
                or not 0.5 <= value <= 5.0):
            copy['patrol_moving_scan_interval_s'] = 0.75
        # Existing installations acquire movement keys without disturbing older
        # customized spell keys. Explicit conflicts are still rejected in UI.
        if copy.get("input_mode", "foreground") not in ("foreground", "background"):
            copy["input_mode"] = "foreground"  # fail safe on unknown config
        keys = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in copy.items() if k in keys})

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "Config":
        if not path.exists():
            return cls()
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def save(self, path: Path = CONFIG_PATH) -> None:
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
