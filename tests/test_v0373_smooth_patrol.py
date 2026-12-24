"""v0.37.3: continuous W + adaptive pursuit, interruptible steering motor."""

import math
import sys
from types import SimpleNamespace

import pytest

from priestbot.config import Config
from priestbot.engine import PriestEngine
from priestbot.input_control import hold_game_patrol_forward_until
from priestbot import input_control
from priestbot.patrol import Pose, PatrolNavigator, PATROL_LOOKAHEAD_YARDS
from test_v0332_two_point_patrol_aggro_shield import walked_route
from test_v0336_farming_controller import farming_config, idle


def test_steering_goal_follows_recorded_polyline_not_each_breadcrumb():
    nav = PatrolNavigator(walked_route(150))
    assert nav.anchor_from_pose(Pose(0, 0, 1, 0, 1))
    # A straight span of the stored path ends at (6,0) before a 45° bend.
    goal, i = nav._steering_goal(Pose(0, 0, 1, 0, 1))
    assert (goal['x'], goal['y']) == (6, 0)
    assert i == 2
    # Well past the bend, the steering goal is a continuous interpolated
    # position, not necessarily one of the discrete 3-yard trail samples.
    nav.index = 5
    goal, i = nav._steering_goal(Pose(9, 9, 1, math.pi/2, 2))
    assert goal['y'] > 9
    assert i >= 6
    assert goal not in nav.route['points']


def test_continuous_nav_does_not_pause_at_breadcrumb_but_stops_at_endpoint():
    route = walked_route(30)
    nav = PatrolNavigator(route)
    positions = [Pose(0, 0, 1, 0, 1), Pose(2.8, 0, 1, 0, 2),
                 Pose(5.9, 0, 1, 0, 3)]
    steps = [nav.decide(p, float(i), continuous=True) for i, p in enumerate(positions)]
    assert all(s.action in ('move_forward', 'turn_left', 'turn_right') for s in steps)
    assert nav.index >= 3
    # Reaching either physical endpoint reverses in place instead of
    # marching past it while trying to turn around.
    nav.index = len(route['points'])-1
    nav.direction = 1
    end = route['points'][-1]
    reached = nav.decide(Pose(end['x'], end['y'], 1, end['facing'], 4), 4.,
                         continuous=True)
    assert reached.action is None
    assert nav.direction == -1
    assert nav.index == len(route['points']) - 2


def test_engine_dispatch_marks_normal_patrol_for_continuous_motor():
    cfg = farming_config(use_shield=False, use_renew=False,
                         use_fortitude=False, use_inner_fire=False)
    e = PriestEngine(cfg)
    start = cfg.patrol_route['points'][0]
    obs = idle(player_world_x=start['x'], player_world_y=start['y'],
               player_world_facing=start['facing'])
    answer = e._patrol_step(obs, 0)
    assert answer.action == 'move_forward'
    assert answer.continuous_patrol_walk is True
    assert answer.continuous_range_walk is False


def _fake_driver(monkeypatch):
    actions = []
    fake = SimpleNamespace(keyDown=lambda key, **opts: actions.append(('down', key)),
                           keyUp=lambda key, **opts: actions.append(('up', key)))
    monkeypatch.setitem(sys.modules, 'pydirectinput', fake)
    monkeypatch.setattr(input_control, 'game_has_focus', lambda _: True)
    return actions


def test_input_motor_keeps_w_down_through_small_turns(monkeypatch):
    calls = _fake_driver(monkeypatch)
    commands = iter([('forward',''), ('turn_left',''),
                     ('turn_left',''), ('forward',''),
                     ('stop','enemy appeared')])
    result = hold_game_patrol_forward_until('w', 'left', 'right', ['wow.exe'],
                                            max_seconds=3.0,
                                            probe=lambda: next(commands),
                                            probe_interval_s=.1)
    assert result == 'enemy appeared'
    assert calls == [('down','w'), ('down','left'), ('up','left'), ('up','w')]


def test_input_motor_releases_w_and_turn_key_on_sensor_error(monkeypatch):
    calls = _fake_driver(monkeypatch)
    commands = iter([('turn_left',''), RuntimeError('sensor unavailable')])
    def probe():
        next_value = next(commands)
        if isinstance(next_value, Exception):
            raise next_value
        return next_value
    with pytest.raises(RuntimeError, match='sensor unavailable'):
        hold_game_patrol_forward_until('w', 'left', 'right', ['wow.exe'],
                                      max_seconds=3.0, probe=probe, probe_interval_s=.1)
    assert calls == [('down','w'), ('down','left'), ('up','left'), ('up','w')]


def test_input_motor_releases_w_when_game_loses_focus(monkeypatch):
    calls = _fake_driver(monkeypatch)
    checks = [0]
    def focused(_):
        checks[0] += 1
        return checks[0] <= 5
    monkeypatch.setattr(input_control, 'game_has_focus', focused)
    with pytest.raises(RuntimeError, match='Game lost focus'):
        hold_game_patrol_forward_until('w', 'left', 'right', ['wow.exe'],
                                      max_seconds=3.0,
                                      probe=lambda: ('turn_right',''),
                                      probe_interval_s=.1)
    assert calls[0] == ('down','w')
    assert calls[-1] == ('up','w')
    assert ('down','right') in calls and ('up','right') in calls


def test_motor_validates_foreground_and_all_three_bindings(monkeypatch):
    calls = _fake_driver(monkeypatch)
    with pytest.raises(ValueError, match='distinct'):
        hold_game_patrol_forward_until('w','w','right',['wow.exe'],
                                      max_seconds=3.,probe=lambda: ('forward',''))
    assert not calls
    cfg=Config()
    with pytest.raises(RuntimeError, match='foreground'):
        input_control.dispatch_game_action('move_forward', cfg,
                    continuous_patrol_walk=True, background=True,
                    patrol_probe=lambda: ('forward',''))


def test_lua_is_byte_identical_to_previous_release():
    # Protect the two exact Lua parser errors that happened in 0.37.1/.2:
    # new navigation changes require no addon Lua edits whatsoever.
    import hashlib
    from pathlib import Path
    from zipfile import ZipFile
    base = Path('/mnt/data/PriestBot-v0.37.2-Lua51-syntax-hotfix.zip')
    if not base.is_file():
        pytest.skip('Original v0.37.2 ZIP not mounted in this test environment')
    with ZipFile(base) as z:
        before = z.read('addons/PriestBridge/PriestBridge.lua')
    after = (Path(__file__).resolve().parents[1] /
             'addons/PriestBridge/PriestBridge.lua').read_bytes()
    assert hashlib.sha256(before).digest() == hashlib.sha256(after).digest()


def test_live_patrol_stops_immediately_for_target_death_health_and_scan():
    from priestbot.patrol import live_patrol_steering
    cfg = farming_config(use_shield=False, use_renew=False,
                         use_fortitude=False, use_inner_fire=False,
                         patrol_stride_yards=12.5)
    nav = PatrolNavigator(cfg.patrol_route)
    start = cfg.patrol_route['points'][0]
    obs = idle(player_world_x=start['x'], player_world_y=start['y'],
               player_world_facing=start['facing'])
    assert live_patrol_steering(nav, obs, cfg, 1)[0] == 'forward'
    assert live_patrol_steering(nav, idle(player_dead=True, player_in_combat=False), cfg, 1.1)[0] == 'stop'
    assert live_patrol_steering(nav, idle(target_exists=True, target_dead=False, player_in_combat=False), cfg, 1.2)[0] == 'stop'
    assert live_patrol_steering(nav, idle(player_in_combat=True), cfg, 1.3)[0] == 'stop'
    assert live_patrol_steering(nav, idle(hp=.1), cfg, 1.4)[0] == 'stop'
    nav.stride_yards = 12.6
    assert 'scan due' in live_patrol_steering(nav, obs, cfg, 1.5)[1]


def test_live_patrol_releases_forward_on_stale_or_missing_position():
    from priestbot.patrol import live_patrol_steering
    cfg = farming_config(use_shield=False, use_renew=False,
                         use_fortitude=False, use_inner_fire=False)
    nav = PatrolNavigator(cfg.patrol_route)
    start = cfg.patrol_route['points'][0]
    obs = idle(player_world_x=start['x'], player_world_y=start['y'],
               player_world_facing=start['facing'])
    assert live_patrol_steering(nav, obs, cfg, 1)[0] == 'forward'
    assert live_patrol_steering(nav, obs, cfg, 1.66) == ('stop', 'patrol pose stale; releasing W')
    missing = idle(player_world_x=None, player_world_y=None)
    assert live_patrol_steering(nav, missing, cfg, 1.7)[0] == 'stop'
