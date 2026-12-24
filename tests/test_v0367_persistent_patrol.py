"""v0.36.7: combat interrupts the recorded A<->B objective, not the route."""

from dataclasses import replace

from priestbot.engine import PriestEngine
from test_v0332_two_point_patrol_aggro_shield import walked_route
from test_v0336_farming_controller import farming_config, idle
from test_v030_hybrid_navigation import target


def at_end(**changes):
    endpoint = walked_route()['points'][-1]
    fields = dict(player_world_x=endpoint['x'], player_world_y=endpoint['y'],
                  player_world_facing=endpoint['facing'])
    fields.update(changes)
    return idle(**fields)


def test_initial_scan_mob_does_not_erase_start_at_point_b():
    engine = PriestEngine(farming_config(enable_autoloot=False,
                                         use_pain=False, use_shield=False,
                                         use_fortitude=False, use_inner_fire=False))
    # Before any walking, the initial Tab/360 survey sees the recorded End.
    engine.update(at_end(), 0)
    navigator = engine.patrol_nav
    assert navigator is not None
    assert navigator.index == len(navigator.route['points']) - 2
    assert navigator.direction == -1  # B -> A

    mob = replace(at_end(), target_hp=1., target_exists=True,
                  target_dead=False, tap_denied=False)
    engine.update(mob, 1)
    assert not engine.patrol_active
    assert engine.patrol_resume_pending
    assert engine.patrol_nav is navigator

    # The fight moves us away from the recorded corridor. We must return to
    # the End waypoint rather than starting another complete 360 survey.
    after_fight = at_end(player_world_x=14., player_world_y=21.,
                         target_exists=False, target_hp=0., position_tick=5)
    result = engine.update(after_fight, 4)
    assert engine.patrol_active
    assert not engine.patrol_resume_pending
    assert not engine.search_sweep_active
    assert engine.patrol_nav is navigator
    assert navigator.recovery_index == len(navigator.route['points']) - 1
    assert result.reason.startswith('PATROL RECOVERY:')
    assert result.action in ('turn_left', 'turn_right', 'move_forward')
    assert not engine.patrol_probe_next  # return to path before new targets


def test_return_from_mob_preserves_hp_and_telemetry_safety():
    engine = PriestEngine(farming_config(enable_autoloot=False, use_shield=False,
                                         use_fortitude=False, use_inner_fire=False))
    engine.update(at_end(), 0)
    engine.update(replace(at_end(), target_hp=1., target_exists=True,
                          target_dead=False, tap_denied=False), 1)
    # A defeated mob cannot bypass the patrol-specific combat-clear guard.
    still_combat = engine.update(at_end(player_in_combat=True,
                                       position_tick=2), 4)
    assert still_combat.action != 'move_forward'
    assert 'combat' in still_combat.reason.lower()
    # When it truly becomes safe, navigation may resume.
    recovered = engine.update(at_end(position_tick=3), 5)
    assert recovered.reason.startswith('PATROL')


def test_loot_handoff_finishes_before_patrol_resumes():
    engine = PriestEngine(farming_config(enable_autoloot=False, use_shield=False,
                                         use_fortitude=False, use_inner_fire=False))
    engine.update(at_end(), 0)
    engine.update(replace(at_end(), target_hp=1., target_exists=True,
                          target_dead=False, tap_denied=False), 1)
    engine.loot_stage = 'pending'
    engine.loot_started_at = 1
    waiting = engine.update(at_end(position_tick=2, loot_open_seq=0,
                                  loot_slot_seq=0, loot_close_seq=0), 2)
    assert waiting.reason.startswith('LOOT')
    assert not engine.patrol_active
    engine._finish_loot(3, 'LOOT: completed')
    assert engine.patrol_active  # v0.36.9 resumes immediately after loot
    resumed = engine.update(at_end(position_tick=3), 4)
    assert engine.patrol_active
    assert resumed.reason.startswith('PATROL')


def test_disabled_patrol_keeps_original_post_combat_search():
    engine = PriestEngine(farming_config(enable_patrol=False,
                                         use_shield=False, use_fortitude=False,
                                         use_inner_fire=False))
    engine.update(replace(at_end(), target_hp=1., target_exists=True,
                          target_dead=False), 0)
    assert not engine.patrol_resume_pending
    engine.update(at_end(), 3)
    assert not engine.patrol_active
    assert engine.patrol_nav is None
