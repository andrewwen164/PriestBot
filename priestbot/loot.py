"""Loot rules: checked here, written into the addon when it is installed."""
from __future__ import annotations

import json
import re
import zlib

from .config import Config

QUALITIES = ("Gray", "White", "Green", "Blue", "Purple", "Orange")
# Common items that sell or craft well, from PriestBot 0.38. Green and better need no name.
USEFUL_ITEMS = (
    "Large Brown Sack", "Large Blue Sack", "Large Green Sack", "Large Red Sack", "Large Knapsack",
    "Journeyman's Backpack", "Wool Cloth", "Silk Cloth", "Mageweave Cloth", "Runecloth", "Felcloth",
    "Spider's Silk", "Thick Spider's Silk", "Shadow Silk", "Ironweb Spider Silk",
    "Elemental Fire", "Elemental Earth", "Elemental Water", "Elemental Air",
    "Heart of Fire", "Core of Earth", "Globe of Water", "Heart of the Wild",
    "Small Flame Sac", "Large Venom Sac", "Larval Acid", "Powerful Mojo")
BEGIN, END = "-- LOOT_RULES_BEGIN\n", "-- LOOT_RULES_END"


def parse_items(text: str) -> list[str]:
    """One rule per line: an item name, an item ID, `contains:text` or `pattern:lua`."""
    items: dict[str, str] = {}
    for line in text.splitlines():
        value = line.strip()
        if not value:
            continue
        if len(value) > 80 or not value.isascii() or not value.isprintable():
            raise ValueError(f"'{value[:40]}' cannot be used. For names with special letters, use the item ID.")
        kind, _, rest = value.partition(":")
        if re.fullmatch(r"(item:)?\d{1,9}", value, re.IGNORECASE):
            value = "item:" + str(int(value.split(":")[-1]))
        elif kind.lower() in ("contains", "pattern"):
            if not rest.strip() or rest.strip().endswith("%"):
                raise ValueError(f"'{value}' is not finished. Try contains:cloth")
            if "(?" in rest:
                raise ValueError("Patterns are Lua patterns. To ignore capital letters, use contains: instead.")
            value = f"{kind.lower()}:{rest.strip()}"
        items.setdefault(value if value.startswith("pattern:") else value.lower(), value)
    return list(items.values())


def usable_items(items: list[str]) -> list[str]:
    """Saved rules, without any an old version accepted but the addon cannot use."""
    good = []
    for item in items:
        try:
            good += parse_items(item)
        except (ValueError, AttributeError):
            pass
    return good


def _table(cfg: Config) -> str:
    def quoted(prefix):
        return [json.dumps(v[len(prefix):] if prefix == "pattern:" else v[len(prefix):].lower())
                for v in items if v.startswith(prefix)]
    items = usable_items(cfg.loot_items)
    names = [json.dumps(v.lower()) for v in items if not v.startswith(("item:", "contains:", "pattern:"))]
    return (f"enabled = {str(cfg.loot).lower()}, money = {str(cfg.loot_money).lower()}, "
            f"quest = {str(cfg.loot_quest).lower()}, walk = {str(cfg.loot_walk).lower()},\n"
            f"    quality = {{{', '.join(f'[{q}] = true' for q in sorted(cfg.loot_quality))}}},\n"
            f"    ids = {{{', '.join(f'[{v[5:]}] = true' for v in items if v.startswith('item:'))}}},\n"
            f"    names = {{{', '.join(f'[{n}] = true' for n in names)}}},\n"
            f"    contains = {{{', '.join(quoted('contains:'))}}},\n"
            f"    patterns = {{{', '.join(quoted('pattern:'))}}},\n")


def signature(cfg: Config) -> int:
    """12 bits the addon shows on screen, so the app knows which rules WoW loaded.

    Never 0, which means the addon has no rules yet.
    """
    return zlib.crc32(_table(cfg).encode()) % 4095 + 1


def apply_rules(lua: str, cfg: Config) -> str:
    before, rest = lua.split(BEGIN)
    _, after = rest.split(END)
    return f"{before}{BEGIN}local LOOT = {{signature = {signature(cfg)}, {_table(cfg)}}}\n{END}{after}"
