"""Regression for 13:10:44 LOOT CLOSED -> repeated 'Released W: target detected'."""
from dataclasses import replace

from priestbot.engine import PriestEngine
from priestbot.patrol import live_patrol_steering
from test_v0336_farming_controller import farming_config, idle


def config(**overrides):
    return farming_config(enable_autoloot=True, use_heal=False,
                          use_shield=False, use_renew=False, use_fortitude=False,
                          use_inner_fire=False, use_pain=False, **overrides)


def corpse(**kwargs):
    defaults = dict(target_exists=True, target_dead=True, target_hp=0,
                    target_seq=3, loot_open_seq=1, loot_slot_seq=0,
                    loot_close_seq=1)
    defaults.update(kwargs)
    return idle(**defaults)


def finished_loot():
    engine = PriestEngine(config())
    engine.update(idle(), 0)
    assert engine.update(idle(target_exists=True, target_dead=False,
                              target_hp=.8, target_seq=1,
                              tap_denied=False), 1).action == 'wand'
    assert engine.update(idle(target_exists=False, target_dead=None,
                              target_hp=0, target_seq=2,
                              loot_open_seq=0, loot_slot_seq=0,
                              loot_close_seq=0), 2).action == 'last_target'
    assert engine.update(corpse(loot_open_seq=0, loot_close_seq=0), 2.2).action is None
    assert engine.update(corpse(loot_open_seq=0, loot_close_seq=0), 2.6).action == 'loot_interact'
    finished = engine.update(corpse(), 3.3)
    assert finished.action is None
    assert finished.reason.startswith('LOOT CLOSED:')
    assert engine.patrol_active
    return engine


def test_actual_loot_closed_dead_target_cleared_before_any_walking():
    engine = finished_loot()
    decision = engine.update(corpse(), 3.9)
    assert decision.action == 'clear_target' and not decision.continuous_patrol_walk
    assert 'POST-LOOT' in decision.reason
    # The next observation confirms the macro cleared the corpse. No new loot cycle.
    next_obs = replace(corpse(), target_exists=False, target_dead=None,
                       target_hp=0, target_seq=4, position_tick=4)
    following = engine.update(next_obs, 4.5)
    assert engine.loot_stage is None
    assert not engine.post_loot_clear_pending
    assert engine.patrol_active
    assert following.reason.startswith('PATROL')
    assert following.action in ('move_forward', 'turn_left', 'turn_right')


def test_still_selected_corpse_retried_twice_then_hard_stopped_not_spinning():
    engine = finished_loot()
    assert engine.update(corpse(), 3.9).action == 'clear_target'
    assert engine.update(corpse(), 4.4).action == 'clear_target'
    blocked = engine.update(corpse(), 4.9)
    assert blocked.stop and blocked.action is None
    assert 'corpse still targeted' in blocked.reason
    assert '/cleartarget macro' in blocked.reason
    assert not engine.loot_stage


def test_fresh_living_target_preempts_clear_target_macro_and_preserves_combat():
    engine = finished_loot()
    assert engine.update(corpse(), 3.9).action == 'clear_target'
    living = replace(corpse(), target_exists=True, target_dead=False,
                     target_hp=.9, target_seq=4, tap_denied=False)
    decision = engine.update(living, 4.5)
    assert decision.action != 'clear_target'
    assert not engine.post_loot_clear_pending


def test_autoloot_disabled_still_clears_stale_corpse_before_patrol():
    cfg = config()
    cfg.enable_autoloot = False
    engine = PriestEngine(cfg)
    engine.update(idle(), 0)
    result = engine.update(corpse(), 2)
    assert result.action == 'clear_target'
    assert engine.post_loot_clear_pending
    assert engine.loot_stage is None


def test_live_motor_still_refuses_any_selected_corpse_without_cleanup():
    engine = finished_loot()
    command, reason = live_patrol_steering(engine.patrol_nav, corpse(), engine.cfg, 3.9)
    assert command == 'stop' and 'target' in reason
    # This is correct for the motor: only the decision engine can clear an
    # unlooted or selected corpse. The motor must never guess it's safe.
