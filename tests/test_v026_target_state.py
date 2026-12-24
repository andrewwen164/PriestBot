"""v0.26 full target-state protocol and combat regression tests.

Images simulate native StatusBars (possibly rounded to zero), optical existence/
death/unknown pixels and the exact compact/normal geometry. No game client IO.
"""
import numpy as np
import pytest
from PIL import Image

from priestbot.bridge import BridgeNotFound, decode_bridge
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from test_v024_compact_telemetry import compact_panel

MARKER = (0, 153, 255)
YES = (0, 255, 0)
NO = (255, 0, 0)
UNKNOWN = (77, 77, 77)


def _flags(exists, dead):
    def color(flag):
        return UNKNOWN if flag is None else YES if flag else NO
    return color(exists), color(dead)


def compact_target_panel(target=0, exists=True, dead=False, scale=1.0,
                         resample=Image.Resampling.NEAREST):
    """Draw the addon pixels before scaling, preserving the semantic sidecar."""
    base = compact_panel(target=target, scale=1)
    # The original panel is anchored at (37,23), and the screenshot elsewhere
    # is a different color; extract the exact 350x48 panel before resizing.
    panel = base[23:71, 37:387].copy()
    panel[37:45, 212:220] = MARKER
    e, d = _flags(exists, dead)
    panel[37:45, 224:232] = e
    panel[37:45, 236:244] = d
    scaled = np.asarray(Image.fromarray(panel).resize(
        (round(350 * scale), round(48 * scale)), resample))
    screenshot = np.full((180 + scaled.shape[0], 430 + scaled.shape[1], 3),
                         (20, 40, 60), dtype=np.uint8)
    screenshot[23:23 + scaled.shape[0], 37:37 + scaled.shape[1]] = scaled
    return screenshot


def normal_target_panel(target=0, exists=True, dead=False):
    panel = np.full((102, 270, 3), (27, 37, 48), dtype=np.uint8)
    def tile(x, y, w, h, rgb):
        panel[y:y+h, x:x+w] = rgb
    for x, rgb in ((0,(255,0,255)), (16,(0,255,255)), (32,(255,255,0))):
        tile(x, 0, 12, 12, rgb)
    tile(48, 0, 8, 8, (0,204,102))
    for x in (60,76): tile(x, 0, 10, 10, UNKNOWN)
    for x in (96,108,120,132): tile(x, 0, 8, 8, (64,64,64))
    for y, val, rgb in ((20,.9,YES),(40,.8,(0,97,255)),(60,target,NO)):
        tile(0,y,160,12,(25,25,25))
        tile(0,y,round(160*val),12,rgb)
    tile(0,84,8,8,(0,179,179))
    for x in (16,32,48): tile(x,84,10,10,UNKNOWN)
    for x in (64,76,88,100,112,124,136,148):
        tile(x,84,8,8,(64,64,64))
    # v0.25.4 buff sidecar MUST NOT be affected by v0.26 target flags.
    tile(160,84,8,8,(51,153,230))
    tile(176,84,10,10,NO)  # Fortitude missing
    tile(192,84,10,10,(255,179,0))  # Inner Fire estimated
    tile(212,84,8,8,MARKER)
    e,d=_flags(exists,dead)
    tile(224,84,8,8,e)
    tile(236,84,8,8,d)
    image=np.full((180,370,3),(20,40,60),dtype=np.uint8)
    image[23:125,37:307]=panel
    return image


@pytest.mark.parametrize('scale', [0.9, 1, 1.17, 1.5, 2])
@pytest.mark.parametrize('resample', [Image.Resampling.NEAREST, Image.Resampling.BILINEAR])
def test_compact_zero_optical_hp_still_live(scale, resample):
    image = compact_target_panel(0, True, False, scale, resample)
    reading = decode_bridge(image)
    assert reading.layout == 'compact'
    assert reading.observation.target_hp == 0
    assert reading.observation.target_exists is True
    assert reading.observation.target_dead is False


@pytest.mark.parametrize('exists,dead', [(True,False),(True,True),(False,None),(None,None),(True,None)])
def test_normal_target_state_and_buff_sidecar(exists,dead):
    obs=decode_bridge(normal_target_panel(0,exists,dead)).observation
    assert obs.target_exists is exists
    assert obs.target_dead is dead
    assert obs.target_hp == 0
    assert obs.fortitude_aura == 'absent'
    assert obs.inner_fire_aura == 'estimated'


def test_unknown_target_state_prevents_tabbing_until_confirmed():
    e = PriestEngine(Config(main_damage='wand',use_pain=False,use_shield=False))
    assert e.update(Observation(1,1,1),0).action == 'wand'
    assert e.update(Observation(1,1,0,target_exists=None,target_dead=None),2).action is None
    result=e.update(Observation(1,1,0,target_exists=None,target_dead=None),4.1)
    assert result.stop and result.action is None


def test_selected_alive_rounds_to_zero_and_combat_resumes_after_heal():
    c=Config(main_damage='wand',use_pain=False,use_shield=False)
    e=PriestEngine(c)
    early=decode_bridge(compact_target_panel(target=.7,exists=True,dead=False)).observation
    initial=Observation(hp=.55, mana=.85, target_hp=early.target_hp,
                        target_exists=early.target_exists,target_dead=early.target_dead,
                        success_seq=0)
    assert e.update(initial,0).action == 'heal'
    late=decode_bridge(compact_target_panel(target=0,exists=True,dead=False)).observation
    finished=Observation(hp=.90,mana=.75,target_hp=late.target_hp,
                         target_exists=late.target_exists,target_dead=late.target_dead,
                         success_spell='heal',success_seq=1)
    # Confirmed heal allows immediate recovery of wand after any remaining GCD.
    assert e.update(finished,2).action == 'wand'
    assert e.update(finished,4).action is None
    assert e.update(finished,6).action is None
    dead=decode_bridge(compact_target_panel(target=0,exists=True,dead=True)).observation
    assert e.update(dead,8).action == 'next_target'


def test_0_point_001_percent_and_lower_still_alive():
    e=PriestEngine(Config(main_damage='wand',use_pain=False,use_shield=False))
    assert e.update(Observation(1,1,1),0).action == 'wand'
    for t,h in [(2,0.00001),(4,0.0000001),(6,0.0)]:
        result=e.update(Observation(1,1,h,target_exists=True,target_dead=False),t)
        assert not result.stop and result.action != 'next_target'


def test_target_absent_even_if_old_bar_has_stale_nonzero_fill():
    e=PriestEngine(Config(main_damage='wand',use_pain=False,use_shield=False))
    assert e.update(Observation(1,1,.8,target_exists=True,target_dead=False),0).action=='wand'
    assert e.update(Observation(1,1,.8,target_exists=False,target_dead=None),2).action=='next_target'


def test_contradictory_optical_state_fails_closed():
    image=normal_target_panel(0,False,False)
    with pytest.raises(BridgeNotFound):
        decode_bridge(image)


def test_old_addon_does_not_fabricate_target_state():
    obs=decode_bridge(compact_panel(target=.5)).observation
    assert obs.target_exists is None and obs.target_dead is None
