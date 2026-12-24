"""v0.31.9: every verified visual approach faces the camera; Heal outcome warnings."""
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.heal_diagnostics import HealOutcomeMonitor
from priestbot import input_control


def config(**options):
    params = dict(enable_movement=True, enable_vision_approach=True,
                  enable_sector_search=True, camera_search_enabled=True,
                  mouse_forward_after_camera_survey=True,
                  main_damage='mind_blast_wand', use_heal=False, use_shield=False,
                  use_pain=False, action_delay_s=.1)
    params.update(options)
    return Config(**params)


def mob():
    return Observation(hp=1, mana=1, target_hp=1, target_exists=True,
                       target_dead=False, target_seq=1, mind_blast_range=False,
                       vision_target_x=.50, vision_target_confidence=.99)


def test_tab_selected_before_camera_sweep_uses_two_mouse_buttons():
    e = PriestEngine(config())
    assert e.update(mob(), 0).action is None
    step = e.update(mob(), .40)
    assert step.action == 'move_forward'
    assert step.mouse_forward and step.continuous_range_walk
    assert 'camera-facing RMB+LMB' in step.reason


def test_preexisting_target_without_camera_survey_also_uses_mouse_forward():
    e = PriestEngine(config(camera_search_enabled=False, enable_sector_search=False))
    assert e.update(mob(), 0).action is None
    step = e.update(mob(), .4)
    assert step.action == 'move_forward' and step.mouse_forward


def test_opt_out_uses_w_on_any_vision_approach():
    e = PriestEngine(config(mouse_forward_after_camera_survey=False))
    assert e.update(mob(), 0).action is None
    step = e.update(mob(), .4)
    assert step.action == 'move_forward' and not step.mouse_forward


def test_background_mode_never_requests_two_button_forward():
    e = PriestEngine(config(input_mode='background'))
    # Most background modes don't enable vision approaches, but no decision
    # can request foreground-only mouse motor even with artificial vision data.
    assert e.update(mob(), 0).action is None
    move = e.update(mob(), .4)
    assert move.action == 'move_forward' and not move.mouse_forward


def test_engine_to_dispatch_uses_mouse_motor_not_w(monkeypatch):
    e = PriestEngine(config())
    e.update(mob(), 0)
    move = e.update(mob(), .4)
    sent = []
    monkeypatch.setattr(input_control, 'hold_game_mouse_forward_until',
                        lambda *args, **kwargs: sent.append('both_buttons') or 'opening spell in range')
    monkeypatch.setattr(input_control, 'hold_game_key_until',
                        lambda *args, **kwargs: sent.append('w') or 'wrong')
    result = input_control.dispatch_game_action('move_forward', config(),
        mouse_forward=move.mouse_forward, continuous_range_walk=True,
        range_probe=lambda: None, max_walk_seconds=.2)
    assert result == 'opening spell in range'
    assert sent == ['both_buttons']


def test_heal_warning_is_correlation_not_unproven_cause():
    d = HealOutcomeMonitor('2')
    d.on_sent('heal', 10)
    s = d.on_failure(10.6, 'failed', .4, .7)
    assert 'generic spell failure' in s
    assert 'does not identify which spell failed' in s
    assert 'HP 40%' in s
    d.on_sent('heal', 12)
    assert d.on_failure(12.4, 'failed', .35, .6)
    assert d.consecutive_failures == 2


def test_renew_after_heal_warns_about_keybinding_once():
    d = HealOutcomeMonitor('shift+2')
    d.on_sent('heal', 10)
    assert 'Renew succeeded' in d.on_success(11, 'renew')
    assert d.on_success(11.1, 'renew') is None
    assert d.on_success(11.2, 'heal') is None
    assert d.consecutive_failures == 0


def test_unrelated_failure_not_misattributed_to_heal():
    d = HealOutcomeMonitor('2')
    d.on_sent('shield', 10)
    assert d.on_failure(10.3, 'failed', .4, .7) is None
    d.on_sent('heal', 20)
    assert d.on_failure(25, 'failed', .3, .2) is None
    assert d.on_success(25.5, 'renew') is None
    d.on_sent('heal', 26)
    assert d.on_failure(26.1, 'range', .3, .2) is None
