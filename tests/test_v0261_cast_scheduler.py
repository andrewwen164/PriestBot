"""v0.26.1: GCD-safe casts, live timing variation, and Pain health guard."""
import random

import pytest

from priestbot.config import Config
from priestbot.engine import CAST_ACTIONS, Observation, PriestEngine, cast_reaction_delay_s


def obs(hp=1.0, target=1.0, mana=1.0, **kwargs):
    return Observation(hp, mana, target, casting=False, **kwargs)


def engine(**overrides):
    return PriestEngine(Config(main_damage='wand', use_shield=False,
                               stuck_timeout_s=100, target_timeout_s=100,
                               **overrides))


@pytest.mark.parametrize('target_hp,expected', [(.99, 'pain'), (.35001, 'pain'),
                                                     (.35, 'pain'), (.34999, 'wand'),
                                                     (.12, 'wand')])
def test_pain_missing_at_35_percent_or_above(target_hp, expected):
    assert engine().update(obs(target=target_hp, pain_aura='absent'), 0).action == expected


@pytest.mark.parametrize('aura', ['present', 'estimated'])
def test_known_pain_prevents_recast_even_at_high_hp(aura):
    assert engine().update(obs(target=.8, pain_aura=aura), 0).action == 'wand'


def test_resisted_pain_is_not_retried_if_target_drops_below_35_percent():
    e = engine()
    assert e.update(obs(error_seq=0, success_seq=0), 0).action == 'pain'
    e.update(obs(target=.9, error='pain_resist', error_seq=1,
                 success_spell='pain', success_seq=1), .2)
    assert e.pain_retry_pending
    result = e.update(obs(target=.34, error_seq=1, success_seq=1), 1.5)
    assert result.action == 'wand'
    assert not e.pain_retry_pending


def test_gcd_blocks_immediate_heal_after_pain_then_heals_at_expiry():
    e = engine()
    assert e.update(obs(), 0).action == 'pain'
    for t in (.1, .9, 1.499):
        r = e.update(obs(hp=.40), t)
        assert r.action is None and 'global cooldown' in r.reason
    assert e.update(obs(hp=.40), 1.5).action == 'heal'
    assert e.wand_start_at is None
    assert e.heal_pending


def test_failed_heal_releases_long_watchdog_with_gcd_safe_retry():
    e = engine(use_pain=False)
    assert e.update(obs(hp=.50, error_seq=0), 0).action == 'heal'
    assert e.ready_at == pytest.approx(6.5)
    r = e.update(obs(hp=.50, error='failed', error_seq=1), .1)
    assert r.action is None
    assert not e.heal_pending
    assert e.ready_at == pytest.approx(1.5)
    assert e.update(obs(hp=.50, error_seq=1), 1.49).action is None
    assert e.update(obs(hp=.50, error_seq=1), 1.5).action == 'heal'


def test_failed_heal_does_not_erase_previously_confirmed_pain():
    e = engine()
    assert e.update(obs(success_seq=0, error_seq=0), 0).action == 'pain'
    e.update(obs(success_spell='pain', success_seq=1, error_seq=0), .2)
    assert e.update(obs(hp=.5, success_seq=1, error_seq=0), 1.5).action == 'heal'
    e.update(obs(hp=.5, success_seq=1, error='failed', error_seq=1), 1.6)
    assert e.confirmed_pain_until > 10
    assert e.last_pain != float('-inf')


def test_dispatch_clock_rebases_gcd_and_pain_wand_deadline():
    e = engine()
    assert e.update(obs(), 10.0).action == 'pain'
    e.note_action_sent('pain', 10.137)
    assert e.last_pain_press_at == pytest.approx(10.137)
    assert e.gcd_ready_at == pytest.approx(11.637)
    assert e.wand_start_at == pytest.approx(11.637)
    assert e.update(obs(hp=.5), 11.60).action is None
    assert e.update(obs(hp=.5), 11.637).action == 'heal'


def test_every_cast_is_gcd_limited_and_input_jitter_is_in_ms():
    for action in CAST_ACTIONS:
        e = engine()
        assert e._act(action, 'cast', 0).action == action
        assert e._act('heal', 'heal', .3).action is None
        assert e._act('heal', 'heal', 1.5).action == 'heal'
    rng = random.Random(1204)
    delays = [cast_reaction_delay_s(Config(), rng) for _ in range(25)]
    assert all(.045 <= delay <= .180 for delay in delays)
    assert len(set(delays)) > 20
    assert cast_reaction_delay_s(Config(cast_jitter_min_ms=0, cast_jitter_max_ms=0), rng) == 0


def test_config_migrates_and_preserves_custom_pain_threshold_and_jitter():
    default = Config.from_dict({'action_delay_s': 1.8})
    assert default.pain_min_target_hp == .35
    assert Config.from_dict({'pain_min_target_hp': .55}).pain_min_target_hp == .35
    assert Config.from_dict({'pain_min_target_hp': .40}).pain_min_target_hp == .35
    assert default.cast_jitter_min_ms == 45
    custom = Config.from_dict({'pain_min_target_hp': .62,
                               'cast_jitter_min_ms': 90, 'cast_jitter_max_ms': 220})
    assert custom.pain_min_target_hp == .62
    assert custom.cast_jitter_min_ms == 90 and custom.cast_jitter_max_ms == 220


def test_combat_progress_is_not_stopped_at_old_38_second_limit():
    e = PriestEngine(Config(use_pain=False, use_shield=False, main_damage='wand'))
    assert e.update(obs(target=1), 0).action == 'wand'
    for second, hp in [(10, .85), (20, .70), (30, .55), (37.8, .095)]:
        assert not e.update(obs(target=hp), second).stop
    r = e.update(obs(target=.084), 38.5)
    assert not r.stop, r.reason
    assert e.last_progress_at == pytest.approx(38.5)
    assert e.offensive_stall_s == pytest.approx(0.0)
    # Damage as late as 70s still means the enemy is alive and progressing.
    for second, hp in [(50, .065), (65, .042), (70, .031)]:
        assert not e.update(obs(target=hp), second).stop
