"""v0.31.3: continuous W with live addon range and selected nameplate supervision.

Test Windows motor release with fake pydirectinput. Tests never send real keys.
"""
from dataclasses import replace
import sys
import types

import pytest

from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.approach_monitor import stop_reason
from priestbot import input_control


def observed(*, in_range=False, x=.5, hp=1.0, target_seq=4,
             exists=True, dead=False, confidence=.99, tap=False):
    return Observation(
        hp=hp, mana=1.0, target_hp=1.0, target_exists=exists,
        target_dead=dead, target_seq=target_seq, vision_target_x=x,
        vision_target_confidence=confidence, mind_blast_range=in_range,
        tap_denied=tap)


def cfg(**overrides):
    return Config(main_damage='mind_blast_wand', use_pain=False,
                  use_shield=False, use_heal=False,
                  enable_movement=True, enable_vision_approach=True,
                  **overrides)


def test_selected_out_of_range_target_requests_continuous_w():
    e = PriestEngine(cfg())
    assert e.update(observed(), 0).action is None
    r = e.update(observed(), .4)
    assert r.action == 'move_forward'
    assert r.continuous_range_walk is True
    assert e.update(observed(in_range=True), .6).action is None
    assert e.update(observed(in_range=True), 1.8).action == 'mind_blast'


def test_continuous_w_falls_back_when_not_safe_or_disabled():
    disabled = PriestEngine(cfg(continuous_range_approach=False))
    disabled.update(observed(), 0)
    assert disabled.update(observed(), .4).continuous_range_walk is False
    unverified = PriestEngine(cfg())
    unverified.update(observed(exists=None), 0)
    action = unverified.update(observed(exists=None), .4)
    assert not action.continuous_range_walk


@pytest.mark.parametrize('change,range_flag,reason_fragment', [
    ({'hp': .1}, False, 'health'),
    ({'hp': .5}, False, 'healing'),
    ({'target_dead': True}, False, 'living'),
    ({'target_exists': False}, False, 'living'),
    ({'target_seq': 5}, False, 'changed'),
    ({'vision_target_x': None}, False, 'marker'),
    ({'vision_target_x': .74}, False, 'off-center'),
    ({'vision_target_confidence': .45}, False, 'marker'),
    ({}, None, 'unreadable'),
    ({}, True, 'in range'),
])
def test_each_sensor_stop_condition_releases_w(change,range_flag,reason_fragment):
    c = Config(
        main_damage='mind_blast_wand', use_heal=True, use_pain=False,
        enable_movement=True, enable_vision_approach=True)
    reason = stop_reason(replace(observed(), **change), c,
                         target_seq=4, spell_in_range=range_flag)
    assert reason is not None and reason_fragment in reason


def test_excluded_tap_and_casting_during_walk():
    c = cfg(skip_tapped_targets=True)
    assert 'tag' in stop_reason(observed(tap=True), c,
                                target_seq=4, spell_in_range=False)
    assert 'tag' in stop_reason(observed(tap=None), c,
                                target_seq=4, spell_in_range=False)
    o = replace(observed(), casting=True)
    assert 'cast' in stop_reason(o, c, target_seq=4, spell_in_range=False)
    assert stop_reason(observed(), c, target_seq=4, spell_in_range=False) is None


def fake_motor(monkeypatch):
    calls = []
    monkeypatch.setattr(input_control, 'game_has_focus', lambda allowed: True)
    module = types.SimpleNamespace(keyDown=lambda key: calls.append(('down',key)),
                                   keyUp=lambda key: calls.append(('up',key)))
    monkeypatch.setitem(sys.modules, 'pydirectinput', module)
    return calls


def test_live_motor_holds_one_w_press_until_range_becomes_true(monkeypatch):
    calls = fake_motor(monkeypatch)
    seen = []
    def probe():
        seen.append('sample')
        return 'opening spell in range' if len(seen) >= 3 else None
    res = input_control.dispatch_game_action(
        'move_forward', cfg(), continuous_range_walk=True,
        range_probe=probe, max_walk_seconds=.8)
    assert res == 'opening spell in range'
    assert calls == [('down','w'),('up','w')]
    assert len(seen) == 3


def test_initial_range_check_avoids_any_w_press(monkeypatch):
    calls = fake_motor(monkeypatch)
    res = input_control.dispatch_game_action(
        'move_forward', cfg(), continuous_range_walk=True,
        range_probe=lambda: 'opening spell in range', max_walk_seconds=.8)
    assert res == 'opening spell in range'
    assert calls == []


def test_motor_releases_w_on_f9(monkeypatch):
    calls = fake_motor(monkeypatch)
    flags = {'started':False}
    original_down = sys.modules['pydirectinput'].keyDown
    def down(key):
        original_down(key)
        flags['started'] = True
    sys.modules['pydirectinput'].keyDown = down
    with pytest.raises(RuntimeError, match='cancelled'):
        input_control.dispatch_game_action(
            'move_forward', cfg(), continuous_range_walk=True,
            range_probe=lambda: None, max_walk_seconds=.8,
            cancelled=lambda: flags['started'])
    assert calls == [('down','w'),('up','w')]


def test_probe_exception_releases_w(monkeypatch):
    calls = fake_motor(monkeypatch)
    samples = [0]
    def probe():
        samples[0] += 1
        if samples[0] >= 2:
            raise OSError('capture failed')
    with pytest.raises(OSError, match='capture failed'):
        input_control.dispatch_game_action(
            'move_forward', cfg(), continuous_range_walk=True,
            range_probe=probe, max_walk_seconds=.8)
    assert calls == [('down','w'),('up','w')]


def test_timeout_releases_w(monkeypatch):
    calls = fake_motor(monkeypatch)
    reason = input_control.dispatch_game_action(
        'move_forward', cfg(), continuous_range_walk=True,
        range_probe=lambda: None, max_walk_seconds=.12)
    assert 'safety limit' in reason
    assert calls == [('down','w'),('up','w')]


def test_background_cannot_hold_w_with_live_foreground_vision(monkeypatch):
    calls = fake_motor(monkeypatch)
    with pytest.raises(RuntimeError, match='foreground'):
        input_control.dispatch_game_action(
            'move_forward', cfg(), continuous_range_walk=True,
            range_probe=lambda: None, max_walk_seconds=1, background=True)
    assert calls == []


def test_continuous_walk_rechecks_without_waiting_for_nominal_step():
    e = PriestEngine(cfg())
    e.update(observed(), 0)
    a = e.update(observed(), .4)
    assert a.continuous_range_walk
    before = e.ready_at
    e.note_continuous_walk_complete(.75)
    assert e.ready_at < before
    assert e.ready_at == pytest.approx(.75 + e.cfg.movement_probe_delay_s)
    assert e.update(observed(in_range=True), 1.0).action == 'mind_blast'


def test_continuous_walk_sets_next_probe_after_late_release():
    e = PriestEngine(cfg())
    e.update(observed(), 0)
    e.update(observed(), .4)
    e.note_continuous_walk_complete(5.2)
    assert e.ready_at == pytest.approx(5.2 + e.cfg.movement_probe_delay_s)
    assert e.update(observed(in_range=True), 5.25).action is None
    assert e.update(observed(in_range=True), 5.4).action == 'mind_blast'
