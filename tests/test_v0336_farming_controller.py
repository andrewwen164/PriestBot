"""v0.33.6 continuous patrol/search coordination and safe defense handoff."""
from dataclasses import replace
from math import pi

import pytest

from priestbot.behavior import BehaviorController
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.patrol import Pose
from priestbot.target_sweep import WideningTargetSweep
from test_v030_hybrid_navigation import approach_config, no_target, target
from test_v0332_two_point_patrol_aggro_shield import walked_route


def farming_config(**overrides):
    config = approach_config(enable_patrol=True, patrol_route=walked_route(),
                             enable_sector_search=True, camera_search_enabled=False,
                             search_sweep_turns=2, action_delay_s=.1,
                             respawn_wait_s=2., patrol_full_sweep_interval_s=20.,
                             main_damage='wand', use_heal=False)
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


def idle(**overrides):
    return replace(no_target(player_in_combat=False, mobs_attacking=0,
                             player_world_x=0, player_world_y=0,
                             player_world_map=1, player_world_facing=0,
                             position_tick=1), **overrides)


def finish_two_sector_survey(engine):
    # Two initial Tab misses; alternate turn and Tab; then transition.
    for at, expected in ((0,'next_target'), (.3,'next_target'),
                         (.6,'turn_right'), (1.2,'next_target'),
                         (1.5,'turn_right'), (2.1,'next_target')):
        got = engine.update(idle(), at)
        assert got.action == expected, (at, got)
    return engine.update(idle(), 2.4)


def test_behavior_controller_records_only_real_state_changes():
    ctl = BehaviorController()
    ctl.enter('SEARCH', 'already searching', 0)
    ctl.enter('SURVEY', '12 sectors', 1)
    ctl.enter('SURVEY', 'same state', 2)
    ctl.enter('PATROL', 'resuming after scan', 3)
    events = ctl.drain_transitions()
    assert [(e.previous, e.current) for e in events] == [
        ('SEARCH', 'SURVEY'), ('SURVEY', 'PATROL')]
    assert ctl.drain_transitions() == ()
    ctl.schedule_patrol_survey(3, 10)  # 20-second minimum
    assert not ctl.patrol_survey_due(22.9, enabled=True)
    assert ctl.patrol_survey_due(23, enabled=True)
    assert not ctl.patrol_survey_due(24, enabled=False)


def test_completed_survey_starts_patrol_and_schedules_periodic_new_sweep():
    engine = PriestEngine(farming_config())
    done = finish_two_sector_survey(engine)
    assert 'starting recorded patrol' in done.reason
    assert engine.patrol_active
    assert engine.behavior.state == 'PATROL'
    assert engine.behavior.next_patrol_survey_at == 22.4
    # A scheduled rescan preempts another walking step only after some actual
    # distance has been observed. The navigator is not discarded.
    first = engine.update(idle(position_tick=2), 2.8)
    assert first.action == 'move_forward'
    nav = engine.patrol_nav
    nav.stride_yards = 4.0  # real travel (mocked), not elapsed idle time
    again = engine.update(idle(position_tick=3), 23)
    assert again.action == 'turn_right'
    assert engine.behavior.state == 'SURVEY'
    assert engine.patrol_nav is nav
    assert not engine.patrol_active
    assert 'SURVEY' in [ev.current for ev in engine.behavior.drain_transitions()]


def test_blocked_patrol_stops_instead_of_repeating_stationary_search():
    engine = PriestEngine(farming_config())
    finish_two_sector_survey(engine)
    missing = replace(idle(), player_world_x=None)
    result = engine.update(missing, 2.8)
    assert result.action is None
    assert result.reason.startswith('PATROL WAIT:')
    assert engine.behavior.state == 'PAUSED'
    assert engine.patrol_active  # transient missing pose does not strand route
    assert engine.update(missing, 3.0).action is None
    # No blind patrol steps; after eight seconds, stop the worker with the
    # precise reason rather than silently abandoning A<->B navigation.
    exhausted = engine.update(missing, 11.0)
    assert exhausted.stop is True
    assert 'instead of repeating 360-degree searches' in exhausted.reason
    assert engine.behavior.state == 'PAUSED'
    assert not engine.patrol_active
    assert not engine.search_sweep_active


def test_combat_preempts_patrol_and_records_handoff_without_losing_route():
    engine = PriestEngine(farming_config())
    finish_two_sector_survey(engine)
    engine.update(idle(position_tick=2), 2.8)
    nav = engine.patrol_nav
    selected = target(.5, target_attacking=True, tap_denied=False,
                      player_in_combat=True, mobs_attacking=1,
                      shoot_range=True)
    action = engine.update(selected, 4)
    assert action.action in ('wand', None)
    assert engine.behavior.state == 'COMBAT'
    assert engine.patrol_nav is nav
    assert not engine.patrol_active
    engine.update(idle(position_tick=3), 6)
    # v0.36.7 resumes the recorded route after a finished pull instead of
    # restarting the initial 360-degree search after every mob.
    assert engine.behavior.state == 'PATROL'
    assert engine.patrol_active
    assert engine.patrol_nav is nav


def test_no_patrol_retries_after_respawn_timer_not_permanent_idle():
    engine = PriestEngine(farming_config(enable_patrol=False))
    finish_two_sector_survey(engine)
    assert engine.behavior.state == 'SEARCH'
    assert engine.update(idle(), 3.0).action is None
    assert engine.update(idle(), 4.5).action == 'next_target'


def test_widening_selected_target_sweep_spans_full_circle_using_real_facing():
    sweep = WideningTargetSweep()
    facing = 0.
    unwrapped = 0.
    extremes = [0.]
    moves = []
    checkpoints = []
    for tick in range(100):
        step = sweep.step(Pose(0, 0, 1, facing % (2*pi), tick), tick * .40)
        if step.done:
            assert 'Full 360-degree' in step.reason
            break
        if step.checkpoint:
            checkpoints.append(step.reason)
            continue
        assert step.action in ('turn_left', 'turn_right')
        assert .06 <= step.duration_s <= .62
        moves.append(step.action)
        delta = (1 if step.action == 'turn_left' else -1) * step.duration_s * 3.2
        unwrapped += delta
        facing += delta
        extremes.append(unwrapped)
    else:
        raise AssertionError('Widening sweep did not finish within 100 polls')
    # Every direction around the player was swept at least once.
    assert max(extremes) - min(extremes) >= 2*pi - .20
    assert any(a != b for a,b in zip(moves,moves[1:]))
    assert all(a.startswith('turn_') for a in moves)
    assert moves[0] == 'turn_right'  # immediately try target directly behind
    assert len(checkpoints) == len(sweep.ARCS) - 1


def test_widening_selected_target_sweep_stops_when_facing_does_not_move():
    sweep = WideningTargetSweep()
    for tick in range(4):
        step = sweep.step(Pose(0, 0, 1, .2, tick), tick * .4)
    assert step.done and 'not changing' in step.reason


def test_engine_sweeps_offscreen_target_without_w_or_infinite_turns():
    engine = PriestEngine(approach_config(vision_marker_grace_s=.5))
    initial = target(None, player_world_x=0, player_world_y=0,
                     player_world_map=1, player_world_facing=0,
                     position_tick=1)
    engine.update(initial, 0)
    engine.update(initial, .3)
    first = engine.update(initial, .8)
    assert first.action == 'turn_right'
    assert 'Widening selected-target sweep' in first.reason
    assert engine.target_sweep.pulses == 1
    # Seeing the selected nameplate again ends the sweep and returns control
    # to the established fine-steering/approach logic.
    reacquired = engine.update(replace(initial, vision_target_x=.48,
                                      vision_target_confidence=.99,
                                      position_tick=2), 1.3)
    assert reacquired.action in ('move_forward', None)
    assert engine.target_sweep.pulses == 0


def test_shield_combo_waits_full_gcd_after_explicit_wand_stop():
    engine = PriestEngine(Config(main_damage='wand', use_shield=True,
                                  use_heal=True, use_pain=False,
                                  stop_wand_before_heal=True))

    def obs(hp, **overrides):
        values = dict(hp=hp, mana=.99, target_hp=1.,
                      target_exists=True, target_dead=False,
                      target_attacking=True, player_in_combat=True,
                      mobs_attacking=1, shield_aura='absent',
                      gcd_active=False, casting=False)
        return Observation(**(values | overrides))

    assert engine.update(obs(.90, shield_aura='present'), 0).action == 'wand'
    engine.pending_movement = 'vision_approach'
    engine.wand_start_at = 10
    stop = engine.update(obs(.48), .2)
    assert stop.action == 'stop_wand'
    assert engine.pending_movement is None
    assert engine.wand_start_at is None
    assert engine.defense_wand_stop_wait_until == pytest.approx(1.85)
    for now in (.5, 1.7, 1.8):
        waiting = engine.update(obs(.48), now)
        assert waiting.action is None
        assert 'DEFENSE WAIT' in waiting.reason
    assert engine.update(obs(.48, gcd_active=True), 1.9).action is None
    assert engine.update(obs(.48), 2.3).action == 'shield'
    assert engine.update(obs(.48, shield_aura='present',
                             success_seq=1, success_spell='shield'), 4.0).action == 'heal'
