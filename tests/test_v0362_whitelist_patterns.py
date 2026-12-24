"""v0.36.2 substring and Lua pattern whitelist, without changing exact rules."""
from pathlib import Path

import pytest

from priestbot.config import Config
from priestbot.loot_policy import (
    RECOMMENDED_WHITE_DROPS, normalize_whitelist, policy_lua,
    whitelist_signature, write_policy,
)


def test_contains_is_case_insensitive_and_deduplicated_but_patterns_preserve_case():
    entries = [" CONTAINS:Bag ", "contains:BAG", "contains:backpack",
               "pattern:^Greater", "PATTERN:^Greater", "pattern:^greater",
               "Felcloth", "felcloth", "ITEM:0012345", "12345"]
    assert normalize_whitelist(entries) == [
        "contains:bag", "contains:backpack", "pattern:^Greater",
        "pattern:^greater", "Felcloth", "item:12345",
    ]


@pytest.mark.parametrize("rule", [
    "contains:", "contains:  ", "pattern:", "pattern: ",
    "pattern:^(?i)bag", "pattern:bag%", "(?i)bag",
])
def test_empty_or_obvious_python_regex_whitelist_rules_fail_validation(rule):
    with pytest.raises(ValueError):
        normalize_whitelist([rule])


def test_generated_lua_policy_has_separate_exact_contains_and_pattern_rules():
    cfg = Config(enable_loot_filter=True, loot_whitelist=[
        "Felcloth", "item:12345", "contains:bag", "pattern:^Greater",
    ])
    lua = policy_lua(cfg)
    assert 'always_names = { ["felcloth"] = true }' in lua
    assert 'always_ids = { [12345] = true }' in lua
    assert 'contains_names = { "bag" }' in lua
    assert 'lua_patterns = { "^Greater" }' in lua
    assert '["contains:bag"] = true' not in lua
    assert '["pattern:^greater"] = true' not in lua


def test_signature_preserves_pattern_case_but_not_substring_case_or_order():
    first = Config(loot_whitelist=["contains:bag", "pattern:^Greater", "Felcloth"])
    same = Config(loot_whitelist=["felcloth", "CONTAINS:BAG", "pattern:^Greater"])
    different = Config(loot_whitelist=["felcloth", "contains:bag", "pattern:^greater"])
    assert whitelist_signature(first) == whitelist_signature(same)
    assert whitelist_signature(first) != whitelist_signature(different)


def test_config_persists_pattern_entries_without_reapplying_curated_preset():
    raw = {"loot_whitelist": ["contains:bag", "pattern:^Greater", "Custom White"],
           "loot_whitelist_preset_version": 1}
    cfg = Config.from_dict(raw)
    assert cfg.loot_whitelist == raw["loot_whitelist"]
    assert Config.from_dict(cfg.to_dict()).loot_whitelist == cfg.loot_whitelist
    assert len(RECOMMENDED_WHITE_DROPS) == 27


def test_writing_policy_preserves_all_other_addon_code_and_is_idempotent(tmp_path):
    addon = Path(__file__).resolve().parents[1] / "addons/PriestBridge/PriestBridge.lua"
    contents = addon.read_text(encoding="utf-8")
    target = tmp_path / "PriestBridge.lua"
    target.write_text(contents, encoding="utf-8")
    cfg = Config(enable_loot_filter=True, loot_whitelist=["contains:bag", "pattern:^Greater"])
    assert write_policy(target, cfg) is True
    assert write_policy(target, cfg) is False
    rewritten = target.read_text(encoding="utf-8")
    begin, end = "-- PRIESTBOT_LOOT_POLICY_BEGIN", "-- PRIESTBOT_LOOT_POLICY_END"
    assert rewritten.split(begin)[0] == contents.split(begin)[0]
    assert rewritten.split(end)[1] == contents.split(end)[1]
    assert 'contains_names = { "bag" }' in rewritten
    assert 'lua_patterns = { "^Greater" }' in rewritten
