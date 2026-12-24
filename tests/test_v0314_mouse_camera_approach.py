"""v0.31.4: camera survey should not move forward facing old heading.

End-to-end engine -> dispatcher tests use mocked Windows input only.
"""
import sys
import types

import pytest

from priestbot import input_control
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine


def cfg(**kwargs):
    base = dict(enable_movement=True, enable_vision_approach=True,
                enable_sector_search=True, camera_search_enabled=True,
                main_damage='mind_blast_wand', use_pain=False,
                use_shield=False, use_heal=False, action_delay_s=.1,
                search_sweep_turns=3)
    base.update(kwargs)
    return Config(**base)


def empty():
    return Observation(hp=1, mana=1, target_hp=0,
                       target_exists=False, target_seq=0)


def target(in_range=False):
    return Observation(hp=1, mana=1, target_hp=1,
                       target_exists=True, target_dead=False, target_seq=1,
                       mind_blast_range=in_range, vision_target_x=.5,
                       vision_target_confidence=.99)


def after_survey(engine):
    assert engine.update(empty(), 0).action == 'next_target'
    assert engine.update(empty(), .3).action == 'next_target'
    assert engine.update(empty(), .6).action == 'camera_pan_right'
    assert engine.update(empty(), 1.0).action == 'next_target'


def test_camera_scan_target_alignment_precedes_approach_and_avoids_w():
    e = PriestEngine(cfg())
    after_survey(e)
    a = e.update(target(), 1.5)
    assert a.action == 'align_body_to_camera'
    assert e.update(target(), 1.7).action is None
    move = e.update(target(), 1.95)
    assert move.action == 'move_forward'
    assert move.continuous_range_walk
    assert move.mouse_forward, 'post-camera approach must use RMB+LMB'
    assert 'Continuous' in move.reason


def test_pending_range_error_does_not_bypass_camera_alignment():
    e = PriestEngine(cfg())
    after_survey(e)
    e.pending_movement = 'vision_approach'
    e.range_guided_approach = True
    e.approach_started_at = 1.0
    assert e.update(target(), 1.5).action == 'align_body_to_camera'
    # Next scan, the same pending movement can issue the safe mouse motor.
    assert e.update(target(), 1.8).action is None  # schedules range approach
    step = e.update(target(), 2.1)
    assert step.action == 'move_forward' and step.mouse_forward


def test_all_vision_guided_approaches_use_mouse_unless_opted_out():
    normal = PriestEngine(cfg())
    normal.update(target(), 0)
    assert normal.update(target(), .4).mouse_forward
    opted_out = PriestEngine(cfg(mouse_forward_after_camera_survey=False))
    after_survey(opted_out)
    opted_out.update(target(), 1.5)
    opted_out.update(target(), 1.7)
    assert not opted_out.update(target(), 1.95).mouse_forward


def test_config_default_and_persistent_opt_out():
    assert cfg().mouse_forward_after_camera_survey is True
    c = Config.from_dict({'mouse_forward_after_camera_survey': False})
    assert c.mouse_forward_after_camera_survey is False


def fake_mouse(monkeypatch, *, on_left=None):
    events = []
    focus = {'on': True}
    monkeypatch.setattr(input_control, 'game_has_focus',
                        lambda allowed: focus['on'])
    def down(*, button):
        events.append(('down', button))
        if button == 'left' and on_left:
            on_left()
    def up(*, button):
        events.append(('up', button))
    driver = types.SimpleNamespace(mouseDown=down, mouseUp=up,
                                   moveRel=lambda *a, **k: events.append(('nudge', 1)),
                                   keyDown=lambda key: events.append(('wrong-key-down', key)),
                                   keyUp=lambda key: events.append(('wrong-key-up', key)))
    monkeypatch.setitem(sys.modules, 'pydirectinput', driver)
    return events, focus


def mouse_action(events):
    assert not any(x[0].startswith('wrong-key') for x in events)
    assert events[:3] == [('down','right'), ('nudge',1), ('down','left')]
    assert events[-2:] == [('up','left'), ('up','right')]


def test_continuous_mouse_approach_releases_both_when_spell_in_range(monkeypatch):
    events, _ = fake_mouse(monkeypatch)
    samples = [0]
    def probe():
        samples[0] += 1
        return 'opening spell in range' if samples[0] == 3 else None
    result = input_control.dispatch_game_action(
        'move_forward', cfg(), mouse_forward=True, continuous_range_walk=True,
        range_probe=probe, max_walk_seconds=.8)
    assert result == 'opening spell in range'
    assert samples[0] == 3
    mouse_action(events)


def test_initial_probe_prevents_mouse_input(monkeypatch):
    events, _ = fake_mouse(monkeypatch)
    result = input_control.dispatch_game_action(
        'move_forward', cfg(), mouse_forward=True, continuous_range_walk=True,
        range_probe=lambda: 'opening spell in range', max_walk_seconds=.8)
    assert result == 'opening spell in range' and events == []


def test_post_alignment_probe_prevents_forward_motion(monkeypatch):
    events, _ = fake_mouse(monkeypatch)
    calls = [0]
    def probe():
        calls[0] += 1
        return 'target lost' if calls[0] == 2 else None
    result = input_control.dispatch_game_action(
        'move_forward', cfg(), mouse_forward=True, continuous_range_walk=True,
        range_probe=probe, max_walk_seconds=.8)
    assert result == 'target lost'
    assert events == [('down','right'), ('nudge',1), ('up','right')]


def test_f9_releases_both_mouse_buttons(monkeypatch):
    stopped = {'value': False}
    events, _ = fake_mouse(monkeypatch, on_left=lambda: stopped.update(value=True))
    with pytest.raises(RuntimeError, match='cancelled'):
        input_control.dispatch_game_action(
            'move_forward', cfg(), mouse_forward=True, continuous_range_walk=True,
            range_probe=lambda: None, max_walk_seconds=.8,
            cancelled=lambda: stopped['value'])
    mouse_action(events)


def test_focus_loss_releases_both_mouse_buttons(monkeypatch):
    events, focus = fake_mouse(monkeypatch, on_left=lambda: focus.update(on=False))
    with pytest.raises(RuntimeError, match='lost focus'):
        input_control.dispatch_game_action(
            'move_forward', cfg(), mouse_forward=True, continuous_range_walk=True,
            range_probe=lambda: None, max_walk_seconds=.8)
    mouse_action(events)


def test_probe_error_releases_both_mouse_buttons(monkeypatch):
    events, _ = fake_mouse(monkeypatch)
    samples = [0]
    def probe():
        samples[0] += 1
        if samples[0] == 3:
            raise OSError('camera capture failed')
    with pytest.raises(OSError, match='camera capture failed'):
        input_control.dispatch_game_action(
            'move_forward', cfg(), mouse_forward=True, continuous_range_walk=True,
            range_probe=probe, max_walk_seconds=.8)
    mouse_action(events)


def test_input_exception_on_left_button_still_releases_both(monkeypatch):
    def fail():
        raise RuntimeError('driver error')
    events, _ = fake_mouse(monkeypatch, on_left=fail)
    with pytest.raises(RuntimeError, match='driver error'):
        input_control.dispatch_game_action(
            'move_forward', cfg(), mouse_forward=True, duration_s=.2)
    mouse_action(events)


def test_short_mouse_approach_and_timeout_release_buttons(monkeypatch):
    events, _ = fake_mouse(monkeypatch)
    input_control.dispatch_game_action('move_forward', cfg(),
                                       mouse_forward=True, duration_s=.06)
    mouse_action(events)
    events.clear()
    reason = input_control.dispatch_game_action(
        'move_forward', cfg(), mouse_forward=True, continuous_range_walk=True,
        range_probe=lambda: None, max_walk_seconds=.12)
    assert 'safety limit' in reason
    mouse_action(events)


def test_mouse_motor_cannot_run_in_background_or_for_other_actions(monkeypatch):
    events, _ = fake_mouse(monkeypatch)
    with pytest.raises(RuntimeError, match='foreground'):
        input_control.dispatch_game_action('move_forward', cfg(), mouse_forward=True,
                                           background=True)
    with pytest.raises(ValueError, match='only supports move_forward'):
        input_control.dispatch_game_action('heal', cfg(), mouse_forward=True)
    assert events == []
