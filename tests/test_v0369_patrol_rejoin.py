"""v0.36.9: rejoin a recorded trail after a pull and explain patrol rejection."""

from dataclasses import replace

from priestbot.engine import Observation, PriestEngine
from priestbot.patrol import (INITIAL_REJOIN_MAX_YARDS, PatrolNavigator, Pose,
                              distance)
from test_v0332_two_point_patrol_aggro_shield import walked_route
from test_v0336_farming_controller import farming_config, idle


def test_patrol_is_anchored_at_b_during_first_idle_observation():
    config = farming_config(enable_autoloot=True, use_shield=False,
                            use_fortitude=False, use_inner_fire=False)
    engine = PriestEngine(config)
    end = config.patrol_route['points'][-1]
    obs = idle(player_world_x=end['x'], player_world_y=end['y'],
               player_world_facing=end['facing'])
    engine.update(obs, 0)
    nav = engine.patrol_nav
    assert nav is not None and nav.direction == -1
    assert nav.index == len(nav.route['points']) - 2
    assert nav.recovery_index is None


def test_first_readable_pose_after_pull_can_rejoin_the_route():
    route = walked_route()
    nav = PatrolNavigator(route)
    # The first valid reading was delayed by combat and is 9 yards to the
    # side of the last recorded endpoint. A 3.5-yard-only anchor used to fail.
    end = route['points'][-1]
    pose = Pose(end['x'] + 9, end['y'], 1, 0, 12)
    step = nav.decide(pose, 12)
    assert nav.index is not None
    assert nav.recovery_index is not None
    assert step.action in ('turn_left', 'turn_right', 'move_forward')
    assert 'RECOVERY' in step.reason
    assert nav.paused_reason is None


def test_untrusted_distant_bootstrap_never_blind_walks():
    route = walked_route()
    nav = PatrolNavigator(route)
    obs = Pose(1000, 1000, 1, 0, 1)
    step = nav.decide(obs, 1)
    assert step.action is None
    assert nav.index is None
    assert f'{INITIAL_REJOIN_MAX_YARDS:g} yards' in step.reason


def test_nearest_rejoin_preserves_reverse_direction_from_b():
    route = walked_route(30)
    nav = PatrolNavigator(route)
    end = route['points'][-1]
    assert nav.anchor_from_pose(Pose(end['x'], end['y'], 1, end['facing'], 1))
    assert nav.direction == -1
    nav.interrupt_for_combat()
    # Mob kiting has moved beyond the latest segment, but remains near the
    # middle of the recorded trail. Return to the nearest trail point.
    pose = Pose(18, 16, 1, 0, 2)
    step = nav.decide(pose, 2)
    assert nav.recovery_index is not None
    rejoin = nav.route['points'][nav.recovery_index]
    assert distance(rejoin, vars(pose)) < distance(end, vars(pose))
    assert nav.direction == -1
    assert nav.index == nav.recovery_index - 1
    assert step.action in ('turn_left', 'turn_right', 'move_forward')


def test_loot_completion_returns_directly_to_route_without_full_sweep():
    engine = PriestEngine(farming_config(enable_autoloot=True, use_shield=False,
                                         use_fortitude=False, use_inner_fire=False))
    end = engine.cfg.patrol_route['points'][-1]
    standing = idle(player_world_x=end['x'], player_world_y=end['y'],
                    player_world_facing=end['facing'])
    engine.update(standing, 0)
    live_target = replace(standing, target_exists=True, target_dead=False,
                          target_hp=1., tap_denied=False)
    engine.update(live_target, 1)
    assert engine.patrol_resume_pending
    engine.loot_stage = 'verify'
    engine.loot_started_at = 1
    engine.loot_interact_at = 1
    engine.loot_open_before = 0
    engine.loot_slot_before = 0
    engine.loot_close_before = 0
    engine.loot_open_observed = True
    engine.loot_close_observed = True
    completed = engine.update(replace(standing, position_tick=2,
                                      loot_open_seq=1, loot_slot_seq=1,
                                      loot_close_seq=1), 3)
    assert 'LOOT COMPLETE' in completed.reason
    assert engine.patrol_active
    assert not engine.search_sweep_active
    assert not engine.patrol_resume_pending


def test_unavailable_patrol_logs_precise_pause_reason_in_transition():
    engine = PriestEngine(farming_config())
    engine.patrol_active = True
    engine.behavior.enter('PATROL', 'test', 0)
    # Optical world position missing: wait briefly then stop with a reason,
    # never strand the player in silent infinite stationary 360 scans.
    obs = Observation(hp=.95, mana=.95, target_hp=0,
                      player_in_combat=False, mobs_attacking=0)
    first = engine._patrol_or_stationary_search(obs, 1)
    assert first.action is None and first.reason.startswith('PATROL WAIT:')
    assert engine.patrol_active  # a single unreadable frame cannot strand us
    decision = engine._patrol_or_stationary_search(obs, 10)
    transitions = engine.behavior.drain_transitions()
    assert decision.action is None
    assert 'outdoor position/facing unreadable' in decision.reason
    assert 'outdoor position/facing unreadable' in transitions[-1].reason
    assert transitions[-1].current == 'PAUSED'
    assert decision.stop is True
    assert 'instead of repeating 360-degree searches' in decision.reason


def test_transient_position_loss_does_not_permanently_disable_patrol():
    route = walked_route()
    nav = PatrolNavigator(route)
    waiting = nav.decide(None, 0)
    assert waiting.action is None and waiting.reason.startswith('PATROL WAIT:')
    assert nav.paused_reason is None
    end = route['points'][-1]
    recovered = nav.decide(Pose(end['x'], end['y'], 1, end['facing'], 7), 1)
    assert recovered.action in ('turn_left', 'turn_right', 'move_forward')
    assert nav.paused_reason is None
    assert nav.direction == -1
