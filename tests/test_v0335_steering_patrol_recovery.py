"""v0.33.5: progressively damp overshooting turns and return to last trail point."""

import math
import sys
from types import SimpleNamespace

import pytest

from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot import input_control
from priestbot.patrol import Pose, PatrolNavigator
from test_v0332_two_point_patrol_aggro_shield import walked_route
from test_v030_hybrid_navigation import approach_config, target


def test_right_left_right_corrections_shrink_until_centered():
    bot = PriestEngine(approach_config())
    assert bot.update(target(x=.41), 0).action is None
    left = bot.update(target(x=.41), .2)
    right = bot.update(target(x=.80), .6)
    left_again = bot.update(target(x=.40), 1.0)
    assert [left.action, right.action, left_again.action] == [
        'turn_left', 'turn_right', 'turn_left']
    assert left.duration_s >= .05
    assert .025 <= left_again.duration_s <= right.duration_s < left.duration_s
    assert bot.vision_crossing_count == 2
    assert bot.vision_turn_response_per_s > 1.6  # rapid overshoot is calibrated, not ignored
    centered = bot.update(target(x=.52), 1.4)
    assert centered.action == 'move_forward'
    assert bot.vision_crossing_count == 0


def test_new_target_resets_old_crossing_damping():
    bot = PriestEngine(approach_config())
    bot.update(target(x=.41), 0)
    bot.update(target(x=.41), .2)
    bot.update(target(x=.80), .6)
    assert bot.vision_crossing_count == 1
    bot.update(target(x=.80, target_seq=2), 1.0)
    assert bot.vision_crossing_count == 0


def test_nonvision_turn_and_w_still_enforce_50ms_minimum():
    bot = PriestEngine(approach_config())
    right = bot._act('turn_right', 'patrol heading', 0, duration_s=.025)
    forward = bot._act('move_forward', 'patrol walking', 2, duration_s=.025)
    assert right.duration_s == .05
    assert forward.duration_s == .05


def test_off_path_rejoins_nearest_recorded_point_even_when_far_away():
    nav = PatrolNavigator(walked_route(150))
    assert nav.decide(Pose(0, 0, 1, 0, 1), 1).action == 'move_forward'
    # v0.37.0 can immediately continue toward a farther lookahead waypoint
    # instead of pausing at each short breadcrumb.
    assert nav.decide(Pose(3, 0, 1, 0, 2), 2).action == 'move_forward'
    assert nav.index == 2 and nav.direction == 1
    far = nav.decide(Pose(55, 25, 1, 0, 3), 3)
    rejoin = min(range(len(nav.route['points'])),
                 key=lambda i: math.hypot(nav.route['points'][i]['x'] - 55,
                                          nav.route['points'][i]['y'] - 25))
    assert nav.recovery_index == rejoin
    assert nav.index == rejoin + 1 and nav.direction == 1
    assert far.action in ('turn_left', 'turn_right')
    assert 'RECOVERY' in far.reason and nav.paused_reason is None

    # Face the nearest recorded route point. Existing continuous position
    # checks still bound every W pulse to at most 330ms.
    prev = nav.route['points'][rejoin]
    bearing = math.atan2(prev['y'] - 25, prev['x'] - 55)
    facing = ((bearing - nav.route['heading_offset']) /
              nav.route['heading_sign']) % (2 * math.pi)
    toward = nav.decide(Pose(55, 25, 1, facing, 4), 4)
    assert toward.action == 'move_forward'
    assert .05 <= toward.duration_s <= .33
    assert 'RECOVERY' in toward.reason

    recovered = nav.decide(Pose(prev['x'], prev['y'], 1, facing, 5), 5)
    assert 'PATROL RECOVERED' in recovered.reason
    assert nav.recovery_index is None
    assert nav.index == rejoin + 1 and nav.direction == 1
    again = nav.decide(Pose(prev['x'], prev['y'], 1, 0, 6), 6)
    assert again.action in ('turn_left', 'turn_right', 'move_forward')
    assert 'RECOVERY' not in again.reason


def test_pingpong_stationary_planner_does_not_infer_obstacle_before_w_dispatch():
    """Old 360ms command-timestamp threshold caused false six-jump stalls."""
    nav = PatrolNavigator(walked_route())
    for tick in range(30):
        result = nav.decide(Pose(0, 0, 1, 0, tick), tick)
        assert result.action in ('move_forward', 'turn_left', 'turn_right')
        assert nav.paused_reason is None
        assert nav.jump_attempts == 0
    # The actual W hold is checked in PatrolForwardProgressWatchdog.


def test_game_jump_reuses_configured_jump_key_and_respects_stop(monkeypatch):
    commands = []
    monkeypatch.setattr(input_control, 'hop_game_forward',
                        lambda allowed, *, forward_key, jump_key, cancelled:
                        commands.append((forward_key, jump_key)))
    settings = Config()
    input_control.dispatch_game_action('patrol_jump', settings)
    assert commands == [('w', 'space')]
    with pytest.raises(RuntimeError, match='foreground'):
        input_control.dispatch_game_action('patrol_jump', settings, background=True)
    with pytest.raises(RuntimeError, match='cancelled'):
        input_control.dispatch_game_action('patrol_jump', settings,
                                           cancelled=lambda: True)
    assert commands == [('w', 'space')]


def test_cancelled_obstacle_hop_releases_forward_and_jump(monkeypatch):
    calls = []
    fake = SimpleNamespace(keyDown=lambda key, **kwargs: calls.append(('down', key, kwargs)),
                           keyUp=lambda key, **kwargs: calls.append(('up', key, kwargs)))
    monkeypatch.setitem(sys.modules, 'pydirectinput', fake)
    monkeypatch.setattr(input_control, 'game_has_focus', lambda allowed: True)
    checks = [0]

    def cancelled():
        checks[0] += 1
        return checks[0] >= 4  # after both keys were depressed

    with pytest.raises(RuntimeError, match='cancelled'):
        input_control.hop_game_forward(['wow.exe'], forward_key='w',
                                       jump_key='space', cancelled=cancelled)
    assert calls == [('down', 'w', {'_pause': False}),
                     ('down', 'space', {'_pause': False}),
                     ('up', 'space', {'_pause': False}),
                     ('up', 'w', {'_pause': False})]


def test_25ms_steering_pulse_avoids_input_library_100ms_pauses(monkeypatch):
    calls = []
    fake = SimpleNamespace(keyDown=lambda key, **kwargs: calls.append(('down', key, kwargs)),
                           keyUp=lambda key, **kwargs: calls.append(('up', key, kwargs)))
    monkeypatch.setitem(sys.modules, 'pydirectinput', fake)
    monkeypatch.setattr(input_control, 'game_has_focus', lambda allowed: True)
    input_control.hold_game_key('left', ['wow.exe'], seconds=.025)
    assert calls == [('down', 'left', {'_pause': False}),
                     ('up', 'left', {'_pause': False})]


def test_two_point_patrol_rejoins_and_respects_endpoint_direction():
    route = walked_route()
    config = Config(enable_patrol=True, patrol_route=route,
                    enable_movement=True, enable_vision_approach=True,
                    enable_sector_search=False, use_shield=False,
                    use_pain=False, main_damage='wand')
    engine = PriestEngine(config)
    nav = PatrolNavigator(route)
    nav.decide(Pose(0, 0, 1, 0, 1), 1)
    nav.decide(Pose(3, 0, 1, 0, 2), 2)
    engine.patrol_nav = nav
    engine.patrol_active = True
    engaged = Observation(hp=.95, mana=.9, target_hp=.9,
                          target_exists=True, target_dead=False,
                          target_seq=1, tap_denied=False, player_in_combat=False,
                          mobs_attacking=0, shield_aura='present')
    engine.update(engaged, 10)
    assert engine.patrol_nav is nav and nav.index == 2
    assert not engine.patrol_active
    engine.patrol_active = True  # simulate completed post-combat target scan
    no_target = Observation(hp=.95, mana=.9, target_hp=0,
                            target_exists=False, player_in_combat=False,
                            mobs_attacking=0, player_world_x=25,
                            player_world_y=15, player_world_map=1,
                            player_world_facing=0, position_tick=3)
    next_step = engine.update(no_target, 30)
    nearest = min(range(len(route['points'])),
                  key=lambda i: math.hypot(route['points'][i]['x'] - 25,
                                           route['points'][i]['y'] - 15))
    assert nav.recovery_index == nearest
    expected_direction = -1 if nearest == len(route['points']) - 1 else 1
    assert nav.direction == expected_direction
    assert nav.index == nearest + expected_direction
    assert next_step.action in ('turn_left', 'turn_right', 'move_forward')
    assert 'RECOVERY' in next_step.reason
