"""Regression for v0.31.1 camera search -> selected target worker crash.

Simulates the engine's real camera search/target handoff through the same
input dispatcher that the worker uses, without sending Windows input.
"""
from dataclasses import replace

import pytest

from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot import input_control


def make_config():
    return Config(
        enable_movement=True, enable_vision_approach=True,
        enable_sector_search=True, camera_search_enabled=True,
        main_damage='mind_blast_wand', use_pain=False, use_shield=False,
        use_heal=False, action_delay_s=.1, search_sweep_turns=3,
    )


def no_target():
    return Observation(hp=1, mana=1, target_hp=0,
                       target_exists=False, target_dead=None, target_seq=0)


def selected():
    return Observation(hp=1, mana=1, target_hp=1,
                       target_exists=True, target_dead=False,
                       target_seq=1, mind_blast_range=True,
                       vision_target_x=.50, vision_target_confidence=.99)


def fake_dispatch(monkeypatch):
    calls = []
    monkeypatch.setattr(input_control, 'drag_game_camera',
                        lambda allowed, *, pixels, cancelled: calls.append(('camera', pixels)))
    monkeypatch.setattr(input_control, 'align_game_character_to_camera',
                        lambda allowed, *, cancelled: calls.append(('align', allowed)))
    monkeypatch.setattr(input_control, 'press_game_key',
                        lambda key, allowed: calls.append(('key', key)))
    monkeypatch.setattr(input_control, 'hold_game_key',
                        lambda key, allowed, *, seconds, cancelled: calls.append(('hold', key, seconds)))
    return calls


def test_camera_search_target_handoff_dispatches_exactly_once(monkeypatch):
    cfg = make_config()
    e = PriestEngine(cfg)
    calls = fake_dispatch(monkeypatch)
    def drive(obs, now):
        decision = e.update(obs, now)
        if decision.action:
            input_control.dispatch_game_action(decision.action, cfg,
                                               duration_s=decision.duration_s,
                                               cancelled=lambda: False)
        return decision

    assert drive(no_target(), 0).action == 'next_target'
    assert drive(no_target(), .3).action == 'next_target'
    assert drive(no_target(), .6).action == 'camera_pan_right'
    assert drive(no_target(), 1.0).action == 'next_target'
    assert drive(selected(), 1.5).action == 'align_body_to_camera'
    assert drive(selected(), 1.7).action == 'mind_blast'
    assert calls == [
        ('key', 'tab'), ('key', 'tab'), ('camera', cfg.camera_search_pixels),
        ('key', 'tab'), ('align', cfg.allowed_processes), ('key', '8'),
    ]


def test_alignment_never_looks_up_a_keyboard_binding(monkeypatch):
    cfg = make_config()
    calls = fake_dispatch(monkeypatch)
    assert 'align_body_to_camera' not in cfg.keys
    assert input_control.dispatch_game_action('align_body_to_camera', cfg,
            cancelled=lambda: False) is None
    assert calls == [('align', cfg.allowed_processes)]


def test_camera_pan_never_looks_up_a_keyboard_binding(monkeypatch):
    cfg = make_config()
    calls = fake_dispatch(monkeypatch)
    assert 'camera_pan_right' not in cfg.keys
    input_control.dispatch_game_action('camera_pan_right', cfg)
    assert calls == [('camera', cfg.camera_search_pixels)]


def test_navigation_and_spells_route_separately(monkeypatch):
    cfg = make_config()
    calls = fake_dispatch(monkeypatch)
    input_control.dispatch_game_action('move_forward', cfg, duration_s=1.15)
    input_control.dispatch_game_action('turn_right', cfg, duration_s=.1)
    input_control.dispatch_game_action('heal', cfg)
    assert calls == [('hold', 'w', 1.15), ('hold', 'right', .1), ('key', '2')]


def test_unknown_action_produces_actionable_error(monkeypatch):
    cfg = make_config()
    calls = fake_dispatch(monkeypatch)
    with pytest.raises(ValueError, match='Unrecognized game action'):
        input_control.dispatch_game_action('missing-binding', cfg)
    assert calls == []


def test_camera_controls_are_foreground_only(monkeypatch):
    cfg = make_config()
    calls = fake_dispatch(monkeypatch)
    with pytest.raises(RuntimeError, match='foreground'):
        input_control.dispatch_game_action('align_body_to_camera', cfg, background=True)
    with pytest.raises(RuntimeError, match='foreground'):
        input_control.dispatch_game_action('camera_pan_right', cfg, background=True)
    assert calls == []


def test_other_action_dispatch_not_repeated_after_camera_alignment(monkeypatch):
    cfg = make_config()
    calls = fake_dispatch(monkeypatch)
    input_control.dispatch_game_action('align_body_to_camera', cfg)
    assert len(calls) == 1
    input_control.dispatch_game_action('next_target', cfg)
    assert calls == [('align', cfg.allowed_processes), ('key', 'tab')]
