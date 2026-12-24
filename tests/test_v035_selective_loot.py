"""v0.35 opt-in loot quality policy: strict sync, safe fallback, packaging."""
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from priestbot.bridge import BridgeNotFound, _loot_filter
from priestbot.config import Config
from priestbot.engine import PriestEngine
from priestbot.install_core import inspect_folder, install_addon_for_user, load_settings, save_settings
from priestbot.loot_policy import BEGIN, END, flags_mask, policy_lua, quality_mask, whitelist_signature, write_policy
from test_v034_autoloot import loot_config, seen


def test_default_is_opt_in_with_green_and_higher_selected():
    cfg = Config()
    assert cfg.enable_loot_filter is False
    assert quality_mask(cfg) == 60
    assert flags_mask(cfg) == 3
    assert 'enabled = false' in policy_lua(cfg)
    assert 'false, false, true, true, true, true' in policy_lua(cfg)


def test_old_installed_configuration_keeps_original_farming_defaults():
    cfg = Config.from_dict({'keys': dict(Config().keys), 'enable_autoloot': True})
    assert cfg.enable_autoloot is True
    assert cfg.enable_loot_filter is False
    assert quality_mask(cfg) == 60
    assert cfg.keys['loot_interact'] == '0'


def test_quality_preferences_roundtrip_and_unknown_values_not_enabled():
    cfg = Config.from_dict({'enable_loot_filter': True,
                            'loot_quality': {'0': True, '1': 'true', '2': False,
                                             '3': True, '4': False, '5': True}})
    assert cfg.loot_quality == {'0': True, '1': False, '2': False,
                                '3': True, '4': False, '5': True}
    assert quality_mask(cfg) == 1 + 8 + 32
    assert Config.from_dict(cfg.to_dict()).loot_quality == cfg.loot_quality


def test_generated_policy_file_atomic_and_repeatable(tmp_path):
    target = tmp_path / 'PriestBridge.lua'
    target.write_text('do_not_change\n'+BEGIN+policy_lua(Config())+END+'\nend_marker\n')
    cfg = Config(enable_loot_filter=True)
    assert write_policy(target, cfg)
    assert not write_policy(target, cfg)
    source = target.read_text()
    assert 'enabled = true' in source
    assert 'money = true' in source and 'quest = true' in source
    assert source.startswith('do_not_change\n') and source.endswith('\nend_marker\n')
    assert not target.with_suffix('.lua.updating').exists()


def test_policy_writer_refuses_unmarked_addon(tmp_path):
    target=tmp_path / 'PriestBridge.lua'
    target.write_text('no known marker')
    with pytest.raises(ValueError):
        write_policy(target, Config(enable_loot_filter=True))
    assert target.read_text()=='no known marker'


def filter_panel(*, state='ready', mask=60, flags=3, compact=False):
    arr = np.zeros((190, 440, 3), dtype=np.uint8)
    y = (64 if compact else 120)
    colors = {'disabled': (77,77,77), 'ready': (0,255,0),
              'running': (0,204,255), 'unsafe': (255,0,0),
              'blocked': (255,140,0)}
    for x, color in ((260,(64,153,217)), (274,(24+14*(mask%16),200,64)),
                     (288,(24+14*flags,200,64)),(302,colors[state]),
                     (316,(24+14*(mask//16),200,64))):
        arr[y:y+8,x:x+8] = color
    return arr


@pytest.mark.parametrize('compact', [False, True])
@pytest.mark.parametrize('state', ['disabled', 'ready', 'running', 'unsafe', 'blocked'])
def test_bridge_reads_filter_tile_in_both_layouts(compact, state):
    assert _loot_filter(filter_panel(state=state, compact=compact),0,0,1,compact) == (state,60,3)


def test_bridge_old_addon_has_no_filter_state_and_corrupt_policy_fails_closed():
    arr = filter_panel()
    arr[120:128,260:268] = 0
    assert _loot_filter(arr,0,0,1,False) == (None,None,None)
    arr = filter_panel()
    arr[120:128,274:282] = (255,255,255)
    with pytest.raises(BridgeNotFound):
        _loot_filter(arr,0,0,1,False)


def test_no_selective_filter_leaves_original_engine_behavior_unchanged():
    cfg = loot_config(enable_loot_filter=False)
    result = PriestEngine(cfg).update(seen(),0)
    assert result.action == 'wand' and not result.stop


@pytest.mark.parametrize('status,mask,flags', [
    (None,None,None), ('disabled',60,3), ('unsafe',60,3),
    ('blocked',60,3), ('ready',0,3), ('ready',60,0)])
def test_engine_blocks_wrong_or_unloaded_filter_before_cast(status,mask,flags):
    cfg = loot_config(enable_loot_filter=True)
    result = PriestEngine(cfg).update(seen(loot_filter_state=status,
                                           loot_filter_mask=mask,
                                           loot_filter_flags=flags,
                                           loot_filter_whitelist_sig=whitelist_signature(cfg)),0)
    assert result.action is None and result.stop
    assert 'LOOT FILTER STOPPED' in result.reason


def test_engine_allows_farming_only_when_loaded_policy_matches():
    cfg = loot_config(enable_loot_filter=True)
    result = PriestEngine(cfg).update(seen(loot_filter_state='ready',
                                           loot_filter_mask=60,
                                           loot_filter_flags=3,
                                           loot_filter_whitelist_sig=whitelist_signature(cfg)),0)
    assert result.action == 'wand' and result.stop is False


def test_disabling_desktop_filter_does_not_silently_ignore_active_addon():
    result = PriestEngine(loot_config(enable_loot_filter=False)).update(
        seen(loot_filter_state='ready',loot_filter_mask=60,loot_filter_flags=3),0)
    assert result.stop and 'LOOT FILTER STOPPED' in result.reason


def test_selected_items_stuck_in_open_window_stop_farming():
    cfg = loot_config(enable_loot_filter=True)
    engine = PriestEngine(cfg)
    def frame(**kwargs):
        return seen(loot_filter_state='ready',loot_filter_mask=60,
                    loot_filter_flags=3,loot_filter_whitelist_sig=whitelist_signature(cfg),**kwargs)
    assert engine.update(frame(),0).action == 'wand'
    assert engine.update(frame(target_exists=False,target_dead=None,target_hp=0,target_seq=2),2).action == 'last_target'
    corpse = frame(target_exists=True,target_dead=True,target_hp=0,target_seq=3)
    assert engine.update(corpse,2.6).action == 'loot_interact'
    assert not engine.update(replace(corpse,loot_open_seq=1),3).stop
    stuck = engine.update(replace(corpse,loot_open_seq=1),6)
    assert stuck.stop and 'remained open' in stuck.reason


def test_new_package_remains_accepted_by_old_v034_updater():
    root = Path(__file__).resolve().parents[1]
    _, files = inspect_folder(root)
    assert 'priestbot/loot_policy.py' in files
    assert 'addons/PriestBridge/PriestBridgeLootSettings.lua' not in files
    import importlib.util
    old_core = root.parent / 'priestbot_v0331' / 'priestbot' / 'install_core.py'
    if old_core.is_file():
        spec = importlib.util.spec_from_file_location('old_core_v034',old_core)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        assert not [name for name in files if not module.allowed_release_path(name)]


def test_install_generates_and_copies_policy_without_overwriting_other_addons(tmp_path, monkeypatch):
    root = tmp_path / 'PriestBot'
    source = root / 'addons' / 'PriestBridge'
    source.mkdir(parents=True)
    original = Path(__file__).resolve().parents[1] / 'addons' / 'PriestBridge'
    for filename in ('PriestBridge.lua','PriestBridge.toc'):
        (source / filename).write_bytes((original / filename).read_bytes())
    addons = tmp_path / 'game' / 'Interface' / 'AddOns'
    addons.mkdir(parents=True)
    (addons / 'AnotherAddon').mkdir()
    save_settings(root, {'addons_dir':str(addons),'addon_pending':False})
    monkeypatch.setattr('priestbot.config.Config.load',
                        lambda: Config(enable_loot_filter=True))
    assert install_addon_for_user(root,allow_elevation=False)
    file = addons / 'PriestBridge' / 'PriestBridge.lua'
    assert 'enabled = true' in file.read_text()
    assert not (addons / 'PriestBridge' / 'PriestBridgeLootSettings.lua').exists()
    assert (addons / 'AnotherAddon').is_dir()
