"""v0.37.4: active target acquisition during safe continuous patrol."""
from dataclasses import replace
import sys
from types import SimpleNamespace

import pytest

from priestbot import input_control
from priestbot.config import Config
from priestbot.input_control import hold_game_patrol_forward_until
from priestbot.patrol import MovingPatrolScanner, live_patrol_steering, PatrolNavigator
from test_v0336_farming_controller import farming_config, idle


def safe_config(**overrides):
    cfg = farming_config(patrol_moving_scan_enabled=True,
                         patrol_moving_scan_interval_s=.75,
                         use_shield=False, use_renew=False,
                         use_fortitude=False, use_inner_fire=False)
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


def test_scan_cadence_requires_no_selected_target_and_safe_native_reading():
    cfg = safe_config()
    scanner = MovingPatrolScanner()
    sample = idle(target_exists=False, target_dead=False,
                  player_in_combat=False, mobs_attacking=0)
    assert not scanner.due(sample, 10., cfg)  # startup delay
    assert not scanner.due(sample, 10.74, cfg)
    assert scanner.due(sample, 10.75, cfg)
    scanner.note_sent(10.75)
    assert scanner.scan_attempts == 1
    assert not scanner.due(sample, 11.49, cfg)
    assert scanner.due(sample, 11.5, cfg)
    # Valid selected targets must never be Tab-cycled away.
    for target_sample in (
        replace(sample, target_exists=True, target_dead=False),
        replace(sample, target_exists=True, target_dead=True),
        replace(sample, target_exists=None),
        replace(sample, player_in_combat=True),
        replace(sample, mobs_attacking=1),
        replace(sample, player_dead=True),
        replace(sample, hp=.3),
        replace(sample, mana=0),
        replace(sample, casting=True),
    ):
        assert not scanner.due(target_sample, 100., cfg)
    assert scanner.due(sample, 100.1, cfg)  # suppressed probes did not consume cooldown
    cfg.patrol_moving_scan_enabled = False
    assert not scanner.due(sample, 101., cfg)


def test_scanner_never_claims_success_before_the_motor_sends_tab():
    scanner = MovingPatrolScanner()
    cfg = safe_config()
    obs = idle(target_exists=False)
    scanner.due(obs, 1., cfg)
    assert scanner.due(obs, 1.8, cfg)
    # A failed dispatch must not advance the cooldown.
    assert scanner.due(obs, 1.81, cfg)
    scanner.note_sent(1.82)
    assert not scanner.due(obs, 1.83, cfg)


def _fake_motor(monkeypatch):
    calls = []
    fake = SimpleNamespace(keyDown=lambda key, **opts: calls.append(('down',key)),
                           keyUp=lambda key, **opts: calls.append(('up',key)))
    monkeypatch.setitem(sys.modules, 'pydirectinput', fake)
    monkeypatch.setattr(input_control, 'game_has_focus', lambda _: True)
    monkeypatch.setattr(input_control, 'press_game_key',
                        lambda key, allowed: calls.append(('press',key)))
    return calls


def test_moving_tab_fires_without_w_release_and_stops_on_acquired_target(monkeypatch):
    calls = _fake_motor(monkeypatch)
    sent = []
    readings = iter([
        ('forward','', False),       # first read (before any input)
        ('forward','', True),        # Tab, while W is held
        ('forward','', False),       # target recognition settling
        ('stop','target acquired', False),
    ])
    reason = hold_game_patrol_forward_until(
        'w','left','right',['wow.exe'],max_seconds=3.0,
        probe=lambda: next(readings),scan_key='tab',scan_sent=sent.append,
        probe_interval_s=.10)
    assert reason == 'target acquired'
    assert calls == [('down','w'), ('press','tab'), ('up','w')]
    assert len(sent) == 1


def test_motor_does_not_tab_on_stop_and_releases_keys(monkeypatch):
    calls = _fake_motor(monkeypatch)
    readings = iter([('turn_left','',False),
                     ('stop','enemy appeared',False)])
    reason = hold_game_patrol_forward_until(
        'w','left','right',['wow.exe'],max_seconds=3.0,
        probe=lambda: next(readings), scan_key='tab',probe_interval_s=.10)
    assert reason == 'enemy appeared'
    assert calls == [('down','w'),('down','left'),('up','left'),('up','w')]


def test_sensor_fault_during_tab_releases_w(monkeypatch):
    calls = _fake_motor(monkeypatch)
    def fail_scan(_key, _allowed):
        calls.append(('failed_press','tab'))
        raise RuntimeError('Tab dispatch failed')
    monkeypatch.setattr(input_control, 'press_game_key', fail_scan)
    readings = iter([('forward','',False), ('forward','',True)])
    with pytest.raises(RuntimeError, match='Tab dispatch failed'):
        hold_game_patrol_forward_until(
            'w','left','right',['wow.exe'],max_seconds=3.0,
            probe=lambda: next(readings),scan_key='tab',probe_interval_s=.10)
    assert calls == [('down','w'),('failed_press','tab'),('up','w')]


def test_corpse_and_legacy_selected_target_release_w_to_loot_or_combat():
    cfg = safe_config()
    nav = PatrolNavigator(cfg.patrol_route)
    assert live_patrol_steering(nav, idle(target_exists=True, target_dead=True), cfg, 1.)[0] == 'stop'
    assert live_patrol_steering(nav, idle(target_exists=None, target_hp=.7), cfg, 1.)[0] == 'stop'


def test_moving_scan_config_upgrades_and_clamps_invalid_values():
    assert Config.from_dict({}).patrol_moving_scan_enabled is True
    for bad in ('0.8', .1, -1, 999, float('inf'), None, True):
        assert Config.from_dict({'patrol_moving_scan_interval_s':bad}).patrol_moving_scan_interval_s == .75
    assert Config.from_dict({'patrol_moving_scan_interval_s':2.5}).patrol_moving_scan_interval_s == 2.5
    assert Config.from_dict({'patrol_moving_scan_enabled':'false'}).patrol_moving_scan_enabled is True
    cfg = Config.from_dict({'patrol_moving_scan_enabled':False})
    assert cfg.patrol_moving_scan_enabled is False


def test_moving_scan_avoids_second_tab_after_confirmed_target_in_live_probe():
    cfg = safe_config()
    scanner = MovingPatrolScanner()
    nav = PatrolNavigator(cfg.patrol_route)
    blank = idle(target_exists=False, target_dead=False)
    assert live_patrol_steering(nav, blank, cfg, 1.)[0] == 'forward'
    assert not scanner.due(blank,1.,cfg)
    assert scanner.due(blank,1.8,cfg)
    scanner.note_sent(1.8)
    selected = replace(blank, target_exists=True, target_dead=False)
    assert live_patrol_steering(nav, selected, cfg, 1.94)[0] == 'stop'
    assert not scanner.due(selected, 1.94, cfg)
