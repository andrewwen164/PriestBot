"""Combat damage watchdog: progress-driven, cast-aware, bounded hard cap."""
import pytest

from priestbot.config import Config
from priestbot.engine import PriestEngine, Observation


def o(t=1.0, hp=1.0, mana=1.0, **kwargs):
    return Observation(hp, mana, t, casting=False, **kwargs)


def e(**kwargs):
    return PriestEngine(Config(main_damage='wand', use_pain=False, use_shield=False,
                               use_renew=False, **kwargs))


def test_still_damaging_at_38_5s_keeps_fighting():
    bot = e()
    assert bot.update(o(t=1.0), 0).action == 'wand'
    for t, enemy in [(10, .8), (20, .6), (30, .3), (37.8, .10)]:
        assert not bot.update(o(t=enemy), t).stop
    result = bot.update(o(t=.084), 38.5)
    assert not result.stop, result.reason
    assert bot.last_progress_at == pytest.approx(38.5)


def test_120s_emergency_cap_even_if_still_damaging():
    bot = e()
    assert bot.update(o(), 0).action == 'wand'
    for second, enemy in [(10,.9), (20,.8), (30,.7), (40,.6), (50,.5),
                          (60,.4), (70,.3), (80,.2), (90,.16), (100,.12),
                          (110,.09), (119.4,.05)]:
        assert not bot.update(o(t=enemy), second).stop
    result = bot.update(o(t=.04), 120.0)
    assert result.stop
    assert 'emergency cap' in result.reason
    assert '120.0s engaged' in result.reason
    assert '0.0s ago' in result.reason
    assert '4.0% HP' in result.reason


def test_no_damage_still_triggers_13s_stuck_protection():
    bot = e()
    assert bot.update(o(), 0).action == 'wand'
    assert not bot.update(o(), 12.9).stop
    result = bot.update(o(), 13.1)
    assert result.action == 'clear_target'
    assert '13.1s' in result.reason
    assert bot.target_since is None


def test_heal_cast_time_does_not_count_as_attack_stall():
    bot = e(stuck_timeout_s=5.0)
    assert bot.update(o(success_seq=0), 0).action == 'wand'
    assert bot.update(o(hp=.5, success_seq=0), 3).action == 'heal'
    assert bot.offensive_stall_s == pytest.approx(3.0)
    result = bot.update(Observation(.8, 1, 1, casting=True, success_seq=0), 6)
    assert not result.stop
    assert bot.offensive_stall_s == pytest.approx(3.0)
    # Successful Heal ends the pause. It does NOT reset 3s stalled attacking.
    assert not bot.update(o(hp=.8, success_seq=1, success_spell='heal'), 8).stop
    assert bot.offensive_stall_s == pytest.approx(3.0)
    result = bot.update(o(hp=.8, success_seq=1), 10.1)
    assert result.action == 'clear_target'
    assert '5.1s' in result.reason


def test_failed_heal_releases_pause_not_damage_watchdog():
    bot = e(stuck_timeout_s=5.0)
    assert bot.update(o(error_seq=0), 0).action == 'wand'
    assert bot.update(o(hp=.5, error_seq=0), 2).action == 'heal'
    result = bot.update(o(hp=.8, error_seq=1, error='failed'), 3)
    assert not result.stop
    assert not bot.heal_pending
    assert bot.offensive_stall_s == pytest.approx(2)
    result = bot.update(o(hp=.8, error_seq=1), 6.1)
    assert result.action == 'clear_target'


def test_repeated_heals_cannot_reset_preexisting_no_damage_time():
    bot = e(stuck_timeout_s=5.0, heal_cast_fallback_s=3.0)
    assert bot.update(o(success_seq=0), 0).action == 'wand'
    assert bot.update(o(hp=.5, success_seq=0), 3).action == 'heal'
    # Cast timed out (or just ended); re-healing cannot erase prior 3 seconds.
    bot.update(o(hp=.5, success_seq=0), 6.5)
    assert bot.offensive_stall_s == pytest.approx(3.5)
    # Let additional offensive seconds pass; should still reach 5 seconds.
    result = bot.update(o(hp=.8, success_seq=0), 11.1)
    assert result.action == 'clear_target'


def test_small_low_hp_damage_counts_as_real_progress():
    bot = e(stuck_timeout_s=6.0)
    assert bot.update(o(t=.08), 0).action == 'wand'
    bot.update(o(t=.073), 5.5)
    assert bot.last_progress_at == pytest.approx(5.5)
    assert bot.offensive_stall_s == 0
    result = bot.update(o(t=.066), 10.9)
    assert not result.stop
    assert bot.last_progress_at == pytest.approx(10.9)


def test_config_migrates_38s_default_but_keeps_custom_timeout():
    assert Config().target_timeout_s == 120
    assert Config.from_dict({'target_timeout_s': 38.0}).target_timeout_s == 120
    assert Config.from_dict({'target_timeout_s': 70.0}).target_timeout_s == 70
    assert Config.from_dict({'stuck_timeout_s': 19.0}).stuck_timeout_s == 19
