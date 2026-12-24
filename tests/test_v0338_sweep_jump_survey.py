"""v0.33.8: measured behind-first facing, obstacle hops, fast camera scans."""
from dataclasses import replace
from math import pi

from priestbot.approach_monitor import ApproachProgressGuard
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.patrol import Pose
from priestbot.target_sweep import WideningTargetSweep
from test_v0336_farming_controller import farming_config, idle


def target(**kwargs):
    base = dict(hp=.95, mana=.99, target_hp=.95, target_exists=True,
                target_dead=False, target_seq=1, target_attacking=True,
                player_in_combat=True, mobs_attacking=1,
                vision_target_x=.50, vision_target_confidence=.99,
                smite_range=False, shoot_range=False, mind_blast_range=False,
                pain_range=False, player_world_x=0., player_world_y=0.,
                player_world_map=1, player_world_facing=0., position_tick=1,
                casting=False, gcd_active=False)
    return Observation(**(base | kwargs))


def test_behind_first_turn_is_measured_then_left_right_arcs_widen():
    scan = WideningTargetSweep(label='attacker')
    angle = 0.
    first_moves = []
    next_moves = []
    after_first = False
    for tick in range(50):
        step = scan.step(Pose(0, 0, 1, angle % (2*pi), tick), tick * .35)
        if step.checkpoint and not after_first:
            assert abs(abs(angle) - pi) < .2
            after_first = True
        elif step.checkpoint and after_first:
            break
        if step.action:
            (next_moves if after_first else first_moves).append(step.action)
            angle += (-1 if step.action == 'turn_right' else 1) * step.duration_s * 3.2
    assert first_moves and all(action == 'turn_right' for action in first_moves)
    assert next_moves and all(action == 'turn_right' for action in next_moves)
    assert scan.ARCS[1][1] < scan.ARCS[2][1] < scan.ARCS[3][1]


def test_confirmed_facing_error_uses_180_sweep_despite_visible_nameplate():
    bot = PriestEngine(Config(main_damage='mind_blast_wand', use_pain=False,
                              use_shield=False, use_heal=False,
                              enable_movement=True, enable_vision_approach=True,
                              stuck_timeout_s=13.0))
    seen = dict(vision_target_x=.31, vision_target_confidence=.99,
                mind_blast_range=True, pain_range=True, shoot_range=True,
                error_seq=0)
    assert bot.update(target(**seen), 0).action == 'mind_blast'
    now = 2.2
    pose_angle = 0.
    tick = 1
    result = bot.update(target(**(seen | dict(error='facing', error_seq=1,
                          position_tick=tick, player_world_facing=pose_angle))), now)
    turns = []
    for _ in range(12):
        if result.action is None:
            break
        assert result.action == 'turn_right', result.reason
        assert 'Widening facing-error sweep 1/12' in result.reason
        assert 'Adaptive steering' not in result.reason
        turns.append(result)
        pose_angle -= result.duration_s * 3.2
        tick += 1
        now += .90
        result = bot.update(target(**(seen | dict(error='facing', error_seq=1,
                            position_tick=tick, player_world_facing=pose_angle % (2*pi)))), now)
    assert len(turns) >= 2
    assert result.action is None and 'checkpoint' in result.reason
    assert abs(pose_angle) >= pi - .20
    # Reaching 180° releases ONE new offensive probe, not the old tiny
    # "centered nameplate" turn-right followed by endless facing failures.
    now += .35
    probe = bot.update(target(**(seen | dict(position_tick=tick + 1,
                       player_world_facing=pose_angle % (2*pi)))), now)
    assert probe.action == 'mind_blast', probe.reason
    # Another confirmed facing error resumes the same widening sequence.
    now += 2.2
    retry = bot.update(target(**(seen | dict(error='facing', error_seq=2,
                       position_tick=tick + 2, player_world_facing=pose_angle % (2*pi)))), now)
    assert retry.action == 'turn_right', retry.reason
    assert 'Widening facing-error sweep 2/12' in retry.reason
    assert bot.offensive_stall_s < 13.


def test_facing_sweep_resets_on_successful_spell():
    bot = PriestEngine(Config(main_damage='mind_blast_wand', use_pain=False,
                              use_shield=False, use_heal=False,
                              enable_movement=True, enable_vision_approach=True))
    initial = target(mind_blast_range=True, error_seq=0, success_seq=0)
    assert bot.update(initial, 0).action == 'mind_blast'
    turn = bot.update(replace(initial, error='facing', error_seq=1), 2.2)
    assert turn.action == 'turn_right'
    assert bot.facing_sweep.pulses == 1
    bot.update(replace(initial, success_spell='mind_blast', success_seq=1,
                       position_tick=2, player_world_facing=-1.9), 3.3)
    assert bot.facing_sweep.pulses == 0


def test_approach_progress_guard_requires_measured_stall_not_long_range():
    guard = ApproachProgressGuard(stall_after_s=1.5)
    assert guard.observe(target(), 0) is None
    assert guard.observe(target(position_tick=2, player_world_x=1.), .8) is None
    assert guard.observe(target(position_tick=3, player_world_x=2.), 1.8) is None
    assert guard.observe(target(position_tick=4, player_world_x=2.05), 2.6) is None
    assert guard.observe(target(position_tick=5, player_world_x=2.1), 3.5) == (
        'approach stalled: no measured forward progress')
    missing = ApproachProgressGuard()
    assert missing.observe(target(player_world_x=None), 0) == (
        'approach position telemetry unavailable; W released')


def jumping_bot(*, limit=6):
    bot = PriestEngine(Config(enable_movement=True, enable_vision_approach=True,
                              main_damage='wand', use_pain=False, use_heal=False,
                              use_shield=False, approach_jump_limit=limit))
    bot.pending_movement = 'vision_approach'
    bot.range_guided_approach = True
    bot.approach_started_at = 0.
    bot.last_action_kind = 'move_forward'
    bot.note_continuous_walk_complete(1., reason='approach stalled: no measured forward progress')
    return bot


def test_blocked_approach_hops_only_six_times_then_stops():
    bot = jumping_bot()
    for n in range(6):
        result = bot.update(target(position_tick=n+1), 2. + n)
        assert result.action == 'approach_jump', (n, result)
        assert f'{n+1}/6' in result.reason
    last = bot.update(target(position_tick=7), 8.1)
    assert last.stop and '6 jumps without progress' in last.reason
    assert bot.approach_jump_attempts == 6


def test_approach_jump_progress_resumes_normal_range_walk():
    bot = jumping_bot()
    assert bot.update(target(), 2).action == 'approach_jump'
    progress = bot.update(target(position_tick=2, player_world_x=1.1), 3)
    assert progress.action is None and 'RECOVERED' in progress.reason
    assert not bot.approach_jump_pending
    next_step = bot.update(target(position_tick=3, player_world_x=1.2), 3.4)
    assert next_step.action == 'move_forward'


def test_jump_recovery_never_ignores_unreadable_position_or_vision():
    bot = jumping_bot()
    assert bot.update(target(player_world_x=None), 2).stop
    bot = jumping_bot()
    no_vision = bot.update(target(vision_target_x=None, vision_target_confidence=0.), 2)
    assert no_vision.action != 'approach_jump'


def test_camera_only_survey_pan_tab_repeats_with_short_cadence():
    config = farming_config(enable_patrol=False, action_delay_s=1.7,
                            camera_search_enabled=True, search_sweep_turns=2)
    bot = PriestEngine(config)
    assert bot.update(idle(), 0).action == 'next_target'
    assert bot.update(idle(), 1.8).action == 'next_target'
    first = bot.update(idle(), 3.6)
    assert first.action == 'camera_pan_right'
    assert bot.ready_at == 3.6 + config.camera_survey_pan_settle_s
    assert bot.update(idle(), 3.7).action is None
    assert bot.update(idle(), 3.85).action == 'next_target'
    assert bot.ready_at == 3.85 + config.camera_survey_tab_settle_s
    assert bot.update(idle(), 4.12).action == 'camera_pan_right'


def test_saved_aggro_default_migrates_to_allow_full_widening_sweep():
    assert Config.from_dict({'aggro_search_timeout_s': 35.}).aggro_search_timeout_s == 85.
    assert Config.from_dict({'aggro_search_timeout_s': 24.}).aggro_search_timeout_s == 24.
