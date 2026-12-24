"""Normalize and validate WoW spell/action keybindings.

Accept individual keys and simple modifier chords (e.g. shift+e). An action
always generates one discrete keypress, never an automatic held-key repeat.
"""
from __future__ import annotations
import re

ACTION_LABELS = {
    "mind_blast": "Mind Blast",
    "pain": "Shadow Word: Pain",
    "mind_flay": "Mind Flay",
    "devouring_plague": "Devouring Plague",
    "vampiric_embrace": "Vampiric Embrace",
    "sw_death": "Shadow Word: Death",
    "shield": "Power Word: Shield",
    "heal": "Flash Heal (emergency)",
    "shadowform": "Shadowform",
    "inner_fire": "Inner Fire",
    "fortitude": "Power Word: Fortitude",
    "wand": "Shoot (wand)",
    "drink": "Drink",
    "food": "Food",
    "next_target": "Target nearest enemy",
    "turn": "Turn right",
}

RESERVED = {"f6", "f7", "f8", "f9"}
MODIFIERS = ("ctrl", "alt", "shift")  # consistent order for normalized config + key down
MODIFIER_ALIASES = {"control": "ctrl", "ctl": "ctrl", "option": "alt"}
SINGLE_KEYS = (
    set("abcdefghijklmnopqrstuvwxyz0123456789")
    | {"tab", "esc", "space", "enter", "backspace", "up", "down", "left", "right", "home", "end",
       "pgup", "pgdn", "insert", "delete", "num_lock", "caps_lock", "scroll_lock", "-", "=", "[", "]", ";", "'", ",", ".", "/", "\\"}
    | {f"f{i}" for i in range(1, 13)}
)
# Prevent OS shortcuts accidentally closing the game or switching focus.
UNSAFE = {"alt+f4", "alt+tab", "ctrl+shift+esc", "ctrl+alt+delete"}


def parse_binding(binding: str) -> tuple[tuple[str, ...], str]:
    """Return (modifiers, base key) in canonical order, or reject invalid chords."""
    raw = str(binding).strip().lower()
    # Accept user's 'shift - e' notation, as well as conventional 'shift+e'.
    raw = re.sub(r"(?<=\w)\s*-\s*(?=\w)", "+", raw)
    parts = [p.strip() for p in raw.split("+")]
    if not parts or any(not p for p in parts):
        raise ValueError(f"Invalid keybinding {binding!r}; use e.g. 'shift+e' or '3'.")
    parts = [MODIFIER_ALIASES.get(p, p) for p in parts]
    base = parts[-1]
    mods = parts[:-1]
    if base not in SINGLE_KEYS:
        raise ValueError(f"Invalid keybinding {binding!r}; base key must be a supported key (e.g. e, 3, tab).")
    if any(m not in MODIFIERS for m in mods) or len(mods) != len(set(mods)):
        raise ValueError(f"Invalid keybinding {binding!r}; modifiers may be ctrl, alt, shift (each once).")
    canonical = tuple(m for m in MODIFIERS if m in mods)
    if base in RESERVED:
        raise ValueError(f"{base.upper()} is reserved for bot controls, including modifier combinations.")
    if "+".join((*canonical, base)) in UNSAFE:
        raise ValueError(f"{binding!r} is a protected system shortcut; choose another key.")
    return canonical, base


def normalize_binding(binding: str) -> str:
    mods, base = parse_binding(binding)
    return "+".join((*mods, base))
