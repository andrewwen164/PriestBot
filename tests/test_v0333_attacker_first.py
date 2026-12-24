"""Regressions for strict attacker-first behavior after a Mind Blast pull."""

from pathlib import Path

from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine


def seen(**changes):
    base = dict(
        hp=.90, mana=.95, target_hp=.90, target_exists=True,
        target_dead=False, target_seq=1, target_attacking=False,
        success_seq=0,
        player_in_combat=True, mobs_attacking=1,
        casting=False, gcd_active=False,
        shield_aura='present', pain_aura='absent',
        mind_blast_range=True, pain_range=True, shoot_range=True,
    )
    return Observation(**(base | changes))


def caster(**config_overrides):
    settings = dict(main_damage='mind_blast_wand', use_shield=False,
                    use_heal=False, use_pain=True)
    return PriestEngine(Config(**(settings | config_overrides)))


def test_mind_blast_success_is_not_permission_to_hit_a_non_attacker():
    """Reproduces the observed Mind Blast -> repeated Tab -> stalled-target log."""
    bot = caster()
    first = bot.update(seen(target_hp=1, player_in_combat=False,
                            mobs_attacking=0, target_seq=7), 0)
    assert first.action == 'mind_blast'

    # During an actual separate aggro, the original mob is still selected but
    # is NOT attacking us. Neither the confirmed MB nor missing Pain authorizes
    # offensive continuation against that mob.
    switched = bot.update(seen(target_seq=7, target_hp=.90,
                               success_spell='mind_blast', success_seq=1), 1.8)
    assert switched.action == 'next_target'
    assert 'Known combat' in switched.reason

    # No confirmed target change: never cast Pain/wand against wrong mob.
    assert bot.update(seen(target_seq=7), 2.0).action is None
    stopped = bot.update(seen(target_seq=7), 4.0)
    assert stopped.action == 'clear_target'
    assert 'Tab selected same mob' in stopped.reason
    assert bot.update(seen(target_seq=8, target_exists=False), 6.0).action == 'next_target'

    # Manual target choice / a changed Tab target that IS attacking may resume.
    reacquired = bot.update(seen(target_seq=8, target_attacking=True), 22.0)
    assert reacquired.action in ('mind_blast', 'pain', 'wand')
    assert bot.aggro_scan_count == 0


def test_confirmed_tab_target_changes_allow_bounded_search_and_no_offense():
    bot = caster()
    assert bot.update(seen(target_seq=1), 0).action == 'next_target'
    for index in range(2, 5):
        candidate = bot.update(seen(target_seq=index), (index - 1) * 2.0)
        assert candidate.action == 'next_target', candidate.reason
    # Four Tab presses, four changed targets, but none attacking: retry later.
    paused = bot.update(seen(target_seq=5), 8.0)
    assert paused.action is None and 'four Tab probes' in paused.reason
    assert not paused.stop
    assert bot.update(seen(target_seq=5), 11).action == 'next_target'


def test_unreadable_threat_does_not_count_as_confirmed_attacker():
    bot = caster()
    assert bot.update(seen(target_attacking=None), 0).action == 'next_target'
    assert bot.update(seen(target_attacking=None), 1).action is None
    assert bot.update(seen(target_attacking=None), 2.1).action == 'clear_target'


def test_attacker_behind_camera_blocks_other_target_even_with_no_visible_mobs():
    bot = caster()
    result = bot.update(seen(mobs_attacking=0, target_attacking=False), 0)
    assert result.action == 'next_target'
    assert bot.update(seen(mobs_attacking=0, target_attacking=False), 2.1).action == 'clear_target'


def test_confirmed_attacker_resumes_pain_without_unrelated_target_scan():
    bot = caster()
    result = bot.update(seen(target_attacking=True), 0)
    assert result.action == 'mind_blast'
    result = bot.update(seen(target_attacking=True, success_spell='mind_blast',
                             success_seq=1, target_hp=.85), 1.8)
    assert result.action == 'pain'


def test_wand_stops_before_switching_away_from_unengaged_target():
    bot = PriestEngine(Config(main_damage='wand', use_shield=False,
                              use_heal=False, use_pain=False,
                              stop_wand_before_heal=True))
    assert bot.update(seen(player_in_combat=False, mobs_attacking=0), 0).action == 'wand'
    interrupted = bot.update(seen(target_attacking=False), 2)
    assert interrupted.action == 'stop_wand'
    switched = bot.update(seen(target_attacking=False), 2.5)
    assert switched.action == 'next_target'
    assert not bot.wand_active


def test_shield_and_heal_preempt_unverified_attacker_search_at_low_hp():
    bot = PriestEngine(Config(main_damage='wand', use_shield=True,
                              use_heal=True, use_pain=False))
    shield = bot.update(seen(hp=.45, shield_aura='absent'), 0)
    assert shield.action == 'shield'
    # Once shield is active, low-HP Heal is a defense action, not an attack.
    heal = bot.update(seen(hp=.45, shield_aura='present'), 1.8)
    assert heal.action == 'heal'


def test_out_of_combat_nonattacker_still_allowed_normal_rotation():
    bot = caster()
    result = bot.update(seen(player_in_combat=False, mobs_attacking=0,
                             target_attacking=False), 0)
    assert result.action == 'mind_blast'


def test_diagnostic_command_exists_in_installed_addon():
    lua = (Path(__file__).resolve().parents[1] /
           'addons' / 'PriestBridge' / 'PriestBridge.lua').read_text(encoding='utf-8')
    assert "elseif msg == 'attacker' then" in lua
    assert 'PriestBridge attacker diagnostic:' in lua
    assert "safeUnit(UnitThreatSituation,'player','target')" in lua
