"""v0.36 whitelist: exact matching, addon sync and legacy preservation."""
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from priestbot.bridge import BridgeNotFound, _loot_whitelist_signature
from priestbot.config import Config
from priestbot.engine import PriestEngine
from priestbot.loot_policy import (
    RECOMMENDED_WHITE_DROPS, normalize_whitelist, policy_lua, quality_mask,
    whitelist_signature, write_policy,
)
from test_v034_autoloot import loot_config, seen


def test_curated_white_preset_is_default_and_quality_behavior_remains_green_plus():
    cfg = Config()
    assert cfg.loot_whitelist == list(RECOMMENDED_WHITE_DROPS)
    assert 'Felcloth' in cfg.loot_whitelist
    assert "Journeyman's Backpack" in cfg.loot_whitelist
    assert "Traveler's Backpack" not in cfg.loot_whitelist  # green; quality already selects it
    assert len(cfg.loot_whitelist) == len(set(cfg.loot_whitelist))
    assert quality_mask(cfg) == 60
    assert 'always_ids = {  }' in policy_lua(cfg)
    assert '["felcloth"] = true' in policy_lua(cfg)
    assert f'whitelist_signature = {whitelist_signature(cfg)}' in policy_lua(cfg)


def test_item_ids_and_exact_names_normalize_deduplicate_and_round_trip():
    entries = [' Felcloth ', 'felcloth', 'item:00012345', '12345',
               "Traveler's Backpack", '', '   ']
    expected = ['Felcloth', 'item:12345', "Traveler's Backpack"]
    assert normalize_whitelist(entries) == expected
    cfg = Config.from_dict({'loot_whitelist': entries, 'loot_whitelist_preset_version': 1})
    assert cfg.loot_whitelist == expected
    assert Config.from_dict(cfg.to_dict()).loot_whitelist == expected
    lua = policy_lua(cfg)
    assert '[12345] = true' in lua
    assert '["felcloth"] = true' in lua
    assert '["traveler\'s backpack"] = true' in lua
    assert whitelist_signature(cfg) == whitelist_signature(
        Config(loot_whitelist=['12345', "TRAVELER'S BACKPACK", 'felcloth']))


def test_pre_v0361_config_merges_preset_once_and_retains_custom_items():
    old={'loot_whitelist':['My Custom Drop','Felcloth'], 'enable_loot_filter':True}
    migrated=Config.from_dict(old)
    assert migrated.loot_whitelist[0:2] == ['My Custom Drop','Felcloth']
    assert migrated.loot_whitelist.count('Felcloth') == 1
    assert "Journeyman's Backpack" in migrated.loot_whitelist
    assert migrated.enable_loot_filter is True
    assert migrated.loot_whitelist_preset_version == 1
    assert Config.from_dict(migrated.to_dict()).loot_whitelist == migrated.loot_whitelist


def test_user_clearing_whitelist_remains_cleared_after_next_launch():
    cfg = Config.from_dict({'loot_whitelist':[], 'loot_whitelist_preset_version':1})
    assert cfg.loot_whitelist == []
    assert Config.from_dict(cfg.to_dict()).loot_whitelist == []


def test_legacy_empty_whitelist_gets_recommendations_without_enabling_filter():
    cfg=Config.from_dict({'loot_whitelist':[], 'enable_loot_filter':False})
    assert cfg.loot_whitelist == list(RECOMMENDED_WHITE_DROPS)
    assert cfg.enable_loot_filter is False


def test_upgrade_with_full_custom_list_never_discards_items_or_refuses_startup():
    previous=[f'Own Item {i}' for i in range(100)]
    cfg=Config.from_dict({'loot_whitelist':previous})
    assert cfg.loot_whitelist == previous
    assert cfg.loot_whitelist_preset_version == 1


@pytest.mark.parametrize('entries', [
    'item:0', 'item:1000000000', 'Felcloth\nitem:12\nline\x00break',
    ['ok', 33], [f'Item{i}' for i in range(101)], ['汉字'],
])
def test_invalid_whitelists_fail_validation(entries):
    with pytest.raises(ValueError):
        normalize_whitelist(entries)


def test_quoted_item_names_escape_lua_literals_and_do_not_change_other_addon_code(tmp_path):
    root = Path(__file__).resolve().parents[1]
    original = (root / 'addons/PriestBridge/PriestBridge.lua').read_text()
    file = tmp_path / 'PriestBridge.lua'
    file.write_text(original)
    cfg = Config(enable_loot_filter=True, loot_whitelist=['A "quoted" item', 'item:12345'])
    assert write_policy(file, cfg)
    assert not write_policy(file, cfg)
    changed = file.read_text()
    assert '["a \\"quoted\\" item"] = true' in changed
    assert '[12345] = true' in changed
    assert changed.split('-- PRIESTBOT_LOOT_POLICY_BEGIN')[0] == original.split('-- PRIESTBOT_LOOT_POLICY_BEGIN')[0]
    assert changed.split('-- PRIESTBOT_LOOT_POLICY_END')[1] == original.split('-- PRIESTBOT_LOOT_POLICY_END')[1]


@pytest.mark.parametrize('compact', [False, True])
def test_optical_whitelist_fingerprint_reads_in_both_layouts(compact):
    cfg = Config(loot_whitelist=['Felcloth', 'item:12345'])
    sig = whitelist_signature(cfg)
    arr = np.zeros((140, 420, 3), dtype=np.uint8)
    row = 64 if compact else 120
    for i in range(4):
        nibble = (sig >> (i * 4)) & 15
        x = 330 + i * 14
        arr[row:row+8, x:x+8] = (24+14*nibble, 200, 64)
    assert _loot_whitelist_signature(arr, 0, 0, 1, compact) == sig
    arr[row:row+8,330:338] = 0
    assert _loot_whitelist_signature(arr, 0, 0, 1, compact) is None
    arr[row:row+8,330:338] = (255,255,255)
    with pytest.raises(BridgeNotFound):
        _loot_whitelist_signature(arr,0,0,1,compact)


def test_whitelist_mismatch_or_old_addon_blocks_before_farming():
    cfg = loot_config(enable_loot_filter=True, loot_whitelist=['Felcloth'])
    match = seen(loot_filter_state='ready', loot_filter_mask=60,
                 loot_filter_flags=3,loot_filter_whitelist_sig=whitelist_signature(cfg))
    assert PriestEngine(cfg).update(match,0).action == 'wand'
    for sig in (None, whitelist_signature(Config())):
        assert PriestEngine(cfg).update(replace(match,loot_filter_whitelist_sig=sig),0).stop


def test_clearing_whitelist_also_detects_old_addon_still_holding_items():
    cfg = loot_config(enable_loot_filter=True)
    stale = seen(loot_filter_state='ready',loot_filter_mask=60,loot_filter_flags=3,
                 loot_filter_whitelist_sig=whitelist_signature(Config(loot_whitelist=['Felcloth'])))
    assert PriestEngine(cfg).update(stale,0).stop

