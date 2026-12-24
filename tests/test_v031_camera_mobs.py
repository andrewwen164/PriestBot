"""v0.31 camera freelook scan, body alignment and optional read-only mob telemetry."""
import sys
import types
from dataclasses import replace

import numpy as np
import pytest
from PIL import Image

from priestbot.bridge import BridgeNotFound, decode_bridge
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot import input_control
from test_v026_target_state import normal_target_panel, compact_target_panel


def cfg(**overrides):
    config = Config(enable_movement=True, enable_vision_approach=True,
                    enable_sector_search=True, camera_search_enabled=True,
                    main_damage='mind_blast_wand', use_pain=False,
                    use_shield=False, action_delay_s=.1,
                    search_sweep_turns=3, max_cast_per_minute=2)
    for k,v in overrides.items():
        setattr(config,k,v)
    return config


def empty():
    return Observation(1,1,0,target_exists=False,target_dead=None,target_seq=0)


def selected(**extra):
    return replace(Observation(1,1,1,target_exists=True,target_dead=False,
                               target_seq=1,mind_blast_range=True,
                               vision_target_x=.5,vision_target_confidence=.99),**extra)


def test_camera_only_search_does_not_turn_character_or_walk():
    e=PriestEngine(cfg())
    assert e.update(empty(),0).action=='next_target'
    assert e.update(empty(),.3).action=='next_target'
    assert e.update(empty(),.6).action=='camera_pan_right'
    assert e.camera_survey_needs_alignment
    assert e.update(empty(),1.0).action=='next_target'
    assert e.update(empty(),1.4).action=='camera_pan_right'
    assert e.update(empty(),1.8).action=='next_target'
    assert e.update(empty(),2.2).action=='camera_pan_right'
    assert e.update(empty(),2.6).action=='next_target'
    result=e.update(empty(),3.0)
    assert result.action is None and 'scan' in result.reason.lower()
    assert not e.action_times


def test_target_acquired_from_freelook_aligns_before_cast():
    e=PriestEngine(cfg())
    e.update(empty(),0);e.update(empty(),.3)
    assert e.update(empty(),.6).action=='camera_pan_right'
    assert e.update(empty(),1.0).action=='next_target'
    aligned=e.update(selected(),1.5)
    assert aligned.action=='align_body_to_camera'
    assert not e.camera_survey_needs_alignment
    assert e.update(selected(),1.7).action=='mind_blast'
    assert not e.search_sweep_active


def test_camera_panning_does_not_trigger_when_target_already_selected():
    e=PriestEngine(cfg())
    assert e.update(selected(),0).action=='mind_blast'
    assert not e.camera_survey_needs_alignment


def test_legacy_character_survey_is_still_selectable():
    e=PriestEngine(cfg(camera_search_enabled=False))
    e.update(empty(),0);e.update(empty(),.3)
    action=e.update(empty(),.6)
    assert action.action=='turn_right' and action.duration_s >= .08
    assert not e.camera_survey_needs_alignment


def test_camera_sweep_not_available_in_background():
    e=PriestEngine(cfg(input_mode='background'))
    e.update(empty(),0);e.update(empty(),.3)
    assert e.update(empty(),.6).action != 'camera_pan_right'


def test_older_user_config_can_opt_into_camera_sweep():
    c=Config.from_dict({'enable_sector_search':True,'enable_movement':True,
                        'enable_vision_approach':True})
    assert c.camera_search_enabled is True
    assert c.camera_search_pixels==150
    assert Config.from_dict({'enable_sector_search':True, 'camera_search_enabled':False}).camera_search_enabled is False
    assert not Config().enable_sector_search


def fake_mouse(monkeypatch, *, fail=False):
    calls=[]
    def down(**kw): calls.append(('down',kw['button']))
    def up(**kw): calls.append(('up',kw['button']))
    def move(x,y,**kw):
        calls.append(('move',x,y,kw))
        if fail: raise RuntimeError('Injected mouse failure')
    monkeypatch.setitem(sys.modules,'pydirectinput',types.SimpleNamespace(mouseDown=down,mouseUp=up,moveRel=move))
    monkeypatch.setattr(input_control,'game_has_focus',lambda allowed: True)
    monkeypatch.setattr(input_control.time if hasattr(input_control,'time') else __import__('time'), 'sleep',lambda _:None)
    return calls


def test_left_mouse_camera_drag_guarantees_release(monkeypatch):
    calls=fake_mouse(monkeypatch)
    input_control.drag_game_camera(['wow.exe'],pixels=111)
    assert [x[:2] for x in calls]==[('down','left'),('move',111),('up','left')]
    assert calls[1][3]['relative'] is True


def test_camera_drag_failure_still_releases(monkeypatch):
    calls=fake_mouse(monkeypatch,fail=True)
    with pytest.raises(RuntimeError,match='Injected'):
        input_control.drag_game_camera(['wow.exe'])
    assert calls[-1]==('up','left')


def test_camera_drag_cancel_after_mouse_down_releases(monkeypatch):
    calls=fake_mouse(monkeypatch)
    with pytest.raises(RuntimeError,match='cancelled'):
        input_control.drag_game_camera(['wow.exe'],cancelled=lambda:bool(calls))
    assert calls==[('down','left'),('up','left')]


def test_right_mouse_align_guarantees_release(monkeypatch):
    calls=fake_mouse(monkeypatch)
    input_control.align_game_character_to_camera(['wow.exe'])
    assert calls[0]==('down','right')
    assert calls[-1]==('up','right')
    assert calls[1][1:3]==(1,0)


def test_mouse_action_rejects_lost_focus_and_excess_pixels(monkeypatch):
    calls=fake_mouse(monkeypatch)
    monkeypatch.setattr(input_control,'game_has_focus',lambda _:False)
    with pytest.raises(RuntimeError,match='focus'):
        input_control.drag_game_camera(['wow.exe'])
    with pytest.raises(ValueError,match='20-240'):
        input_control.drag_game_camera(['wow.exe'], pixels=3000)
    assert calls==[]


def draw_counts(values, *, compact=False, scale=1):
    original=(compact_target_panel(.5,True,False) if compact
              else normal_target_panel(.5,True,False))
    # Increase view width without changing the old bar geometry.
    image=np.full((max(200,original.shape[0]),780,3),(20,40,60),dtype=np.uint8)
    image[:original.shape[0],:original.shape[1]]=original
    y=23+(37 if compact else 84)
    x=37
    image[y:y+8,x+316:x+324]=(0,217,166)
    for n,px in zip(values,(332,348,364,380)):
        rgb=(95,95,95) if n is None else (24+min(n,15)*14,200,64)
        image[y:y+10,x+px:x+px+10]=rgb
    if scale != 1:
        # Whole screenshot resize simulates fractional WoW UI scaling.
        image=np.asarray(Image.fromarray(image).resize(
            (round(image.shape[1]*scale), round(image.shape[0]*scale)),Image.Resampling.NEAREST))
    return image


@pytest.mark.parametrize('compact',[False,True])
@pytest.mark.parametrize('scale',[1,1.25,1.5])
def test_mob_telemetry_decodes_all_four_counts(compact,scale):
    o=decode_bridge(draw_counts((5,4,2,1),compact=compact,scale=scale)).observation
    assert (o.mobs_visible,o.mobs_engaged,o.mobs_attacking,o.mobs_near8)==(5,4,2,1)
    assert o.target_exists is True


def test_unknown_mob_counts_do_not_turn_into_zero():
    o=decode_bridge(draw_counts((4,None,None,None))).observation
    assert o.mobs_visible==4
    assert o.mobs_engaged is None and o.mobs_attacking is None and o.mobs_near8 is None


def test_counts_saturate_at_fifteen():
    o=decode_bridge(draw_counts((15,15,15,15))).observation
    assert o.mobs_visible==15 and o.mobs_near8==15


def test_old_addon_without_new_sidecar_reports_unknown():
    o=decode_bridge(normal_target_panel(.5,True,False)).observation
    assert o.mobs_visible is None and o.mobs_near8 is None


def test_impossible_subsets_fail_closed():
    with pytest.raises(BridgeNotFound,match='Contradictory'):
        decode_bridge(draw_counts((1,2,1,0)))


def test_corrupted_sidecar_fails_closed():
    a=draw_counts((3,2,1,1))
    a[23+84:23+94,37+348:37+358]=(230,100,240)
    with pytest.raises(BridgeNotFound,match='mob-count'):
        decode_bridge(a)


def test_new_mob_fields_are_read_only_and_do_not_cast_fear():
    e=PriestEngine(cfg())
    a=e.update(selected(mobs_visible=4,mobs_engaged=4,mobs_attacking=3,
                        mobs_near8=3,target_attacking=True),0)
    assert a.action=='wand'  # multi-aggro avoids casted MB and retains wand
    assert not hasattr(e.cfg,'psychic_scream_auto')
