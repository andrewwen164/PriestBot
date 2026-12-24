"""v0.30 adaptive steering, lost-marker recovery and no-target sector survey.

The learner remains ADVISORY ONLY. Tests drive the pure decision engine rather
than sending game inputs; the motor uses Decision.duration_s verbatim.
"""
from dataclasses import replace
import pytest

from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine


def approach_config(**overrides):
    cfg = Config(main_damage='mind_blast_wand', use_shield=False,
                 use_pain=False, enable_movement=True,
                 enable_vision_approach=True, movement_probe_delay_s=.1,
                 input_mode='foreground', scan_period_s=.1)
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


def target(x=.5, **overrides):
    o = Observation(hp=1, mana=1, target_hp=1, target_exists=True,
                    target_dead=False, target_seq=1,
                    vision_target_x=x, vision_target_confidence=.99,
                    mind_blast_range=False, pain_range=False, shoot_range=False)
    return replace(o, **overrides)


def no_target(**overrides):
    o = Observation(hp=1, mana=1, target_hp=0,
                    target_exists=False, target_dead=None, target_seq=1)
    return replace(o, **overrides)


def test_adaptive_left_right_turn_duration_is_less_than_old_fixed_pulse():
    e = PriestEngine(approach_config())
    assert e.update(target(x=.41), 0).action is None
    first = e.update(target(x=.41), .2)
    assert first.action == 'turn_left'
    assert .050 <= first.duration_s < .085  # old fixed 220ms caused overshoot
    assert e.ready_at == pytest.approx(.2 + first.duration_s + .1)
    # Reproduces reported direction flip x=.41 -> .80, but reduces the
    # corrective pulse rather than using the full 220ms again.
    back = e.update(target(x=.80), .6)
    assert back.action == 'turn_right'
    assert .025 <= back.duration_s < .050
    assert 'Adaptive steering' in back.reason
    assert e.vision_recent_crossing
    # A camera correction brings it to center; only now is W allowed.
    assert e.update(target(x=.52), 1.0).action == 'move_forward'


def test_adaptive_turn_feedback_calibrates_to_observed_motion():
    e = PriestEngine(approach_config())
    e.update(target(.85), 0)
    action = e.update(target(.85), .2)
    assert action.action == 'turn_right'
    initial = e.vision_turn_response_per_s
    # Positive right turn makes the target move toward the left of the screen.
    e.update(target(.72), .6)
    assert e.vision_turn_response_per_s != initial
    assert e.vision_turn_no_progress == 0


def test_marker_lost_for_a_few_frames_is_stationary_then_reacquired():
    e = PriestEngine(approach_config(vision_marker_grace_s=3.5))
    e.update(target(.9), 0)
    first = e.update(target(.9), .2)
    assert first.action == 'turn_right'
    for stamp in (.7, 1.0, 2.0):
        result = e.update(target(None), stamp)
        assert result.action is None and not result.stop
    assert e.approach_pulses == 0
    reacquired = e.update(target(.52), 2.3)
    assert reacquired.action == 'move_forward'
    assert e.vision_missing_since is None
    assert e.vision_last_turn_error is None


def test_marker_lost_forever_stops_without_blind_movement():
    e = PriestEngine(approach_config(vision_marker_grace_s=3.5))
    e.update(target(.7), 0)
    e.update(target(None), .2)
    assert e.update(target(None), 3.0).action is None
    r = e.update(target(None), 3.8)
    assert r.stop and r.action is None
    assert e.approach_pulses == 0 and e.turn_pulses == 0


def test_in_range_recovery_does_not_wait_for_vision_marker():
    e = PriestEngine(approach_config())
    e.update(target(.65), 0)
    e.update(target(None), .2)
    # API can prove range even when a camera moved nameplate out of sight.
    r = e.update(target(None, mind_blast_range=True), .6)
    assert r.action == 'mind_blast' and not r.stop


def search_config(**overrides):
    cfg = approach_config(enable_sector_search=True,
                          search_sweep_turns=4, search_sweep_turn_s=.32,
                          action_delay_s=.1, respawn_wait_s=3,
                          max_cast_per_minute=2)
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


def test_no_target_sweep_tabs_each_sector_and_has_motor_duration():
    e = PriestEngine(search_config(camera_search_enabled=False))
    a = e.update(no_target(), 0)
    b = e.update(no_target(), .3)
    assert a.action == 'next_target' and b.action == 'next_target'
    actions = []
    for t in (.6, 1.2, 1.5, 2.1, 2.4, 3.0, 3.3, 3.9):
        actions.append(e.update(no_target(), t))
    for i in range(0, 8, 2):
        assert actions[i].action == 'turn_right'
        assert actions[i].duration_s == pytest.approx(.32)
        assert actions[i+1].action == 'next_target'
    ended = e.update(no_target(), 4.2)
    assert ended.action is None and 'scan' in ended.reason.lower()
    assert not e.search_sweep_active
    assert not e.action_times, 'Target search inputs must not exhaust the cast rate limit'


def test_sweep_aborts_immediately_when_tab_finds_live_target():
    e = PriestEngine(search_config(camera_search_enabled=False))
    e.update(no_target(), 0)
    e.update(no_target(), .3)
    e.update(no_target(), .6)
    e.update(no_target(), 1.2)
    selected = e.update(target(.5, mind_blast_range=True), 1.5)
    assert selected.action == 'mind_blast'
    assert not e.search_sweep_active
    assert not e.search_sweep_needs_tab


def test_sweep_is_opt_in_and_requires_foreground_addon():
    for settings in (
        {'enable_sector_search': False},
        {'input_mode': 'background'},
        {'telemetry_source': 'manual'},
        {'enable_stationary_tracking': True},
        {'enable_movement': False},
    ):
        e = PriestEngine(search_config(**settings))
        e.update(no_target(), 0)
        e.update(no_target(), .3)
        c = e.update(no_target(), .6)
        assert c.action != 'turn_right', settings


def test_legacy_config_upgrade_does_not_enable_sweep():
    cfg = Config.from_dict({'keys': {'shield': 'shift+e'},
                            'enable_vision_approach': True, 'turn_pulse_s': .19})
    assert cfg.enable_sector_search is False
    assert cfg.vision_marker_grace_s > 0
    assert cfg.turn_pulse_s == .19
    assert cfg.keys['shield'] == 'shift+e'


def test_existing_gcd_cast_timing_and_pain_cutoff_survive_navigation():
    cfg = search_config(main_damage='wand', use_pain=True)
    e = PriestEngine(cfg)
    assert e.update(target(.5, target_hp=.34, shoot_range=True), 0).action == 'wand'
    assert e.update(target(.5, target_hp=.34, shoot_range=True), .2).action is None
    assert e.gcd_ready_at == pytest.approx(1.5)
