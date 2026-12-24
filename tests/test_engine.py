from priestbot.engine import PriestEngine,Observation
from priestbot.config import Config


def test_combat_rotation_and_kill():
    c=Config(main_damage="wand", use_shield=True)
    e=PriestEngine(c)
    assert e.update(Observation(1,.95,0),0).action=="shield"  # new pre-pull policy
    assert e.update(Observation(1,.95,1),2).action=="pain"
    assert e.update(Observation(1,.80,1),4).action=="wand"
    assert e.update(Observation(1,.70,.95),6).action is None
    assert e.update(Observation(1,.70,.8),8).action is None
    # Proactive Shield at t0 was never confirmed; emergency Shield must be
    # reattempted before the vulnerable casted Heal, even within 19 seconds.
    assert e.update(Observation(.4,.70,.65),10).action=="shield"
    assert e.update(Observation(.4,.70,.65,shield_aura='present'),12).action=="heal"
    assert e.update(Observation(.8,.60,.55),14).action is None
    assert e.update(Observation(.8,.60,.55),15.3).action is None  # pushback guard
    assert e.update(Observation(.8,.60,.55),18.6).action=="pain"
    assert e.update(Observation(.8,.60,0,target_dead=True),20.5).action=="next_target"


def test_low_mana_rests_without_drinking():
    e=PriestEngine(Config())
    r=e.update(Observation(.9,.17,0),0)
    assert not r.stop and r.action is None and "mana" in r.reason.lower()


def test_drinking_enabled():
    c=Config(enable_drink=True)
    e=PriestEngine(c)
    assert e.update(Observation(1,.18,0),0).action=="drink"
    assert e.update(Observation(1,.60,0),2).action is None
    assert e.update(Observation(1,.80,0),26).action=="next_target"


def test_health_emergency():
    e=PriestEngine(Config())
    assert e.update(Observation(.1,.05,0),0).stop


def test_stuck_target_skips():
    c=Config(stuck_timeout_s=9, main_damage="wand", use_shield=True)
    e=PriestEngine(c)
    assert e.update(Observation(1,1,1),0).action=="shield"
    assert e.update(Observation(1,.9,1),2).action=="pain"
    assert e.update(Observation(1,.8,1),4).action=="wand"
    assert e.update(Observation(1,.8,1),11).action=="clear_target"


def test_shield_recast_interval():
    e=PriestEngine(Config(main_damage="wand", use_shield=True))
    e.update(Observation(1,1,1),0)
    e.update(Observation(1,.9,.95),2)
    e.update(Observation(1,.8,.90),4)
    # After shield 19s, should refresh; target HP progresses.
    assert e.update(Observation(.8,.6,.70),20).action=="shield"


def test_wait_for_respawns_and_retry():
    c=Config(max_failed_targets=2, respawn_wait_s=20, max_no_target_s=300)
    e=PriestEngine(c)
    assert e.update(Observation(1,1,0),0).action=="next_target"
    assert e.update(Observation(1,1,0),2).action=="next_target"
    assert e.update(Observation(1,1,0),4).action is None
    assert e.update(Observation(1,1,0),20).action is None
    assert e.update(Observation(1,1,0),25).action=="next_target"
    assert e.update(Observation(1,1,0),301).stop
