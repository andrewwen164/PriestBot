"""Shield is protective precondition for ANY low-HP Heal, not just AoE.

Smoke coverage includes a game-confirmed wand GCD, failed Shield attempts,
protected casts, cooldown lockouts, and bounded fallback when unsafe.
"""
import pytest
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine


def sight(hp=.43, mobs=1, **overrides):
    return Observation(**(dict(hp=hp, mana=.99, target_hp=1.,
                               mobs_attacking=mobs, shield_aura='absent',
                               gcd_active=False, casting=False,
                               error_seq=0, success_seq=0) | overrides))


def bot(**settings):
    return PriestEngine(Config(**(dict(use_shield=True, use_heal=True,
                                        main_damage='wand', use_pain=False,
                                        stop_wand_before_heal=True) | settings)))


@pytest.mark.parametrize('mobs', [0, 1, 2, 3, None])
def test_shield_precedes_heal_independent_of_attacker_count(mobs):
    e = bot()
    first = e.update(sight(mobs=mobs), 0)
    assert first.action == 'shield'
    protected = e.update(sight(mobs=mobs,shield_aura='present',
                               success_seq=1,success_spell='shield'), 1.8)
    assert protected.action == 'heal'
    assert e.heal_shield_attempts == 1


def test_wand_busy_then_shield_failure_retry_then_verified_heal():
    e = bot()
    assert e.update(sight(hp=.91, shield_aura='present',
                          target_attacking=True), 0).action == 'wand'
    assert e.update(sight(gcd_active=True), .2).action == 'stop_wand'
    assert e.update(sight(gcd_active=True), 1.6).action is None
    assert e.update(sight(gcd_active=False), 1.9).action == 'shield'
    assert e.update(sight(gcd_active=True, error_seq=1, error='failed'), 2.2).action is None
    assert e.update(sight(gcd_active=False), 3.8).action == 'shield'
    assert e.heal_shield_attempts == 2
    assert e.update(sight(hp=.36, shield_aura='present', gcd_active=True,
                          success_seq=1, success_spell='shield'), 4.0).action is None
    healed = e.update(sight(hp=.36, shield_aura='present',
                            success_seq=1, success_spell='shield'), 5.7)
    assert healed.action == 'heal'
    assert 'aura confirmed present' in healed.reason


def test_unconfirmed_twice_falls_back_to_heal_not_infinite_shield():
    e = bot()
    assert e.update(sight(), 0).action == 'shield'
    assert e.update(sight(error_seq=1, error='failed'), 1.8).action == 'shield'
    answer = e.update(sight(error_seq=2, error='failed'), 3.6)
    assert answer.action == 'heal'
    assert 'already attempted twice' in answer.reason


def test_critical_health_skips_second_shield_and_heals_immediately():
    e = bot()
    assert e.update(sight(), 0).action == 'shield'
    answer = e.update(sight(hp=.24, error_seq=1, error='failed'), 1.8)
    assert answer.action == 'heal'
    assert e.heal_shield_attempts == 1


def test_recover_recent_failed_proactive_shield_without_waiting_19_seconds():
    e = bot()
    e.last_shield = 20
    answer = e.update(sight(), 23)
    assert answer.action == 'shield'
    assert e.heal_shield_attempts == 1


def test_recent_confirmed_shield_lockout_proceeds_to_heal():
    e = bot()
    e.last_shield_confirmed_at = 3
    answer = e.update(sight(), 9)
    assert answer.action == 'heal'
    assert 'Weakened Soul' in answer.reason


def test_disabled_shield_is_explicit_and_does_not_block_heal():
    e = bot(use_shield=False)
    answer = e.update(sight(), 0)
    assert answer.action == 'heal'
    assert 'disabled in Farm settings' in answer.reason


def test_old_unconfirmed_heal_does_not_block_next_protection():
    e = bot()
    assert e.update(sight(), 0).action == 'shield'
    assert e.update(sight(), 1.8).action == 'shield'
    assert e.update(sight(), 3.6).action == 'heal'
    e.update(sight(hp=.8), 11)  # no success event, fallback elapsed
    assert not e.heal_pending
    assert e.update(sight(hp=.43), 21.5).action == 'shield'
