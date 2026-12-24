"""Loot rules: checked here, written into the addon when it is installed."""
from __future__ import annotations

import json
import re
import zlib

from .config import Config

QUALITIES = ("Gray", "White", "Green", "Blue", "Purple", "Orange")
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
            f"quest = {str(cfg.loot_quest).lower()},\n"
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
