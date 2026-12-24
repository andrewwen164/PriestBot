"""v0.38.1: actual failure signals, not just explicit resists, retry Pain safely."""
from priestbot.config import Config
from priestbot.engine import PriestEngine, Observation


def observation(*, hp=1., mana=1., target=.9, error=None, error_seq=0,
                success_spell=None, success_seq=0, aura='estimated', target_seq=0):
    return Observation(hp=hp, mana=mana, target_hp=target, casting=False,
                       error=error, error_seq=error_seq,
                       success_spell=success_spell, success_seq=success_seq,
                       pain_aura=aura, target_seq=target_seq,
                       target_exists=True, target_dead=False)


def engine():
    return PriestEngine(Config(main_damage='wand', use_shield=False,
                               action_delay_s=1.7, stuck_timeout_s=100,
                               target_timeout_s=100))


def test_success_strip_followed_by_generic_failure_queues_recast_instead_of_wand():
    e = engine()
    assert e.update(observation(aura='unknown'), 0).action == 'pain'
    # The client reports cast accepted, but this is NOT an applied DoT.
    e.update(observation(success_spell='pain', success_seq=1), .2)
    assert e.confirmed_pain_until > 10
    d = e.update(observation(error='failed', error_seq=1, success_seq=1), 1.1)
    assert d.action is None and e.pain_retry_pending
    assert e.confirmed_pain_until == float('-inf')
    assert e.update(observation(error_seq=1, success_seq=1), 1.49).action is None
    d = e.update(observation(error_seq=1, success_seq=1), 1.5)
    assert d.action == 'pain' and 'unconfirmed failed cast' in d.reason
    assert 'retry 1/2' in d.reason
    assert e.update(observation(error_seq=1), 1.8).action is None  # GCD


def test_two_generic_failures_are_bounded_then_wand_and_no_infinite_dot_spam():
    e = engine()
    assert e.update(observation(aura='unknown'), 0).action == 'pain'
    e.update(observation(error='failed', error_seq=1), .2)
    assert e.update(observation(error_seq=1), 1.5).action == 'pain'
    e.update(observation(error='failed', error_seq=2), 1.7)
    assert e.update(observation(error_seq=2), 3.).action == 'pain'
    e.update(observation(error='failed', error_seq=3), 3.2)
    assert e.pain_suppressed_for_target
    assert not e.pain_retry_pending
    assert e.update(observation(error_seq=3), 4.5).action == 'wand'
    assert e.update(observation(error_seq=3), 8.).action is None


def test_two_errors_after_one_pain_press_consume_only_one_retry():
    e = engine()
    e.update(observation(aura='unknown'), 0)
    e.update(observation(error='pain_resist', error_seq=1), .25)
    e.update(observation(error='failed', error_seq=2), .5)
    assert e.pain_resist_retries == 1
    assert e.update(observation(error_seq=2), 1.5).action == 'pain'


def test_confirmed_actual_debuff_blocks_retry_despite_generic_failure():
    e = engine()
    e.update(observation(aura='unknown'), 0)
    e.update(observation(error='failed', error_seq=1, aura='present'), .5)
    assert not e.pain_retry_pending
    assert e.update(observation(error_seq=1, aura='present'), 1.5).action == 'wand'


def test_failure_after_window_is_not_misclassified_as_recent_pain():
    e = engine()
    e.update(observation(aura='unknown'), 0)
    result = e.update(observation(error='failed', error_seq=1), 2.5)
    assert not e.pain_retry_pending
    assert result.action == 'wand'
    assert e.update(observation(error_seq=1), 3).action is None


def test_retry_guard_honors_target_hp_and_mana():
    for target, mana in ((.34, 1.), (.9, .20)):
        e = engine()
        e.update(observation(aura='unknown'), 0)
        e.update(observation(error='failed', error_seq=1), .2)
        assert e.update(observation(error_seq=1, target=target, mana=mana), 1.5).action == 'wand'
        assert not e.pain_retry_pending


def test_new_target_resets_retry_suppression_after_limit():
    e = engine()
    e.update(observation(aura='unknown'), 0)
    e.update(observation(error='failed', error_seq=1), .2)
    e.update(observation(error_seq=1), 1.5)
    e.update(observation(error='failed', error_seq=2), 1.6)
    e.update(observation(error_seq=2), 3.)
    e.update(observation(error='failed', error_seq=3), 3.1)
    assert e.pain_suppressed_for_target
    e.update(observation(target_seq=1, aura='unknown', error_seq=3), 4.6)
    assert not e.pain_suppressed_for_target and e.pain_resist_retries == 0
