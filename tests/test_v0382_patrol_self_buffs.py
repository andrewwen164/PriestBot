"""v0.38.2: opted-in self buffs cannot be starved by patrol or repeated Tab scans."""
from priestbot.config import Config
from priestbot.engine import PriestEngine, Observation, Decision


def obs(*, fortitude='absent', inner_fire='absent', **kw):
    return Observation(1.0, 1.0, 0.0, target_exists=False,
                       fortitude_aura=fortitude, inner_fire_aura=inner_fire,
                       **kw)


def test_missing_buffs_run_before_continuous_patrol(monkeypatch):
    cfg = Config(enable_patrol=True, use_shield=False, use_fortitude=True,
                 use_inner_fire=True, enable_drink=False)
    engine = PriestEngine(cfg)
    engine.patrol_active = True
    monkeypatch.setattr(engine, '_patrol_or_stationary_search',
                        lambda o, t: Decision('move_forward', 'PATROL'))
    assert engine.update(obs(), 0).action == 'fortitude'
    assert engine.update(obs(fortitude='present'), 2).action == 'inner_fire'
    assert engine.update(obs(fortitude='present', inner_fire='present'), 4).action == 'move_forward'


def test_buff_refresh_after_tab_misses_and_scan(monkeypatch):
    cfg = Config(enable_patrol=True, use_fortitude=True, use_inner_fire=True,
                 use_shield=False)
    engine = PriestEngine(cfg)
    engine.patrol_active = True
    engine.no_target_attempts = 9
    monkeypatch.setattr(engine, '_patrol_or_stationary_search',
                        lambda o, t: Decision('move_forward', 'PATROL'))
    assert engine.update(obs(), 0).action == 'fortitude'
    assert engine.update(obs(fortitude='present'), 2).action == 'inner_fire'
    assert engine.update(obs(fortitude='present', inner_fire='present'), 4).action == 'move_forward'


def test_absent_aura_retry_is_bounded_during_long_patrol(monkeypatch):
    cfg = Config(enable_patrol=True, use_fortitude=True, use_inner_fire=False,
                 use_shield=False)
    engine = PriestEngine(cfg)
    engine.patrol_active = True
    monkeypatch.setattr(engine, '_patrol_or_stationary_search',
                        lambda o, t: Decision('move_forward', 'PATROL'))
    assert engine.update(obs(), 0).action == 'fortitude'
    assert engine.update(obs(), 5).action == 'move_forward'
    assert engine.update(obs(), 19.9).action == 'move_forward'
    assert engine.update(obs(), 20).action == 'fortitude'
    assert engine.update(obs(), 21).action != 'fortitude'


def test_never_buff_during_cast_or_combat_or_with_very_low_mana(monkeypatch):
    cfg = Config(enable_patrol=True, use_fortitude=True, use_inner_fire=True,
                 use_shield=False)
    engine = PriestEngine(cfg)
    engine.patrol_active = True
    monkeypatch.setattr(engine, '_patrol_or_stationary_search',
                        lambda o, t: Decision('move_forward', 'PATROL'))
    assert engine.update(obs(casting=True), 0).action != 'fortitude'
    assert engine.update(obs(player_in_combat=True), 2).action != 'fortitude'
    assert engine.update(obs(mobs_attacking=1), 4).action != 'fortitude'
    low = Observation(1., .35, 0., target_exists=False,
                      fortitude_aura='absent', inner_fire_aura='absent')
    assert engine.update(low, 6).action != 'fortitude'
    assert engine.update(obs(), 8).action == 'fortitude'


def test_opt_in_is_preserved_and_present_buffs_are_not_recast(monkeypatch):
    cfg = Config(enable_patrol=True, use_shield=False)
    engine = PriestEngine(cfg)
    engine.patrol_active = True
    monkeypatch.setattr(engine, '_patrol_or_stationary_search',
                        lambda o, t: Decision('move_forward', 'PATROL'))
    assert engine.update(obs(), 0).action == 'move_forward'
    engine.cfg.use_fortitude = engine.cfg.use_inner_fire = True
    assert engine.update(obs(fortitude='present', inner_fire='present'), 2).action == 'move_forward'


def test_buffs_wait_for_gcd_without_consuming_retry_budget(monkeypatch):
    cfg = Config(enable_patrol=True, use_shield=False, use_fortitude=True,
                 use_inner_fire=False)
    engine = PriestEngine(cfg)
    engine.patrol_active = True
    monkeypatch.setattr(engine, '_patrol_or_stationary_search',
                        lambda o, t: Decision('move_forward', 'PATROL'))
    answer = engine.update(obs(gcd_active=True), 0)
    assert answer.action is None
    assert 'cooldown' in answer.reason
    assert engine.update(obs(gcd_active=False), 2).action == 'fortitude'
