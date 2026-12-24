"""Full wand-to-Shield-to-Heal behavior and transparent non-Shield fallbacks.

The customer log showed stop_wand followed directly by Heal at 43% HP and
99% mana. Verify the correct priority when shield is eligible, and explicit
logged reasons when it is not. No guessed cause from generic 'failed' events.
"""
from priestbot.config import Config
from priestbot.engine import PriestEngine, Observation


def obs(hp=.43, mana=.99, **kwargs):
    return Observation(hp=hp, mana=mana,
                       **({'target_hp': 1., 'shield_aura':'absent'} | kwargs))


def engine(**kw):
    opts = dict(use_shield=True, use_heal=True, main_damage='wand',
                use_pain=False, stop_wand_before_heal=True)
    opts.update(kw)
    return PriestEngine(Config(**opts))


def test_wand_stop_gcd_shield_then_heal_at_43_percent():
    e=engine()
    assert e.update(obs(hp=.9, shield_aura='present'),0).action=='wand'
    assert e.update(obs(gcd_active=True),.20).action=='stop_wand'
    assert e.update(obs(gcd_active=True),1.6).action is None
    assert e.update(obs(gcd_active=False),1.9).action=='shield'
    d=e.update(obs(shield_aura='present', gcd_active=False),3.7)
    assert d.action=='heal'
    assert 'Shield skipped: aura confirmed present' in d.reason


def test_shield_disabled_is_explicit_in_heal_action_reason():
    e=engine(use_shield=False)
    assert e.update(obs(),0).action == 'heal'
    e=engine(use_shield=False)
    d=e.update(obs(),0)
    assert 'Shield skipped: disabled in Farm settings' in d.reason


def test_recent_confirmed_shield_lockout_explained():
    e=engine()
    e.last_shield_confirmed_at=90
    d=e.update(obs(),100)
    assert d.action=='heal'
    assert 'likely Weakened Soul' in d.reason


def test_rejected_shield_does_not_loop_before_heal():
    e=engine()
    assert e.update(obs(error_seq=0),0).action=='shield'
    d=e.update(obs(error_seq=1,error='failed',gcd_active=False),1.8)
    assert d.action=='shield'  # first failed; bounded GCD-safe retry
    d=e.update(obs(error_seq=2,error='failed',gcd_active=False),3.6)
    assert d.action=='heal'
    assert 'already attempted' in d.reason and 'not guaranteed' in d.reason


def test_recent_unconfirmed_shield_press_gets_emergency_retry():
    e=engine()
    e.last_shield=90
    d=e.update(obs(shield_aura='unknown'),92)
    assert d.action=='shield'
    assert 'before casted Heal' in d.reason


def test_shield_estimate_and_heal_reserve_are_not_silent():
    assert engine().update(obs(shield_aura='estimated'),0).action == 'shield'
    assert 'mana reserve' in engine().update(obs(mana=.40),0).reason


def test_shield_priority_between_fights_with_and_without_movement():
    e=engine()
    no_target=obs(target_exists=False,target_hp=0,player_in_combat=False)
    assert e.update(no_target,0).action=='shield'
    r=e.update(no_target,1.8)
    assert r.action=='shield'
    r=e.update(no_target,3.6)
    assert r.action=='heal'
    assert 'already attempted' in r.reason


def test_resume_patrol_rechecks_nearest_waypoint_after_target_acquisition():
    from test_v033_patrol import engine_cfg, obs as pobs, square_route
    from priestbot.patrol import PatrolNavigator
    e=PriestEngine(engine_cfg())
    e.patrol_nav=PatrolNavigator(square_route())
    e.patrol_active=True
    e.patrol_nav.index=2
    # Acquiring a mob abandons previous patrol navigation state.
    e.update(pobs(target_hp=1., target_exists=True, tap_denied=False),10)
    assert e.patrol_nav is None and e.patrol_active is False
    # A fight far from the walked route must not trigger an unknown shortcut.
    e.patrol_active=True
    step=e.update(pobs(player_world_x=17, player_world_y=12,
                       target_hp=0., target_exists=False),100)
    assert step.action is None and 'PAUSED' in step.reason
