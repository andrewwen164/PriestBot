"""v0.37.0: long patrol strides, then a full sector sweep, repeat A <-> B."""

import math

from priestbot.config import Config
from priestbot.engine import PriestEngine
from priestbot.patrol import PatrolNavigator, Pose
from test_v0332_two_point_patrol_aggro_shield import walked_route
from test_v0336_farming_controller import farming_config, idle


def test_straight_trail_uses_substantially_longer_w_hold():
    nav = PatrolNavigator(walked_route(60))
    decision = nav.decide(Pose(0, 0, 1, 0, 1), 0)
    assert decision.action == 'move_forward'
    assert decision.duration_s >= .55  # formerly <= .33s
    assert decision.duration_s <= .83
    assert nav.index == 1


def test_long_hold_does_not_turn_back_to_waypoints_it_passed():
    nav = PatrolNavigator(walked_route(60))
    assert nav.decide(Pose(0, 0, 1, 0, 1), 0).action == 'move_forward'
    decision = nav.decide(Pose(5.7, 0, 1, 0, 2), 1)
    assert nav.index >= 3  # next forward waypoint, not 3 yards behind us
    assert nav.direction == 1
    assert decision.action in ('move_forward', 'turn_left', 'turn_right')


def test_lookahead_stops_before_a_sharp_recorded_turn():
    nav = PatrolNavigator(walked_route(60))
    pose = Pose(0, 0, 1, 0, 1)
    assert nav.anchor_from_pose(pose)
    # Route bends at (6, 0) toward (9, 3); do not aim W across the corner.
    assert nav._lookahead(pose) == 2


def test_measured_distance_not_keypresses_triggers_stride():
    nav = PatrolNavigator(walked_route(60))
    poses = [Pose(0, 0, 1, 0, 1), Pose(5, 0, 1, 0, 2),
             Pose(9, 3, 1, math.pi / 4, 3)]
    nav.anchor_from_pose(poses[0])
    for pose in poses:
        nav.record_patrol_progress(pose)
    assert nav.stride_yards > 9
    nav.reset_stride()
    assert nav.stride_yards == 0
    nav.record_patrol_progress(poses[-1])
    assert nav.stride_yards == 0


def test_stride_starts_360_search_even_if_standalone_sector_search_is_off():
    cfg = farming_config(enable_sector_search=False, use_shield=False,
                         use_renew=False, use_fortitude=False,
                         use_inner_fire=False, patrol_stride_yards=10.)
    engine = PriestEngine(cfg)
    end = cfg.patrol_route['points'][-1]
    observation = idle(player_world_x=end['x'], player_world_y=end['y'],
                       player_world_facing=end['facing'])
    engine._remember_patrol_origin(observation)
    engine.patrol_active = True
    engine.patrol_nav.stride_yards = 10.1
    result = engine.update(observation, 5)
    assert result.action in ('turn_right', 'camera_pan_right')
    assert engine.search_sweep_active
    assert not engine.patrol_active
    transitions = engine.behavior.drain_transitions()
    assert any('10.1-yard patrol stride' in t.reason for t in transitions)
    assert engine.patrol_nav.stride_yards == 0
    for tick in range(6, 11):
        engine.update(observation, tick)
        if engine.patrol_active and not engine.search_sweep_active:
            break
    assert engine.patrol_active and not engine.search_sweep_active
    # The same stride -> survey cycle can repeat, rather than terminating
    # after the first scan or running an endless stationary search.
    engine.patrol_nav.stride_yards = 10.2
    repeated = engine.update(observation, 12)
    assert engine.search_sweep_active
    assert repeated.action in ('turn_right', 'camera_pan_right')


def test_patrol_no_longer_tabs_between_every_movement_pulse():
    cfg = farming_config(use_shield=False, use_renew=False,
                         use_fortitude=False, use_inner_fire=False)
    engine = PriestEngine(cfg)
    end = cfg.patrol_route['points'][-1]
    first_obs = idle(player_world_x=end['x'], player_world_y=end['y'],
                     player_world_facing=end['facing'])
    engine._remember_patrol_origin(first_obs)
    engine.patrol_active = True
    first = engine.update(first_obs, 1)
    second = engine.update(first_obs, 2)
    assert first.action != 'next_target'
    assert second.action != 'next_target'
    assert not engine.patrol_probe_next


def test_combat_drops_old_stride_progress():
    nav = PatrolNavigator(walked_route())
    nav.stride_yards = 9.9
    nav.interrupt_for_combat()
    assert nav.stride_yards == 0


def test_invalid_stride_setting_resets_to_safe_default():
    assert Config.from_dict({'patrol_stride_yards': 'forever'}).patrol_stride_yards == 10.
    assert Config.from_dict({'patrol_stride_yards': -100}).patrol_stride_yards == 10.
    assert Config.from_dict({'patrol_stride_yards': float('nan')}).patrol_stride_yards == 10.
    assert Config.from_dict({'patrol_stride_yards': 12.5}).patrol_stride_yards == 12.5
    assert Config.from_dict({'patrol_stride_yards': 37}).patrol_stride_yards == 37
