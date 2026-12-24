"""Offline optical selected-target localization and bounded approach tests."""
from dataclasses import replace
import numpy as np
from PIL import Image
import pytest
from priestbot.target_vision import find_selected_nameplate
from priestbot.engine import Observation, PriestEngine
from priestbot.config import Config


def scene(width=1000, height=600, markers=(.8,), y=.35):
    a = np.full((height, width, 3), (27, 30, 42), dtype=np.uint8)
    for position in markers:
        cx, cy = round(position * width), round(y * height)
        for dx, rgb in ((-12, (0, 235, 173)), (0, (255, 56, 204)),
                        (12, (255, 201, 36))):
            a[cy:cy+8, cx+dx-4:cx+dx+4, :] = rgb
    # Decoy red nameplate (advisory-only detector must not steer).
    a[150:155, 120:200] = (250, 20, 12)
    return Image.fromarray(a)


@pytest.mark.parametrize('x', (.16, .5, .84))
def test_selected_nameplate_marker_is_decoded(x):
    result = find_selected_nameplate(scene(markers=(x,)))
    assert result is not None and abs(result.x - x) < .012
    assert result.confidence >= .85


def test_ambiguous_missing_or_red_bar_only_is_not_a_bearing():
    assert find_selected_nameplate(scene(markers=())) is None
    assert find_selected_nameplate(scene(markers=(.16, .80))) is None


def test_reduced_resolution_marker_remains_detectable():
    original = scene(width=3840, height=2160, markers=(.8,))
    assert find_selected_nameplate(original) is not None


def sample(*, x=.8, error=None, error_seq=0, hp=1, target_seq=0, confidence=.96):
    return Observation(hp=hp, mana=.95, target_hp=1, casting=False,
                       error=error, error_seq=error_seq, target_seq=target_seq,
                       target_exists=True, target_dead=False,
                       vision_target_x=x, vision_target_confidence=confidence)


def engine(**kwargs):
    return PriestEngine(Config(main_damage='mind_blast_wand', use_shield=False,
                               use_pain=True, enable_movement=True,
                               enable_vision_approach=True, **kwargs))


def test_tab_selected_right_side_turns_right_then_walks_once_when_centered():
    e = engine()
    assert e.update(sample(), 0).action == 'mind_blast'
    assert e.update(sample(error='range', error_seq=1), 2.2).action == 'turn_right'
    assert e.approach_pulses == 0
    assert e.update(sample(x=.7, error='range', error_seq=1), 2.8).action == 'turn_right'
    assert e.update(sample(x=.52, error='range', error_seq=1), 3.4).action == 'move_forward'
    assert e.approach_pulses == 1
    assert e.update(sample(x=.52, error='range', error_seq=1), 3.7).action is None
    assert e.update(sample(x=.52, error='range', error_seq=1), 4.15).action == 'mind_blast'


def test_left_side_target_turns_left_not_right():
    e = engine()
    e.update(sample(x=.2), 0)
    assert e.update(sample(x=.2, error='range', error_seq=1), 2.2).action == 'turn_left'


def test_missing_marker_blocks_walking_and_turning():
    e = engine()
    e.update(sample(), 0)
    r = e.update(sample(x=None, error='range', error_seq=1), 2.2)
    assert not r.stop and r.action is None and 'out of view' in r.reason.lower()
    assert e.approach_pulses == 0 and e.turn_pulses == 0
    recovered = e.update(sample(x=.52, error='range', error_seq=1), 3.0)
    assert recovered.action == 'move_forward' and not recovered.stop


def test_low_confidence_blocks_walking():
    e = engine()
    e.update(sample(), 0)
    r = e.update(sample(x=.5, confidence=.2, error='range', error_seq=1), 2.2)
    assert not r.stop and r.action is None
    expired = e.update(sample(x=.5, confidence=.2, error='range', error_seq=1), 5.8)
    assert expired.stop and expired.action is None


def test_turn_without_visible_correction_stops_before_walk():
    e = engine()
    e.update(sample(), 0)
    assert e.update(sample(error='range', error_seq=1), 2.2).action == 'turn_right'
    assert e.update(sample(error='range', error_seq=1), 2.8).action == 'turn_right'
    # Two unproductive turns are tolerated; five are not.
    assert e.update(sample(error='range', error_seq=1), 3.4).action == 'turn_right'
    assert e.update(sample(error='range', error_seq=1), 4.0).action == 'turn_right'
    assert e.update(sample(error='range', error_seq=1), 4.6).action == 'turn_right'
    failure = e.update(sample(error='range', error_seq=1), 5.2)
    assert failure.stop and failure.action is None
    assert e.approach_pulses == 0


def test_approach_limit_and_target_change_stop_pursuit():
    e = engine(approach_max_pulses=1)
    e.update(sample(x=.5), 0)
    assert e.update(sample(x=.5, error='range', error_seq=1), 2.2).action == 'move_forward'
    assert e.update(sample(x=.5), 3).action == 'mind_blast'
    r = e.update(sample(x=.5, error='range', error_seq=2), 3.3)
    assert r.action == 'clear_target'
    assert e.approach_pulses == 0
    e2 = engine()
    e2.update(sample(), 0)
    e2.update(sample(error='range', error_seq=1), .4)
    result = e2.update(sample(x=.8, error='range', error_seq=1, target_seq=1), 2.2)
    assert result.action not in ('move_forward', 'turn_left', 'turn_right')


def test_no_vision_flag_prevents_legacy_blind_forward():
    e = PriestEngine(Config(main_damage='mind_blast_wand', use_shield=False,
                             enable_movement=True, enable_vision_approach=False))
    e.update(sample(), 0)
    r = e.update(sample(x=.5, error='range', error_seq=1), 2.2)
    assert r.stop and r.action is None


def test_config_migrates_turn_left_without_collision():
    cfg = Config.from_dict({'keys': {'turn_right': 'left', 'move_forward': 'w', 'shield':'shift+e'}})
    assert cfg.keys['turn_right'] == 'left'
    assert cfg.keys['turn_left'] != cfg.keys['turn_right']
    assert cfg.enable_vision_approach is False
