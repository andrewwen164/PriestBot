"""Regression coverage for Shield-before-Heal at the configured HP threshold.

The engine must not delay healing indefinitely if Shield fails, is locked out,
would cost the last heal reserve, or cannot be used. All tests use simulated
addon observations; no WoW client is required.
"""
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine


def state(hp=.5, mana=.95, target_hp=.8, **flags):
    return Observation(hp, mana, target_hp, **flags)


def engine(**settings):
    return PriestEngine(Config(use_shield=True, use_heal=True, use_pain=False,
                               main_damage='wand', **settings))


def test_missing_shield_then_casted_heal_after_shared_gcd():
    e = engine()
    first = e.update(state(hp=.5, shield_aura='absent', casting=False), 0)
    assert first.action == 'shield' and 'before casted Heal' in first.reason
    assert e.update(state(hp=.5, shield_aura='absent'), 1.0).action is None
    next_one = e.update(state(hp=.5, shield_aura='absent'), 1.8)
    assert next_one.action == 'shield'  # unconfirmed first Shield: bounded retry
    next_one = e.update(state(hp=.5, shield_aura='absent'), 3.6)
    assert next_one.action == 'heal'
    assert e.heal_pending
    assert e.update(state(hp=.5, shield_aura='absent'), 4).action is None


def test_successfully_shielded_priest_still_heals_below_threshold():
    e = engine()
    assert e.update(state(hp=.5, success_seq=0), 0).action == 'shield'
    heal = e.update(state(hp=.5, success_seq=1, success_spell='shield',
                          shield_aura='present'), 1.8)
    assert heal.action == 'heal'
    assert e.confirmed_shield_until > 1.8


def test_existing_shield_immediately_goes_to_heal():
    assert engine().update(state(shield_aura='present'), 0).action == 'heal'
    # A duration estimate does not prove a protective absorb is still present.
    assert engine().update(state(shield_aura='estimated'), 0).action == 'shield'


def test_weakened_soul_interval_prevents_shield_before_heal():
    e = engine()
    e.last_shield_confirmed_at = 0
    assert e.update(state(shield_aura='absent'), 7).action == 'heal'


def test_failed_shield_attempt_falls_back_to_heal_not_a_shield_loop():
    e = engine()
    assert e.update(state(error_seq=0, shield_aura='absent'), 0).action == 'shield'
    # The addon reports a failure: permit exactly one GCD-safe retry.
    result = e.update(state(error_seq=1, error='failed', shield_aura='absent'), 1.8)
    assert result.action == 'shield'
    assert e.heal_shield_attempts == 2
    assert e.update(state(error_seq=2, error='failed', shield_aura='absent'), 3.6).action == 'heal'


def test_preserve_mana_for_heal_when_shield_is_not_affordable():
    assert engine().update(state(mana=.48), 0).action == 'heal'
    assert engine().update(state(mana=.24), 0).action == 'heal'


def test_no_shield_when_heal_or_shield_disabled():
    e = PriestEngine(Config(use_shield=False, use_heal=True, use_pain=False,
                            main_damage='wand'))
    assert e.update(state(), 0).action == 'heal'
    e = PriestEngine(Config(use_shield=True, use_heal=False, use_pain=False,
                            main_damage='wand'))
    assert e.update(state(target_hp=1), 0).reason.find('before casted Heal') < 0


def test_custom_heal_threshold_is_respected():
    e = engine(heal_below=.52)
    assert 'before casted Heal' not in e.update(state(hp=.53), 0).reason
    e = engine(heal_below=.52)
    assert e.update(state(hp=.52), 0).action == 'shield'


def test_prepend_shield_when_healing_between_mobs():
    e = engine()
    assert e.update(state(target_hp=0, target_exists=False), 0).action == 'shield'
    assert e.update(state(target_hp=0, target_exists=False), 1.8).action == 'shield'
    assert e.update(state(target_hp=0, target_exists=False), 3.6).action == 'heal'


def test_prepend_shield_when_healing_during_los_wait():
    e = engine()
    e.los_blocked_since = 0
    e.los_retry_at = 10
    assert e.update(state(), 0).action == 'shield'
    assert e.update(state(), 1.8).action == 'shield'
    assert e.update(state(), 3.6).action == 'heal'


def test_prepend_shield_over_pending_navigation():
    e = engine()
    e.pending_movement = 'vision_face'
    assert e.update(state(), 0).action == 'shield'
    assert e.update(state(), 1.8).action == 'shield'
    assert e.update(state(), 3.6).action == 'heal'


def test_new_health_episode_allows_shield_again_after_cooldown():
    e = engine()
    assert e.update(state(target_hp=0, target_exists=False), 0).action == 'shield'
    assert e.update(state(target_hp=0, target_exists=False), 1.8).action == 'shield'
    assert e.update(state(target_hp=0, target_exists=False), 3.6).action == 'heal'
    e.update(state(hp=.80, target_hp=0, target_exists=False), 9)
    assert not e.heal_shield_attempted
    assert e.update(state(target_hp=0, target_exists=False), 21.5).action == 'shield'


def test_gcd_from_a_recent_offensive_cast_precedes_defensive_shield():
    e = engine()
    assert e.update(state(hp=.85, shield_aura='present'), 0).action == 'wand'
    # At t1.7s, GCD and normal ready time are over.
    assert e.update(state(hp=.5), 1.8).action == 'shield'
    assert e.update(state(hp=.5), 3.6).action == 'shield'
    assert e.update(state(hp=.5), 5.4).action == 'heal'


def test_existing_real_cast_in_progress_cannot_be_interrupted_by_shield():
    assert engine().update(state(casting=True), 0).action is None
