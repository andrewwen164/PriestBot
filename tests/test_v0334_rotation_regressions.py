"""The user's real v0.33.3 regressions: Mind Blast stalls, missing wand after Heal."""

import pytest

from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine


def sample(**changes):
    base = dict(
        hp=.94, mana=.95, target_hp=.9, target_exists=True,
        target_dead=False, target_seq=5, success_seq=0,
        target_attacking=None, player_in_combat=False, mobs_attacking=0,
        casting=False, heal_casting=False, gcd_active=False,
        shield_aura='present', pain_aura='absent',
        mind_blast_range=True, pain_range=True, shoot_range=True,
    )
    return Observation(**(base | changes))


@pytest.mark.parametrize('count,attacker', [(0, False), (0, None),
                                           (None, False), (1, None)])
def test_mind_blast_success_keeps_original_target_without_proof_of_another_attacker(count, attacker):
    bot = PriestEngine(Config(main_damage='mind_blast_wand',
                              use_shield=False, use_pain=True, use_heal=False))
    assert bot.update(sample(target_hp=1), 0).action == 'mind_blast'
    # In combat following OUR own Mind Blast: do not misinterpret the
    # player combat flag as proof another mob needs to be targeted.
    pain = bot.update(sample(player_in_combat=True, mobs_attacking=count,
                             target_attacking=attacker, success_spell='mind_blast',
                             success_seq=1), 1.8)
    assert pain.action == 'pain', pain.reason
    wand = bot.update(sample(player_in_combat=True, mobs_attacking=count,
                             target_attacking=attacker, pain_aura='present',
                             success_spell='pain', success_seq=2), 3.4)
    assert wand.action == 'wand', wand.reason


def test_known_different_attacker_still_preempts_the_committed_target():
    bot = PriestEngine(Config(main_damage='mind_blast_wand', use_shield=False,
                              use_pain=True, use_heal=False))
    assert bot.update(sample(), 0).action == 'mind_blast'
    diverted = bot.update(sample(player_in_combat=True, mobs_attacking=1,
                                 target_attacking=False, success_spell='mind_blast',
                                 success_seq=1), 1.8)
    assert diverted.action == 'next_target'
    assert bot.update(sample(target_seq=5, player_in_combat=True,
                             mobs_attacking=1, target_attacking=False), 2.1).action is None


def test_two_visible_attackers_require_attacker_search_even_if_selected_threat_unknown():
    bot = PriestEngine(Config(main_damage='wand', use_pain=False,
                              use_heal=False, use_shield=False))
    assert bot.update(sample(), 0).action == 'wand'
    blocked = bot.update(sample(player_in_combat=True, mobs_attacking=2), 2.0)
    assert blocked.action in ('stop_wand', 'clear_target')


def test_tabbed_uncommitted_target_cannot_inherit_original_pull_permission():
    bot = PriestEngine(Config(main_damage='wand', use_pain=False,
                              use_heal=False, use_shield=False))
    assert bot.update(sample(), 0).action == 'wand'
    attempted = bot.update(sample(player_in_combat=True, mobs_attacking=1,
                                  target_seq=6, target_attacking=None), 2.0)
    assert attempted.action == 'next_target'  # can probe, never attack unknown threat


def test_shield_then_heal_cast_end_without_success_signal_resumes_wand_promptly():
    bot = PriestEngine(Config(main_damage='wand', use_pain=False,
                              use_heal=True, use_shield=True,
                              stop_wand_before_heal=True))
    assert bot.update(sample(), 0).action == 'wand'
    assert bot.update(sample(hp=.48, shield_aura='absent',
                             player_in_combat=True), 2).action == 'stop_wand'
    assert bot.update(sample(hp=.48, shield_aura='absent',
                             player_in_combat=True), 3.6).action is None
    shield = bot.update(sample(hp=.48, shield_aura='absent',
                               player_in_combat=True), 3.8)
    assert shield.action == 'shield'
    heal = bot.update(sample(hp=.48, shield_aura='present',
                             player_in_combat=True), 5.6)
    assert heal.action == 'heal'
    assert bot.update(sample(hp=.48, casting=True, heal_casting=True,
                             player_in_combat=True), 5.9).action is None
    ended = bot.update(sample(hp=.85, casting=False, heal_casting=False,
                              player_in_combat=True), 8.4)
    assert ended.action is None
    assert not bot.heal_pending
    # Previously the bot would wait until 11.7s or never leave attacker pause.
    resumed = bot.update(sample(hp=.85, player_in_combat=True), 8.7)
    assert resumed.action == 'wand', resumed.reason


def test_confirmed_heal_success_resumes_wand_on_our_own_target():
    bot = PriestEngine(Config(main_damage='wand', use_pain=False,
                              use_heal=True, use_shield=False))
    assert bot.update(sample(), 0).action == 'wand'
    assert bot.update(sample(hp=.48, player_in_combat=True), 1.8).action == 'heal'
    assert bot.update(sample(hp=.48, casting=True, heal_casting=True), 2.2).action is None
    resumed = bot.update(sample(hp=.86, player_in_combat=True,
                                success_spell='heal', success_seq=1), 5)
    assert resumed.action == 'wand', resumed.reason


def test_mind_blast_pain_wand_heal_returns_to_wand_without_reopening_mob():
    bot = PriestEngine(Config(main_damage='mind_blast_wand', use_pain=True,
                              use_heal=True, use_shield=True))
    assert bot.update(sample(target_hp=1), 0).action == 'mind_blast'
    assert bot.update(sample(player_in_combat=True, success_seq=1,
                             success_spell='mind_blast'), 1.8).action == 'pain'
    assert bot.update(sample(player_in_combat=True, success_seq=2,
                             success_spell='pain', pain_aura='present'), 3.4).action == 'wand'
    assert bot.update(sample(hp=.49, shield_aura='absent',
                             player_in_combat=True), 5.3).action == 'shield'
    assert bot.update(sample(hp=.49, shield_aura='present',
                             player_in_combat=True), 7.1).action == 'heal'
    assert bot.update(sample(hp=.49, casting=True, heal_casting=True,
                             player_in_combat=True), 7.6).action is None
    result = bot.update(sample(hp=.87, target_hp=.36, pain_aura='absent',
                               player_in_combat=True, success_seq=3,
                               success_spell='heal'), 10.1)
    assert result.action == 'wand', result.reason


def test_low_health_after_failed_heal_does_not_wand_before_defense():
    bot = PriestEngine(Config(main_damage='wand', use_pain=False,
                              use_heal=True, use_shield=True))
    assert bot.update(sample(hp=.45, shield_aura='absent'), 0).action == 'shield'
    assert bot.update(sample(hp=.45, shield_aura='present'), 1.8).action == 'heal'
    assert bot.update(sample(hp=.43, casting=True, heal_casting=True), 2.1).action is None
    after = bot.update(sample(hp=.43, shield_aura='present',
                              casting=False, heal_casting=False), 5.6)
    assert after.action is None
    followup = bot.update(sample(hp=.43, shield_aura='present'), 5.9)
    assert followup.action == 'heal'
