"""Rewrite only an explicit, bounded policy block in the installed addon.

WoW does not read the desktop's config.json. No extra addon file needs to be
loaded, so older ZIP updaters can install the new release without a broken TOC.
The user explicitly applies the profile then /reloads the game.
"""
from __future__ import annotations

import os
import json
import re
import zlib
from pathlib import Path


QUALITY_NAMES = ("Gray", "White", "Green", "Blue", "Purple", "Orange")
ADDON_POLICY_NAME = "PriestBridge.lua"
BEGIN = "-- PRIESTBOT_LOOT_POLICY_BEGIN\n"
END = "-- PRIESTBOT_LOOT_POLICY_END"


MAX_WHITELIST_ENTRIES = 100

# Conservative Classic-era white/common-quality mob-drop candidates. These
# are curated for crafting utility and bag capacity, NOT a live AH-price quote.
# Keep these names exact so the existing name-based whitelist works without
# requiring GetLootSlotLink() on every opened loot slot.
RECOMMENDED_WHITE_DROPS = (
    # World-drop bags (10, 12 and 14 slots); 16-slot Traveler's Backpack is
    # GREEN and is already collected by the standard green+ quality rule.
    'Large Brown Sack', 'Large Blue Sack', 'Large Green Sack', 'Large Red Sack',
    'Large Knapsack', "Journeyman's Backpack",
    # Tradeable cloth: tailoring, First Aid and profession leveling.
    'Wool Cloth', 'Silk Cloth', 'Mageweave Cloth', 'Runecloth', 'Felcloth',
    # Spider materials, with important tailoring/crafting recipes.
    "Spider's Silk", "Thick Spider's Silk", 'Shadow Silk', 'Ironweb Spider Silk',
    # Elemental reagents (not the GREEN Essence of Fire/Water/Air/Earth items).
    'Elemental Fire', 'Elemental Earth', 'Elemental Water', 'Elemental Air',
    'Heart of Fire', 'Core of Earth', 'Globe of Water', 'Heart of the Wild',
    # Rare or useful reagent drops in the 20-60 leveling range.
    'Small Flame Sac', 'Large Venom Sac', 'Larval Acid', 'Powerful Mojo',
)


def normalize_whitelist(entries: list[str] | str) -> list[str]:
    """Normalize exact names, IDs, casefolded substrings and Lua patterns."""
    if isinstance(entries, str):
        entries = entries.splitlines()
    if not isinstance(entries, list) or any(not isinstance(v, str) for v in entries):
        raise ValueError('Loot whitelist must contain one item name or item ID per line')
    items, seen = [], set()
    for entry in entries:
        value = entry.strip()
        if not value:
            continue
        if len(value) > 80 or any(not (32 <= ord(ch) <= 126) for ch in value):
            raise ValueError('Item names must be at most 80 printable ASCII characters; use an item ID otherwise')
        if re.fullmatch(r'(?:item:)?[0-9]+', value, re.IGNORECASE):
            number = int(value.split(':')[-1])
            if not 1 <= number <= 999999999:
                raise ValueError(f'Invalid item ID: {value}')
            value = f'item:{number}'
        elif value.lower().startswith('contains:'):
            needle = value[len('contains:'):].strip()
            if not needle:
                raise ValueError('contains: requires a nonempty substring, for example contains:bag')
            value = 'contains:' + needle.lower()
        elif value.lower().startswith('pattern:'):
            pattern = value[len('pattern:'):].strip()
            if not pattern:
                raise ValueError('pattern: requires a nonempty Lua pattern')
            if '(?' in pattern:
                raise ValueError('pattern: uses Lua patterns, not regex groups/flags; use contains:bag for names')
            if pattern.endswith('%'):
                raise ValueError('Lua pattern cannot end with an unfinished % escape')
            value = 'pattern:' + pattern
        elif value.startswith('(?i)'):
            raise ValueError('Python regex (?i) is unsupported; use contains:bag for case-insensitive matching')
        # Case matters inside Lua patterns; it must not be erased in the
        # deduplication key or the optical signature used to verify live rules.
        key = value if value.startswith('pattern:') else value.lower()
        if key not in seen:
            items.append(value)
            seen.add(key)
        if len(items) > MAX_WHITELIST_ENTRIES:
            raise ValueError(f'Whitelist supports at most {MAX_WHITELIST_ENTRIES} entries')
    return items


def whitelist_signature(cfg) -> int:
    """Order-independent fingerprint displayed by the game addon optically."""
    canonical = sorted(entry if entry.startswith('pattern:') else entry.lower()
                       for entry in normalize_whitelist(cfg.loot_whitelist))
    return zlib.crc32('\n'.join(canonical).encode('utf-8')) & 0xffff


def quality_mask(cfg) -> int:
    return sum(1 << quality for quality in range(6)
               if cfg.loot_quality.get(str(quality)) is True)


def flags_mask(cfg) -> int:
    return (1 if cfg.loot_take_money else 0) | (2 if cfg.loot_take_quest else 0)


def policy_lua(cfg) -> str:
    qualities = ', '.join('true' if cfg.loot_quality.get(str(index)) is True else 'false'
                          for index in range(6))
    entries = normalize_whitelist(cfg.loot_whitelist)
    ids = ', '.join(f'[{int(value[5:])}] = true' for value in entries if value.startswith('item:'))
    names = ', '.join(f'[{json.dumps(value.lower())}] = true' for value in entries
                      if not value.startswith(('item:', 'contains:', 'pattern:')))
    substrings = ', '.join(json.dumps(value[len('contains:'):]) for value in entries
                           if value.startswith('contains:'))
    patterns = ', '.join(json.dumps(value[len('pattern:'):]) for value in entries
                         if value.startswith('pattern:'))
    return ("local lootPolicy = {\n"
            f"    enabled = {'true' if cfg.enable_loot_filter else 'false'},\n"
            f"    quality = {{ {qualities} }},\n"
            f"    money = {'true' if cfg.loot_take_money else 'false'},\n"
            f"    quest = {'true' if cfg.loot_take_quest else 'false'},\n"
            f"    always_ids = {{ {ids} }},\n"
            f"    always_names = {{ {names} }},\n"
            f"    contains_names = {{ {substrings} }},\n"
            f"    lua_patterns = {{ {patterns} }},\n"
            f"    whitelist_signature = {whitelist_signature(cfg)},\n"
            "}\n")


def write_policy(path: Path, cfg) -> bool:
    """Replace a validated literal block. Preserve every other addon byte."""
    path = Path(path)
    source = path.read_text(encoding='utf-8')
    if source.count(BEGIN) != 1 or source.count(END) != 1:
        raise ValueError('Expected PriestBridge loot policy markers not found exactly once')
    prefix, rest = source.split(BEGIN,1)
    _, suffix = rest.split(END,1)
    content = (prefix + BEGIN + policy_lua(cfg) + END + suffix).encode('utf-8')
    if path.read_bytes() == content:
        return False
    temp = path.with_name(path.name + '.updating')
    try:
        temp.write_bytes(content)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return True
