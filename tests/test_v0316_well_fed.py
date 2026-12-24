"""Well Fed upkeep: opt-in, out-of-combat only, no spam, safe interruption."""
from dataclasses import replace
import numpy as np
import pytest
from priestbot.config import Config
from priestbot.keybindings import validate_bindings
from priestbot.engine import Observation, PriestEngine
from priestbot.bridge import _well_fed_state, BridgeNotFound


def o(**changes):
    return replace(Observation(.93, .91, 0, target_exists=False, target_dead=False,
                               well_fed_aura='absent', player_in_combat=False), **changes)


def test_food_key_configurable_and_noncolliding_on_upgrade():
    cfg = Config()
    assert cfg.keys['food'] == 'shift+5'
    assert not cfg.use_well_fed
    assert validate_bindings(cfg.keys)['food'] == 'shift+5'
    previous = dict(cfg.keys)
    previous.pop('food')
    previous['heal'] = 'shift+5'
    previous['shield'] = '1'
    cfg2 = Config.from_dict({'keys':previous})
    assert cfg2.keys['heal'] == 'shift+5'
    assert cfg2.keys['food'] == 'ctrl+5'
    validate_bindings(cfg2.keys)


def test_food_only_out_of_combat_and_if_known_missing():
    cfg = Config()
    cfg.use_well_fed = True
    for status,combat in [('present', False), ('unknown',False),(None,False),('absent',True),('absent',None)]:
        eng = PriestEngine(cfg)
        r = eng.update(o(well_fed_aura=status, player_in_combat=combat), 100)
        assert r.action != 'food', (status,combat,r)
    eng=PriestEngine(cfg)
    assert eng.update(o(hp=.61), 100).action != 'food'
    eng=PriestEngine(cfg)
    assert eng.update(o(mobs_attacking=2), 100).action != 'food'
    eng=PriestEngine(cfg)
    assert eng.update(o(target_exists=True,target_hp=.77), 100).action != 'food'


def test_waits_uninterrupted_for_food_then_observes_aura():
    cfg=Config();cfg.use_well_fed=True
    eng=PriestEngine(cfg)
    initial=eng.update(o(), 100.)
    assert initial.action == 'food'
    assert eng.food_started_at == 100
    for t in [100.25,104,109.9,110.99]:
        result=eng.update(o(), t)
        assert result.action is None
        assert 'Eating' in result.reason
    result=eng.update(o(well_fed_aura='present'),111.)
    assert result.action != 'food'
    assert eng.food_started_at is None
    result=eng.update(o(well_fed_aura='absent'),115.)
    assert result.action != 'food'  # retry guard


def test_completion_without_buff_never_repeats_immediately():
    cfg=Config();cfg.use_well_fed=True
    eng=PriestEngine(cfg)
    assert eng.update(o(),100).action=='food'
    finish=eng.update(o(),111.1)
    assert finish.action is None and 'checking later' in finish.reason
    assert eng.update(o(),112.).action != 'food'
    assert eng.update(o(well_fed_aura='unknown'),170.).action != 'food'


def test_attack_during_eating_cancels_and_no_food_combat():
    cfg=Config();cfg.use_well_fed=True
    eng=PriestEngine(cfg)
    assert eng.update(o(),100).action=='food'
    r=eng.update(o(player_in_combat=True,hp=.86),101)
    assert r.action is None and 'interrupted' in r.reason
    assert eng.food_started_at is None
    assert eng.update(o(player_in_combat=True),200).action != 'food'


def test_hp_loss_and_target_acquisition_cancel_food():
    for changed in [dict(hp=.87),dict(target_exists=True,target_hp=.8),dict(player_in_combat=None), dict(mobs_attacking=1)]:
        cfg=Config();cfg.use_well_fed=True
        eng=PriestEngine(cfg)
        assert eng.update(o(),100).action=='food'
        r=eng.update(o(**changed),100.5)
        assert r.action is None
        assert eng.food_started_at is None


@pytest.mark.parametrize('row_y', [84,37])
def test_wellfed_optical_normal_compact_and_tristate(row_y):
    rgb=np.zeros((120,490,3),dtype=np.uint8)
    def tile(x,v,size=10):
        rgb[row_y:row_y+size,x:x+size]=v
    assert _well_fed_state(rgb,0,0,1,row_y) == (None,None)
    tile(424,[217,166,38],8)
    tile(436,[0,255,0])
    tile(452,[255,0,0])
    assert _well_fed_state(rgb,0,0,1,row_y) == ('present',False)
    tile(436,[255,0,0])
    tile(452,[0,255,0])
    assert _well_fed_state(rgb,0,0,1,row_y) == ('absent',True)
    tile(436,[77,77,77]);tile(452,[77,77,77])
    assert _well_fed_state(rgb,0,0,1,row_y) == ('unknown',None)
    tile(436,[0,0,255])
    with pytest.raises(BridgeNotFound):
        _well_fed_state(rgb,0,0,1,row_y)
