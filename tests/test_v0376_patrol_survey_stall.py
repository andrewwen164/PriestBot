"""v0.37.6: scans must not strand an A <-> B patrol in search mode.

These are deterministic planner/supervisor tests; they are not claims of
having observed actual Windows keyboard input or in-game navigation.
"""
from dataclasses import replace

from priestbot.engine import PriestEngine
from priestbot.patrol import PatrolNavigator, Pose
from test_v0332_two_point_patrol_aggro_shield import walked_route
from test_v0336_farming_controller import farming_config, idle


def _cfg(**overrides):
    settings = dict(use_heal=False, use_shield=False, use_renew=False,
                    use_fortitude=False, use_inner_fire=False,
                    enable_drink=False, camera_search_enabled=False)
    settings.update(overrides)
    return farming_config(**settings)


def test_stationary_patrol_never_starts_a_periodic_360_without_distance():
    engine = PriestEngine(_cfg(patrol_stride_yards=15.0))
    obs = idle(position_tick=1)
    engine._remember_patrol_origin(obs)
    engine.patrol_active = True
    engine.behavior.schedule_patrol_survey(0, 20)
    # Time alone cannot trigger another full 360 if player has not walked.
    result = engine.update(obs, 40)
    assert result.action in ('move_forward', 'turn_left', 'turn_right', None)
    assert engine.patrol_active is True
    assert engine.search_sweep_active is False
    assert engine.patrol_nav.stride_yards == 0


def test_periodic_survey_still_allowed_after_actual_progress():
    engine = PriestEngine(_cfg(patrol_stride_yards=15.0))
    obs = idle(position_tick=1)
    engine._remember_patrol_origin(obs)
    engine.patrol_active = True
    engine.behavior.schedule_patrol_survey(0, 20)
    engine.patrol_nav.stride_yards = 5.5
    result = engine.update(obs, 40)
    assert result.action in ('turn_right', 'camera_pan_right')
    assert engine.search_sweep_active is True
    assert engine.patrol_active is False


def test_permanent_patrol_navigation_fault_stops_instead_of_stationary_farming():
    engine = PriestEngine(_cfg())
    obs = idle(position_tick=1)
    engine._remember_patrol_origin(obs)
    engine.patrol_active = True
    engine.patrol_nav.paused_reason = 'turn control did not change facing'
    result = engine.update(obs, 10)
    assert result.stop is True
    assert 'turn control did not change facing' in result.reason
    assert 'instead of repeating 360-degree searches' in result.reason
    assert engine.behavior.state == 'PAUSED'
    assert not engine.patrol_active
    assert not engine.search_sweep_active


def test_stale_hard_fault_during_survey_cannot_restart_stationary_scanning():
    engine = PriestEngine(_cfg())
    obs = idle(position_tick=1)
    engine._remember_patrol_origin(obs)
    engine.search_sweep_active = True
    engine.search_sweep_turns_done = 1
    engine.patrol_nav.paused_reason = 'no movement progress after six jump attempts'
    result = engine.update(obs, 6)
    assert result.stop
    assert 'no movement progress' in result.reason
    assert engine.behavior.state == 'PAUSED'
    assert not engine.search_sweep_active


def test_full_360_survey_completes_then_resumes_reverse_leg_at_b():
    engine = PriestEngine(_cfg(enable_sector_search=False,
                               search_sweep_turns=2,
                               patrol_stride_yards=10.0))
    end = engine.cfg.patrol_route['points'][-1]
    obs = idle(player_world_x=end['x'], player_world_y=end['y'],
               player_world_facing=end['facing'], position_tick=2)
    engine._remember_patrol_origin(obs)
    engine.patrol_active = True
    nav = engine.patrol_nav
    assert nav.direction == -1  # at B go toward A
    nav.stride_yards = 11.0
    first = engine.update(obs, 10)
    assert first.action in ('turn_right', 'camera_pan_right')
    assert engine.search_sweep_active
    # No 360 telemetry feedback required for bounded two-sector scan to finish.
    for t in (11, 12, 13, 14, 15, 16):
        engine.update(obs, t)
        if engine.patrol_active and not engine.search_sweep_active:
            break
    assert engine.patrol_active is True
    assert engine.search_sweep_active is False
    assert engine.patrol_nav is nav
    assert nav.direction == -1
    after = engine.update(obs, 17)
    assert after.action in ('turn_left', 'turn_right', 'move_forward')
    assert engine.patrol_active
    assert not engine.search_sweep_active


def test_repeated_a_to_b_to_a_b_to_a_with_explicit_endpoint_reversal():
    route = walked_route(length=18)
    nav = PatrolNavigator(route)
    t = 0.0
    for cycle in range(2):
        forward = route['points'] if cycle == 0 else route['points'][1:]
        for item in forward:
            t += .42
            step = nav.decide(Pose(item['x'], item['y'], 1,
                                   item['facing'], int(t * 10) % 256), t,
                              continuous=True)
        assert nav.direction == -1
        assert nav.index == len(route['points']) - 2
        assert 'reversing toward A' in step.reason
        # Resetting progress after a 360 must never reset the A/B direction.
        nav.reset_stride()
        for item in route['points'][-2::-1]:
            t += .42
            step = nav.decide(Pose(item['x'], item['y'], 1,
                                   item['facing'], int(t * 10) % 256), t,
                              continuous=True)
        assert nav.direction == 1
        assert nav.index == 1
        assert 'reversing toward B' in step.reason
        nav.reset_stride()
    assert nav.paused_reason is None
