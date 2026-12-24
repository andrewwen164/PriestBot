"""v0.34 in-range looting: target restoration, actual loot signals and safety."""
from dataclasses import replace

import numpy as np
import pytest

from priestbot.bridge import _loot_counters, decode_bridge
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.keybindings import validate_bindings
from test_v026_target_state import normal_target_panel
from test_v024_compact_telemetry import compact_panel


def loot_config(**overrides):
    cfg = Config(main_damage='wand', use_pain=False, use_shield=False,
                 use_heal=False, enable_autoloot=True, action_delay_s=.2)
    for key, value in overrides.items():
        setattr(cfg, key, value)
    return cfg


def seen(target_exists=True, target_dead=False, target_seq=1,
         target_hp=.8, **changes):
    obs = Observation(hp=.9, mana=.85, target_hp=target_hp,
        target_exists=target_exists, target_dead=target_dead,
        target_seq=target_seq, player_in_combat=False, mobs_attacking=0,
        loot_open_seq=0, loot_slot_seq=0, loot_close_seq=0,
        casting=False, gcd_active=False)
    return replace(obs, **changes)


def enter_loot(engine):
    assert engine.update(seen(), 0).action == 'wand'
    gone = seen(target_exists=False, target_dead=None, target_hp=0, target_seq=2)
    result = engine.update(gone, 2)
    assert result.action == 'last_target', result
    assert engine.behavior.state == 'LOOT'
    return gone


def restore_and_interact(engine):
    gone = enter_loot(engine)
    assert engine.update(gone, 2.1).action is None
    corpse = seen(target_exists=True, target_dead=True, target_hp=0, target_seq=3)
    result = engine.update(corpse, 2.6)
    assert result.action == 'loot_interact', result
    return corpse


def test_confirmed_dead_target_is_retargeted_then_interacted_with_once():
    engine = PriestEngine(loot_config())
    corpse = restore_and_interact(engine)
    assert engine.update(corpse, 2.9).action is None
    completed = engine.update(replace(corpse, loot_open_seq=1,
                                      loot_slot_seq=2, loot_close_seq=1), 3.2)
    assert completed.action is None
    assert 'LOOT COMPLETE' in completed.reason
    assert engine.loot_stage is None
    assert engine.behavior.state == 'SEARCH'
    # A corpse still selected after looting cannot trigger another loot cycle.
    assert engine.update(corpse, 3.4).action != 'loot_interact'


def test_no_loot_window_after_two_interactions_skips_without_movement():
    engine = PriestEngine(loot_config())
    corpse = restore_and_interact(engine)
    retry = engine.update(corpse, 5.9)
    assert retry.action is None and 'retry' in retry.reason.lower()
    second = engine.update(corpse, 6.0)
    assert second.action == 'loot_interact'
    done = engine.update(corpse, 9.4)
    assert done.action is None and 'LOOT SKIPPED' in done.reason
    assert engine.loot_stage is None
    assert engine.approach_pulses == 0


def test_target_last_target_is_alive_so_never_interact():
    engine = PriestEngine(loot_config())
    enter_loot(engine)
    res = engine.update(seen(target_seq=3), 2.6)
    assert res.action == 'clear_target'
    assert 'LIVING mob' in res.reason
    assert engine.loot_stage is None


def test_does_not_loot_unengaged_target_or_missing_native_counters():
    cfg = loot_config()
    assert PriestEngine(cfg).update(seen(target_exists=False, target_dead=None,
                                        target_hp=0), 0).action != 'last_target'
    engine = PriestEngine(cfg)
    assert engine.update(seen(), 0).action == 'wand'
    no_counters = seen(target_exists=False, target_dead=None, target_hp=0,
                       target_seq=2, loot_open_seq=None)
    assert engine.update(no_counters, 2).action != 'last_target'


def test_autoloot_is_opt_in_even_after_a_kill():
    engine = PriestEngine(loot_config(enable_autoloot=False))
    engine.update(seen(), 0)
    result = engine.update(seen(target_exists=False, target_dead=None,
                                target_seq=2, target_hp=0), 2)
    assert result.action != 'last_target'
    assert engine.loot_stage is None


def test_new_attacker_preempts_corpse_interaction():
    engine = PriestEngine(loot_config())
    gone = enter_loot(engine)
    result = engine.update(replace(gone, player_in_combat=True,
                                   mobs_attacking=1), 2.6)
    assert result.action != 'loot_interact'
    assert engine.loot_stage is None


def test_healing_prioritized_before_looting():
    engine = PriestEngine(loot_config(use_heal=True, use_shield=False))
    gone = enter_loot(engine)
    low = replace(gone, hp=.42)
    result = engine.update(low, 2.6)
    assert result.action == 'heal'
    assert engine.loot_stage == 'await_restore'


def test_old_config_migrates_new_bindings_without_replacing_custom_keys():
    old_keys = dict(Config().keys)
    old_keys.pop('last_target')
    old_keys.pop('loot_interact')
    old_keys['renew'] = '0'
    old_keys['mind_blast'] = '-'
    cfg = Config.from_dict({'keys': old_keys, 'enable_autoloot': False})
    assert cfg.keys['renew'] == '0'
    assert cfg.keys['mind_blast'] == '-'
    assert cfg.keys['last_target'] == 'ctrl+-'
    assert cfg.keys['loot_interact'] == 'ctrl+0'
    validate_bindings(cfg.keys)


@pytest.mark.parametrize('compact,row', [(False,120),(True,64)])
def test_v034_loot_counter_decoding(compact, row):
    image = np.full((80 if compact else 138, 280, 3), (27,37,48), dtype=np.uint8)
    image[row:row+8, 200:208] = (204,89,20)
    for x, n in ((214,1),(228,4),(242,2)):
        image[row:row+8, x:x+8] = (24+14*n,200,64)
    assert _loot_counters(image,0,0,1,compact) == (1,4,2)
    image[row:row+8, 228:236] = (255,0,0)
    with pytest.raises(Exception, match='loot counter invalid'):
        _loot_counters(image,0,0,1,compact)


def test_live_panel_decodes_native_loot_counters():
    image = normal_target_panel()
    image[23+120:23+128,37+200:37+208] = (204,89,20)
    for x,n in ((214,3),(228,2),(242,1)):
        image[23+120:23+128,37+x:37+x+8] = (24+14*n,200,64)
    obs = decode_bridge(image).observation
    assert (obs.loot_open_seq,obs.loot_slot_seq,obs.loot_close_seq) == (3,2,1)


def test_compact_panel_decodes_native_loot_counters():
    image = compact_panel()
    image[23+64:23+72,37+200:37+208] = (204,89,20)
    for x,n in ((214,5),(228,6),(242,7)):
        image[23+64:23+72,37+x:37+x+8] = (24+14*n,200,64)
    reading = decode_bridge(image)
    assert reading.layout == 'compact'
    obs = reading.observation
    assert (obs.loot_open_seq,obs.loot_slot_seq,obs.loot_close_seq) == (5,6,7)


def test_open_and_close_without_slot_clear_not_counted_as_items():
    engine = PriestEngine(loot_config())
    corpse = restore_and_interact(engine)
    outcome = engine.update(replace(corpse,loot_open_seq=1,loot_close_seq=1), 3.1)
    assert 'LOOT CLOSED' in outcome.reason
    assert 'no item-slot clearance' in outcome.reason


def test_unverified_loot_window_cannot_count_as_success():
    engine = PriestEngine(loot_config())
    corpse = restore_and_interact(engine)
    # Even if a slot counter jumps, missing open and close events are not
    # sufficient to claim a successful looting cycle.
    ambiguous = engine.update(replace(corpse,loot_slot_seq=1), 3.1)
    assert ambiguous.action is None
    assert 'LOOT WAIT' in ambiguous.reason
