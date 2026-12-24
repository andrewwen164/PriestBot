"""Loot-filter safety faults must never be converted into targeting inputs."""

import pytest

from priestbot.config import Config
from priestbot.engine import Decision, Observation, PriestEngine
from priestbot.recovery import RecoveryCoordinator


@pytest.mark.parametrize('reason', [
    'LOOT FILTER STOPPED: addon rules mismatch, blocked, or WoW Auto Loot ON.',
    'LOOT FILTER STOPPED: loot window remained open; selected item may be blocked',
])
def test_loot_filter_fault_pauses_without_target_or_heal_spam(reason):
    cfg = Config()
    cfg.use_heal = True
    engine = PriestEngine(cfg)
    coord = RecoveryCoordinator()
    obs = Observation(.30, .95, .60, target_exists=True, target_dead=False)
    engine.target_since = 2.0

    for i in range(12):
        decision, changed = coord.resolve(Decision(None, reason, stop=True),
                                          engine, obs, 10.0 + 2*i)
        assert decision.action is None
        assert decision.stop is False
        assert decision.reason.startswith('PAUSED: LOOT FILTER STOPPED:')
        assert changed is (i == 0)
        assert engine.target_since == 2.0
        assert not coord.skip_times

    # Once live rules match, the coordinator forwards normal engine decisions.
    resumed, changed = coord.resolve(Decision('wand', 'Wanding'), engine,
                                    obs, 40.0)
    assert changed is True
    assert resumed.action == 'wand'
