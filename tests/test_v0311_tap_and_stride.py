"""v0.31.1: visually observed opt-in claim avoidance and longer W holds.

No WoW client interaction. Real Lua API output still requires supervised validation.
"""
from dataclasses import replace
import numpy as np
import pytest
from priestbot.bridge import decode_bridge, BridgeNotFound
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from test_v031_camera_mobs import draw_counts


def selected(*, tap=False, x=.5, mb=True, hp=1.0):
    return Observation(hp=1.0, mana=1.0, target_hp=hp,
                       target_exists=True, target_dead=False, target_seq=0,
                       vision_target_x=x, vision_target_confidence=.99,
                       mind_blast_range=mb, tap_denied=tap)


def engine(**kwargs):
    return PriestEngine(Config(main_damage='mind_blast_wand',
        use_pain=True, use_shield=False,
        enable_movement=True, enable_vision_approach=True,
        skip_tapped_targets=True, **kwargs))


def test_opt_in_default_preserves_old_addon_and_custom_config():
    assert Config().skip_tapped_targets is False
    assert Config.from_dict({'skip_tapped_targets':True}).skip_tapped_targets is True
    assert Config().target_timeout_s == 120
    assert Config.from_dict({'target_timeout_s':38.0}).target_timeout_s == 120


def test_claimed_target_skipped_before_attack_or_approach():
    bot = engine()
    r=bot.update(selected(tap=True,mb=False),0)
    assert r.action=='clear_target'
    assert 'tagged' in r.reason.lower()
    assert bot.approach_pulses==0
    assert bot.mb_attempts==0


def test_eligible_target_can_be_attacked():
    bot=engine()
    assert bot.update(selected(tap=False,mb=True),0).action=='mind_blast'


def test_unreadable_claim_never_attacked_and_stops_with_diagnostic():
    bot=engine(tap_unknown_grace_s=1.5)
    assert bot.update(selected(tap=None),0).action is None
    assert bot.update(selected(tap=None),.8).action is None
    r=bot.update(selected(tap=None),1.7)
    assert r.stop and r.action is None and 'unreadable' in r.reason
    assert bot.mb_attempts==0


def test_long_forward_hold_when_range_out_then_attack_in_range():
    bot=engine(approach_long_step_s=1.15)
    assert bot.update(selected(mb=False),0).action is None
    r=bot.update(selected(mb=False),.4)
    assert r.action=='move_forward'
    assert r.duration_s==pytest.approx(1.15)
    assert bot.update(selected(mb=True),1.0).action is None
    assert bot.update(selected(mb=True),1.8).action=='mind_blast'


def test_old_style_error_without_range_signal_stays_short():
    bot=engine()
    o=selected(mb=None,tap=False)
    # No readable opener range => no range-guided long pulse.
    assert bot.update(replace(o,error_seq=0),0).action=='mind_blast'
    assert bot.update(replace(o,error='range',error_seq=1),.5).action is None
    r=bot.update(replace(o,error='range',error_seq=1),2.2)
    assert r.action=='move_forward' and r.duration_s==pytest.approx(.45)


@pytest.mark.parametrize('state,color',[(True,(0,255,0)),(False,(255,0,0)),(None,(77,77,77))])
@pytest.mark.parametrize('compact',[False,True])
def test_optical_tap_decoding_and_backward_compat(state,color,compact):
    a=draw_counts((3,2,1,1),compact=compact)
    x=37;y=23+(37 if compact else 84)
    assert decode_bridge(a).observation.tap_denied is None
    a[y:y+8,x+400:x+408]=(38,217,230)
    a[y:y+10,x+412:x+422]=color
    assert decode_bridge(a).observation.tap_denied is state


def test_bad_tap_color_rejected():
    a=draw_counts((3,2,1,1))
    a[107:115,437:445]=(38,217,230)
    a[107:117,449:459]=(240,100,240)
    with pytest.raises(BridgeNotFound,match='tap'):
        decode_bridge(a)
