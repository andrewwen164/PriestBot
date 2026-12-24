"""v0.32.0: safe wand-to-Heal transition with game GCD and cast-start evidence."""
import numpy as np
import pytest

from priestbot.bridge import _gcd_state, _heal_cast_start, BridgeNotFound
from priestbot.config import Config
from priestbot.engine import PriestEngine, Observation
from priestbot.keybindings import validate_bindings


def eye(hp=1, *, gcd=None, casting=False, heal_casting=None, **kw):
    return Observation(hp=hp, mana=1, target_hp=1, casting=casting,
                       gcd_active=gcd, heal_casting=heal_casting, **kw)


def engine(**kw):
    return PriestEngine(Config(main_damage='wand', use_shield=False, use_pain=False,
                               stop_wand_before_heal=True, target_timeout_s=140,
                               stuck_timeout_s=50, **kw))


def test_wand_stop_before_heal_then_game_confirmed_gcd_ready():
    e=engine()
    assert e.update(eye(),0).action=='wand'
    stop=e.update(eye(.40,gcd=True,casting=True), .20)
    assert stop.action == 'stop_wand'
    assert not e.wand_active
    assert e.update(eye(.40,gcd=True,casting=False), .50).action is None
    assert e.update(eye(.40,gcd=True,casting=False), 1.55).action is None
    assert e.update(eye(.40,gcd=False),1.60).action is None
    heal=e.update(eye(.40,gcd=False),1.90)
    assert heal.action=='heal'
    assert e.heal_pending


def test_wand_gcd_can_report_busy_after_estimated_lock_expires():
    e=PriestEngine(Config(
        main_damage='wand', use_shield=False, use_pain=False))
    assert e.update(eye(),0).action=='wand'
    assert e.update(eye(.40,gcd=True), 2.0).action is None
    assert 'game-confirmed global cooldown' in e.update(eye(.40,gcd=True), 2.3).reason
    assert e.update(eye(.40,gcd=False),2.6).action=='heal'


def test_unreadable_gcd_retains_estimated_fallback():
    e=PriestEngine(Config(main_damage='wand',use_shield=False,use_pain=False))
    assert e.update(eye(),0).action=='wand'
    assert e.update(eye(.40,gcd=None),1.49).action is None
    assert e.update(eye(.40,gcd=None),1.7).action=='heal'


def test_heal_specific_start_prevents_short_false_retry():
    e=PriestEngine(Config(main_damage='wand',use_shield=False,use_pain=False))
    assert e.update(eye(.45,gcd=False,heal_casting=False),0).action=='heal'
    assert e.update(eye(.45,gcd=True,casting=True,heal_casting=True),.45).action is None
    assert e.heal_cast_started
    assert e.update(eye(.45,gcd=False,casting=False,heal_casting=False),1.7).action is None
    assert e.heal_pending  # once started, still wait for completion/failure


def test_undelivered_heal_retries_after_gcd_without_6s_false_watchdog():
    e=PriestEngine(Config(main_damage='wand',use_shield=False,use_pain=False))
    assert e.update(eye(.45,gcd=False,heal_casting=False),0).action=='heal'
    assert e.update(eye(.45,gcd=True,heal_casting=False),.5).action is None
    assert e.update(eye(.45,gcd=False,heal_casting=False),1.30).action is None
    assert not e.heal_pending
    assert e.ready_at < 6.5
    assert e.update(eye(.45,gcd=False,heal_casting=False),1.94).action is None
    assert e.update(eye(.45,gcd=False,heal_casting=False),1.96).action=='heal'


def test_unknown_specific_cast_signal_preserves_legacy_cast_watchdog():
    e=PriestEngine(Config(main_damage='wand',use_shield=False,use_pain=False))
    assert e.update(eye(.45,gcd=None,heal_casting=None),0).action=='heal'
    assert e.update(eye(.45,gcd=None,heal_casting=None),2.0).action is None
    assert e.heal_pending
    assert e.ready_at >= 6.5


def test_stop_wand_does_not_cancel_successfully_started_heal():
    e=engine()
    e.update(eye(),0)
    assert e.update(eye(.4,gcd=True),.2).action=='stop_wand'
    assert e.update(eye(.4,gcd=False),1.6).action is None
    assert e.update(eye(.4,gcd=False),1.9).action=='heal'
    r=e.update(eye(.4,gcd=True,casting=True,heal_casting=True),2.3)
    assert r.action is None
    assert e.heal_pending
    assert not e.wand_active


def test_stop_wand_opt_in_and_key_binding_migration():
    cfg=Config.from_dict({'keys':{'heal':'shift+e','food':'shift+6'}})
    assert cfg.keys['heal']=='shift+e'
    assert cfg.keys['food']=='shift+6'
    assert cfg.keys['stop_wand'] != cfg.keys['food']
    assert not cfg.stop_wand_before_heal
    validate_bindings(cfg.keys)


def sheet(*, marker=True, value=(0,255,0), start=False):
    a=np.zeros((120,550,3),dtype=np.uint8)
    if marker:
        x=496 if start else 468
        col=(38,204,242) if start else (140,64,242)
        a[84:92,x:x+8]=col
        x2=508 if start else 480
        a[84:94,x2:x2+10]=value
    return a


@pytest.mark.parametrize('value,result', [((0,255,0), True),((255,0,0),False),((77,77,77),None)])
def test_gcd_optical_tri_state(value,result):
    assert _gcd_state(sheet(value=value),0,0,1,84) is result
    assert _gcd_state(sheet(marker=False),0,0,1,84) is None


@pytest.mark.parametrize('value,result', [((0,255,0), True),((255,0,0),False),((77,77,77),'unknown')])
def test_specific_heal_start_optical_tri_state(value,result):
    assert _heal_cast_start(sheet(value=value,start=True),0,0,1,84) == result
    assert _heal_cast_start(sheet(marker=False,start=True),0,0,1,84) is None


def test_corrupt_marked_gcd_tile_rejected():
    with pytest.raises(BridgeNotFound):
        _gcd_state(sheet(value=(20,40,220)),0,0,1,84)
