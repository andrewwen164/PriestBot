"""Regression for repeating 12-sector scans while a saved A/B route is not active.

These tests distinguish a saved-but-disabled route from a failed navigator.
They do not assume that saving a route authorizes live movement.
"""
from dataclasses import replace

from priestbot.config import Config
from priestbot.engine import PriestEngine
from priestbot.patrol_status import patrol_startup_diagnostic
from test_v0332_two_point_patrol_aggro_shield import walked_route
from test_v0336_farming_controller import farming_config, idle


def cfg(**overrides):
    return farming_config(use_heal=False, use_shield=False,
                          use_renew=False, use_fortitude=False,
                          use_inner_fire=False, enable_drink=False,
                          camera_search_enabled=False, search_sweep_turns=12,
                          **overrides)


def complete_sweep(engine, obs=None):
    obs = obs or idle(position_tick=4)
    engine.search_sweep_active = True
    engine.search_sweep_turns_done = 12
    engine.search_sweep_needs_tab = False
    engine.ready_at = 0
    engine.no_target_attempts = 2
    return engine.update(obs, 100)


def test_saved_route_explicitly_disabled_does_not_claim_patrol_or_respawn_only():
    c = cfg(enable_patrol=False)
    assert 'PATROL OFF' in patrol_startup_diagnostic(c)
    assert '360' in patrol_startup_diagnostic(c)
    engine = PriestEngine(c)
    result = complete_sweep(engine)
    assert 'PATROL OFF' in result.reason
    assert engine.behavior.state == 'SEARCH'
    assert engine.patrol_active is False
    assert engine.search_sweep_active is False
    assert engine.behavior.drain_transitions()[-1].reason.startswith('PATROL OFF')


def test_enabled_saved_route_rejoins_patrol_after_12_sector_sweep():
    c = cfg()
    assert 'PATROL ON' in patrol_startup_diagnostic(c)
    engine = PriestEngine(c)
    result = complete_sweep(engine)
    assert 'starting recorded patrol' in result.reason
    assert engine.behavior.state == 'PATROL'
    assert engine.patrol_active is True
    assert not engine.search_sweep_active
    assert engine.update(idle(position_tick=5), 101).reason.startswith('PATROL')


def test_faulted_nav_stops_even_if_game_combat_status_is_unreadable():
    engine = PriestEngine(cfg())
    pos = idle(position_tick=4, player_in_combat=None)
    engine._remember_patrol_origin(pos)
    assert engine.patrol_nav is not None
    engine.patrol_nav.paused_reason = 'telemetry mismatch: route position did not advance'
    result = complete_sweep(engine, pos)
    assert result.stop
    assert 'telemetry mismatch' in result.reason
    assert engine.behavior.state == 'PAUSED'
    assert engine.patrol_active is False
    assert engine.search_sweep_active is False


def test_startup_diagnostics_validate_prereqs_without_opt_in():
    disabled = Config(patrol_route=walked_route(), enable_patrol=False)
    assert 'PATROL OFF' in patrol_startup_diagnostic(disabled)
    disabled.enable_patrol = True
    assert 'movement is disabled' in patrol_startup_diagnostic(disabled)
    disabled.enable_movement = True
    assert 'selected-target vision is disabled' in patrol_startup_diagnostic(disabled)
    disabled.enable_vision_approach = True
    assert 'PATROL ON' in patrol_startup_diagnostic(disabled)
    disabled.input_mode = 'background'
    assert 'foreground' in patrol_startup_diagnostic(disabled)
    disabled.input_mode = 'foreground'
    disabled.patrol_route = {}
    assert 'no saved' in patrol_startup_diagnostic(disabled)
