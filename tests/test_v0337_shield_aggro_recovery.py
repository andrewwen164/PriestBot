"""v0.33.7: uncertain Shield is not immunity; stalled Tab cannot hang forever."""

from dataclasses import replace

from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine


def combat(**overrides):
    defaults = dict(hp=.45, mana=.95, target_hp=.8, target_exists=True,
                    target_dead=False, target_seq=1, player_in_combat=True,
                    mobs_attacking=1, target_attacking=False,
                    shield_aura='estimated', gcd_active=False, casting=False,
                    success_seq=0)
    return Observation(**(defaults | overrides))


def test_estimated_shield_does_not_skip_emergency_protection():
    bot = PriestEngine(Config(use_heal=True, use_shield=True, use_pain=False,
                              main_damage='wand', stop_wand_before_heal=True))
    # The addon can report a successful cast in the last 30 seconds while
    # the absorb has already been consumed by an attacking mob.
    assert bot.update(combat(), 0).action == 'shield'
    # Even a successful Shield cast isn't evidence of current absorb if
    # direct aura observation is restricted; it *does* start a 15s lockout.
    result = bot.update(combat(success_seq=1, success_spell='shield'), 1.8)
    assert result.action == 'heal'
    assert 'likely Weakened Soul' in result.reason


def test_old_cast_estimate_does_not_block_second_shield():
    bot = PriestEngine(Config(use_heal=True, use_shield=True, use_pain=False,
                              main_damage='wand'))
    bot.last_shield_confirmed_at = 0
    bot.last_shield = 0
    bot.confirmed_shield_until = 30
    assert bot.update(combat(shield_aura='estimated'), 20).action == 'shield'
    # A confirmed visible aura still prevents needless repeat casts.
    verified = PriestEngine(Config(use_heal=True, use_shield=True,
                                   main_damage='wand'))
    assert verified.update(combat(shield_aura='present'), 20).action == 'heal'


def test_recent_successful_shield_is_locked_out_even_when_absorbed():
    bot = PriestEngine(Config(use_heal=True, use_shield=True,
                              main_damage='wand'))
    bot.last_shield_confirmed_at = 5
    result = bot.update(combat(shield_aura='absent'), 12)
    assert result.action == 'heal'
    assert 'likely Weakened Soul' in result.reason


def test_attacker_tab_same_target_clears_then_reprobes_without_attacking():
    bot = PriestEngine(Config(use_heal=False, use_shield=False,
                              main_damage='mind_blast_wand'))
    state = combat(hp=.90, mana=.99, shield_aura='present')
    assert bot.update(state, 0).action == 'next_target'
    assert bot.update(state, .4).action is None
    assert bot.update(state, 2.1).action == 'clear_target'
    assert bot.update(replace(state, target_seq=2, target_exists=False), 4).action == 'next_target'
    assert bot.update(replace(state, target_seq=3, target_attacking=True), 6).action == 'mind_blast'


def test_attacker_four_tab_probes_trigger_bounded_in_place_turn():
    bot = PriestEngine(Config(use_heal=False, use_shield=False,
                              main_damage='wand', enable_movement=True))
    state = combat(hp=.90, player_world_x=0., player_world_y=0.,
                   player_world_map=1, player_world_facing=0., position_tick=1)
    assert bot.update(state, 0).action == 'next_target'
    for seq, at in [(2, 2), (3, 4), (4, 6)]:
        assert bot.update(replace(state, target_seq=seq), at).action == 'next_target'
    turn = bot.update(replace(state, target_seq=5), 8)
    assert turn.action == 'turn_right'
    assert 'Widening attacker sweep 1/12' in turn.reason
    assert turn.duration_s is not None and turn.duration_s <= .65
    assert bot.update(replace(state, target_seq=5), 8.1).action is None
    # A next turn is prohibited without fresh, actually changed heading.
    waiting = bot.update(replace(state, target_seq=5, position_tick=1), 10)
    assert waiting.action is None
    assert 'position telemetry stopped' in waiting.reason


def test_attacker_recovery_has_absolute_safety_timeout():
    bot = PriestEngine(Config(use_heal=False, use_shield=False,
                              main_damage='wand', aggro_search_timeout_s=25))
    state = combat(hp=.91)
    assert bot.update(state, 0).action == 'next_target'
    timeout = bot.update(state, 25.1)
    assert timeout.stop and 'AGGRO STOPPED' in timeout.reason


def test_defense_always_preempts_attacker_recovery():
    bot = PriestEngine(Config(use_heal=True, use_shield=True,
                              use_pain=False, main_damage='wand'))
    bot.update(combat(hp=.95, shield_aura='present'), 0)
    defend = bot.update(combat(hp=.42, shield_aura='estimated'), 2)
    assert defend.action == 'shield'
