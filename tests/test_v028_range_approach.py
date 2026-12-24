"""Range-goal approach behavior and additive optical protocol, no live game IO."""
from dataclasses import replace
import numpy as np
import pytest
from PIL import Image
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.bridge import BridgeNotFound, decode_bridge
from test_v026_target_state import compact_target_panel, normal_target_panel


def make_engine(mode='mind_blast_wand', **config):
    return PriestEngine(Config(main_damage=mode, use_shield=False,
        use_pain=True, enable_movement=True, enable_vision_approach=True,
        **config))


def obs(x=.5, mb=False, pain=False, smite=False, shoot=False, **kwargs):
    return Observation(1,.95,1, target_exists=True, target_dead=False, target_seq=0,
         vision_target_x=x, vision_target_confidence=.99,
         mind_blast_range=mb, pain_range=pain, smite_range=smite,
         shoot_range=shoot, **kwargs)


def test_opener_out_of_range_approaches_beyond_legacy_pulse_cap_and_stops_at_range():
    engine = make_engine(approach_max_pulses=2)
    assert engine.update(obs(), 0).action is None
    for t in (0.4, 1.8, 3.2, 4.6, 6.0, 7.4, 8.8):
        result = engine.update(obs(), t)
        assert result.action == 'move_forward'
    assert engine.approach_pulses == 7
    assert engine.update(obs(mb=True), 10.2).action == 'mind_blast'
    assert engine.pending_movement is None
    assert engine.range_guided_approach is False


def test_right_of_screen_turns_right_before_approach():
    engine = make_engine()
    engine.update(obs(x=.82), 0)
    assert engine.update(obs(x=.82), .4).action == 'turn_right'
    assert engine.update(obs(x=.61), 1.0).action == 'turn_right'
    assert engine.update(obs(x=.52), 1.6).action == 'move_forward'
    assert engine.update(obs(x=.52, mb=True), 3.1).action == 'mind_blast'


def test_spell_range_already_reachable_no_move():
    engine = make_engine()
    assert engine.update(obs(mb=True), 0).action == 'mind_blast'
    assert engine.approach_pulses == 0


def test_no_marker_or_range_disappears_must_stop():
    e = make_engine()
    e.update(obs(), 0)
    a = e.update(obs(x=None), .4)
    assert not a.stop and a.action is None
    assert e.update(obs(x=None), 4.1).stop
    e = make_engine()
    e.update(obs(), 0)
    assert e.update(obs(), .4).action == 'move_forward'
    r = e.update(obs(mb=None), 1.5)
    assert r.stop and r.action is None


def test_los_or_obstacle_timeout_not_infinite_walking():
    e = make_engine(approach_timeout_s=2.0)
    e.update(obs(), 0)
    e.update(obs(), .4)
    e.update(obs(), 1.2)
    result = e.update(obs(), 2.1)
    assert result.stop and result.action is None
    assert 'timed out' in result.reason


def test_target_switch_cancels_guided_approach():
    e = make_engine()
    e.update(obs(),0)
    e.update(obs(),.4)
    changed = replace(obs(),target_seq=1,target_exists=False,target_hp=0)
    r=e.update(changed, 1.2)
    assert r.action not in ('move_forward','turn_right','turn_left')
    assert not e.range_guided_approach


@pytest.mark.parametrize('mode,field', [('smite','pain_range'),
                                        ('wand','pain_range'),
                                        ('mind_blast_wand','mind_blast_range')])
def test_range_checks_use_rotation_opener(mode,field):
    e=make_engine(mode=mode)
    o=obs(mb=True,pain=True,smite=True,shoot=True)
    o=replace(o,**{field:False})
    assert e.update(o,0).action is None
    assert e.pending_movement == 'vision_approach'


def stamp_range_panel(image, layout, values):
    panel_x,panel_y=(37,23)
    row=37 if layout=='compact' else 84
    for x, rgb in [(248,(209,102,255)),
                   (260,colors(values[0])),(272,colors(values[1])),
                   (284,colors(values[2])),(296,colors(values[3]))]:
        image[panel_y+row:panel_y+row+8,panel_x+x:panel_x+x+8]=rgb
    return image


def colors(value):
    return (77,77,77) if value is None else (0,255,0) if value else (255,0,0)


def test_compact_range_pixels_decoded_and_separate_from_target_state():
    image=stamp_range_panel(compact_target_panel(target=.54),'compact',(False,True,None,False))
    rd=decode_bridge(image).observation
    assert (rd.mind_blast_range,rd.pain_range,rd.smite_range,rd.shoot_range)==(False,True,None,False)
    assert rd.target_exists and rd.target_dead is False


def test_normal_range_pixels_decoded_with_wider_panel():
    # Old synthetic normal panel ends at x270. The new markers extend to 304;
    # place them on a larger, otherwise identical screenshot.
    image=normal_target_panel(target=.54)
    image=stamp_range_panel(image,'normal',(True,False,True,None))
    reading=decode_bridge(image)
    assert reading.layout=='normal'
    rd=reading.observation
    assert (rd.mind_blast_range,rd.pain_range,rd.smite_range,rd.shoot_range)==(True,False,True,None)


def test_legacy_compact_panel_does_not_fake_range():
    rd=decode_bridge(compact_target_panel()).observation
    assert rd.mind_blast_range is None
    assert rd.shoot_range is None


def test_corrupt_range_pixel_fails_closed():
    image=stamp_range_panel(compact_target_panel(),'compact',(False,True,None,False))
    image[23+37:23+45,37+272:37+280]=(110,200,180)
    with pytest.raises(BridgeNotFound):
        decode_bridge(image)


def test_smite_rotation_selects_smite_after_pain_already_present():
    e = make_engine(mode='smite')
    o = replace(obs(mb=True,pain=True,smite=False,shoot=True),pain_aura='present')
    assert e.update(o,0).action is None
    assert e.pending_movement == 'vision_approach'


def test_merged_pain_cutoff_changes_approach_spell_range_for_wand():
    # Pain below 35% is suppressed: range
    # guidance must test Shoot, not lead us toward Pain's range.
    e = make_engine(mode='wand')
    state = replace(obs(pain=False, shoot=True), target_hp=.34)
    assert e.update(state, 0).action == 'wand'
    assert e.pending_movement is None
    e = make_engine(mode='wand')
    state = replace(obs(pain=False, shoot=True), target_hp=.35)
    assert e.update(state, 0).action is None
    assert e.pending_movement == 'vision_approach'


def test_merged_cast_gcd_does_not_block_range_steering_movement():
    e = make_engine(mode='wand')
    e._act('pain', 'simulated cast', 0)
    # Movement remains permitted while GCD expires; no early spell press.
    assert e._act('turn_left', 'face target', .2).action == 'turn_left'
    assert e._act('heal', 'emergency heal', .3).action is None
    assert e._act('heal', 'emergency heal', 1.5).action == 'heal'
