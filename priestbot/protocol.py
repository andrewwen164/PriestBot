"""Read the PriestBridge strip from a screenshot.

ACTIONS, FIELDS and KEYS mirror the tables at the top of PriestBridge.lua.
Anything missing, covered or inconsistent raises BridgeNotFound, so the bot
never acts on a bad reading.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import tau

import numpy as np

PROTOCOL = 1  # 3 bits, and never 0, which a black screen would show
ACTIONS = (
    "mind_blast", "pain", "mind_flay", "devouring_plague", "vampiric_embrace",
    "sw_death", "shield", "heal", "shadowform", "inner_fire", "fortitude",
    "psychic_scream",
    "wand", "drink", "food", "next_target", "turn", "last_target", "interact",
    "turn_left", "forward", "jump",
)
COOLDOWN_ACTIONS = ACTIONS[:12]
ERRORS = (None, "range", "los", "facing", "failed", "resist", "mana")
FIELDS = (
    ("version", 3), ("heartbeat", 4),
    ("gcd", 1), ("casting", 1), ("channeling", 1), ("wanding", 1),
    ("combat", 1), ("typing", 1), ("moving", 1), ("player_dead", 1),
    ("target_exists", 2), ("target_dead", 2), ("target_attackable", 2),
    ("shadowform", 2), ("shield", 2), ("inner_fire", 2), ("fortitude", 2),
    ("drinking", 1), ("eating", 1),
    ("ready", len(COOLDOWN_ACTIONS)),
    ("success_id", 5), ("success_seq", 4),
    ("error_id", 3), ("error_seq", 4),
    ("target_seq", 4),
    ("loot_open", 1), ("loot_blocked", 1), ("loot_seq", 4), ("loot_rules", 12),
    ("in_range", 2), ("target_on_me", 2), ("attackers", 3), ("near", 3), ("nameplates", 2),
    ("well_fed", 2), ("target_loot", 2),
    ("pos_ok", 1), ("pos_x", 19), ("pos_y", 19), ("map_id", 12), ("facing", 10),
    ("key_index", 5), ("key_mods", 3), ("key_code", 6),
    ("checksum", 8),
)
KEYS = (
    *"1234567890", *"abcdefghijklmnopqrstuvwxyz",
    "f1", "f2", "f3", "f4", "f5", "f10", "f11", "f12",
    "-", "=", "[", "]", ";", "'", ",", ".", "/", "\\",
    "tab", "space", "left", "right", "up", "down",
)
BOOLS = ("gcd", "casting", "channeling", "wanding", "combat", "typing", "moving",
         "player_dead", "drinking", "eating", "loot_open", "loot_blocked")
TRISTATES = ("target_exists", "target_dead", "target_attackable",
             "shadowform", "shield", "inner_fire", "fortitude",
             "in_range", "target_on_me", "nameplates", "well_fed", "target_loot")
TILES_PER_ROW, TILE_COUNT, TILE, STEP, TILES_Y = 14, 70, 8, 10, 39
BAR_ROWS = {"hp": 14, "mana": 22, "target_hp": 30}
STRIP_WIDTH, STRIP_HEIGHT = 160, 88


class BridgeNotFound(RuntimeError):
    pass


@dataclass(frozen=True)
class Pose:
    """Where the character stands. Distances are in yards."""
    x: float
    y: float
    map_id: int
    facing: float  # radians, 0 looks along x, growing towards y (a left turn)


@dataclass(frozen=True)
class State:
    """One reading of the game. None means the client would not say."""
    hp: float
    mana: float
    target_hp: float
    heartbeat: int = 0
    gcd: bool = False
    casting: bool = False
    channeling: bool = False
    wanding: bool = False
    combat: bool = False
    typing: bool = False
    moving: bool = False
    player_dead: bool = False
    target_exists: bool | None = False
    target_dead: bool | None = None
    target_attackable: bool | None = None
    shadowform: bool | None = None
    shield: bool | None = None  # active, or not possible yet because of Weakened Soul
    inner_fire: bool | None = None
    fortitude: bool | None = None
    drinking: bool = False
    eating: bool = False
    ready: frozenset[str] = frozenset(COOLDOWN_ACTIONS)
    success: str | None = None  # last spell that went off; None = client hides which
    success_seq: int = 0
    error: str | None = None
    error_seq: int = 0
    target_seq: int = 0
    loot_open: bool = False
    loot_blocked: bool = False  # an item would not go into the bags
    loot_seq: int = 0           # changes each time a loot window closes
    loot_rules: int = 0         # fingerprint of the loot rules the addon runs
    in_range: bool | None = None      # the opening spell reaches the target
    target_on_me: bool | None = None  # the target attacks you
    attackers: int | None = None      # enemies attacking you, up to 6
    near: int | None = None           # of those, how many stand within 8 yards
    nameplates: bool | None = None    # enemy nameplates are switched on
    well_fed: bool | None = None
    target_loot: bool | None = None   # the dead target holds something for you
    pose: Pose | None = None
    key_action: str = ACTIONS[0]
    key: str | None = None  # key bound to key_action, or None if none was found


@dataclass(frozen=True)
class Marker:
    x: int
    y: int
    scale: float


def _find_marker(rgb: np.ndarray) -> Marker:
    """Locate the magenta, cyan and yellow squares at the top of the strip."""
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    magenta = (r >= 225) & (g < 55) & (b >= 225)
    starts = magenta.copy()
    starts[:, 1:] &= ~magenta[:, :-1]
    starts[1:, :] &= ~magenta[:-1, :]  # top-left corners only
    height, width = magenta.shape
    for y, x in zip(*np.nonzero(starts)):
        row = magenta[y, x:x + 73]
        size = len(row) if row.all() else int(np.argmin(row))
        column = magenta[y:y + 73, x + size // 2]
        tall = len(column) if column.all() else int(np.argmin(column))
        if not 7 <= size <= 72 or abs(tall - size) > 2:
            continue
        cy = y + tall // 2
        line = rgb[cy, x:min(width, x + 4 * size)].astype(int)
        yellow = np.flatnonzero((line[:, 0] >= 225) & (line[:, 1] >= 225) & (line[:, 2] < 55))
        cyan = np.flatnonzero((line[:, 0] < 55) & (line[:, 1] >= 225) & (line[:, 2] >= 225))
        if len(yellow) < 5 or len(cyan) < 5 or cyan[-1] > yellow[0]:
            continue
        # Distance between square centres is steadier than any single edge.
        scale = ((yellow[0] + yellow[-1]) / 2 - (size - 1) / 2) / 32
        if .75 * size / 12 <= scale <= 1.25 * size / 12:
            return Marker(int(x), int(y), float(scale))
    raise BridgeNotFound("PriestBridge strip not visible. Type /pb show in game and keep the strip uncovered.")


def _bar(rgb: np.ndarray, m: Marker, name: str) -> float:
    y = m.y + round((BAR_ROWS[name] + 3) * m.scale)
    row = rgb[y, m.x:m.x + round(STRIP_WIDTH * m.scale)].astype(int)
    r, g, b = row[:, 0], row[:, 1], row[:, 2]
    filled = {"hp": (g >= 160) & (r <= 80) & (b <= 80),
              "mana": (b >= 165) & (r <= 80) & (g <= 170),
              "target_hp": (r >= 160) & (g <= 80) & (b <= 80)}[name]
    dark = row.max(axis=1) <= 70
    if np.mean(filled | dark) < .95:
        raise BridgeNotFound(f"The {name} bar in the PriestBridge strip is covered.")
    return float(np.mean(filled))


def checksum(bits: list[int]) -> int:
    return sum(bit * (i * i + 7 * i + 3) for i, bit in enumerate(bits, 1)) % 256


def decode(rgb: np.ndarray, marker: Marker | None = None) -> tuple[State, Marker]:
    m = marker or _find_marker(rgb)
    if (m.x < 0 or m.y < 0 or m.x + round(STRIP_WIDTH * m.scale) > rgb.shape[1]
            or m.y + round(STRIP_HEIGHT * m.scale) > rgb.shape[0]):
        raise BridgeNotFound("The PriestBridge strip is partly off-screen.")
    bars = {name: _bar(rgb, m, name) for name in BAR_ROWS}
    bits: list[int] = []
    for i in range(TILE_COUNT):
        x = m.x + round((i % TILES_PER_ROW * STEP + TILE / 2) * m.scale)
        y = m.y + round((TILES_Y + i // TILES_PER_ROW * STEP + TILE / 2) * m.scale)
        for value in rgb[y, x, :3]:
            if 90 < value < 165:
                raise BridgeNotFound("The PriestBridge strip is blurred or covered.")
            bits.append(int(value >= 165))
    raw, at = {}, 0
    for name, size in FIELDS:
        if name == "checksum":
            expected = checksum(bits[:at])
        raw[name] = sum(bit << i for i, bit in enumerate(bits[at:at + size]))
        at += size
    if raw["checksum"] != expected:
        if raw["version"] not in (0, PROTOCOL):  # the tiles of an older addon mean something else
            raise BridgeNotFound("WoW is still running an older PriestBridge. Type /reload in WoW.")
        raise BridgeNotFound("The PriestBridge strip failed its check. Is something covering it?")
    if raw["version"] != PROTOCOL:
        raise BridgeNotFound("PriestBridge is a different version. Reinstall it, then type /reload.")
    if raw["key_index"] >= len(ACTIONS):
        raise BridgeNotFound("The PriestBridge strip could not be read.")
    values = {name: bool(raw[name]) for name in BOOLS}
    values |= {name: (None, False, True, None)[raw[name]] for name in TRISTATES}
    code, success = raw["key_code"], raw["success_id"]
    key = None
    if 1 <= code <= len(KEYS):
        mods = [m_ for bit, m_ in ((2, "ctrl"), (4, "alt"), (1, "shift")) if raw["key_mods"] & bit]
        key = "+".join([*mods, KEYS[code - 1]])
    return State(
        **bars, **values, heartbeat=raw["heartbeat"],
        ready=frozenset(a for i, a in enumerate(COOLDOWN_ACTIONS) if raw["ready"] >> i & 1),
        success=ACTIONS[success - 1] if 1 <= success <= len(ACTIONS) else None,
        success_seq=raw["success_seq"],
        error=ERRORS[raw["error_id"]] if raw["error_id"] < len(ERRORS) else None,
        error_seq=raw["error_seq"], target_seq=raw["target_seq"],
        loot_seq=raw["loot_seq"], loot_rules=raw["loot_rules"],
        attackers=raw["attackers"] if raw["attackers"] < 7 else None,
        near=raw["near"] if raw["near"] < 7 else None,
        pose=Pose((raw["pos_x"] - 262144) / 10, (raw["pos_y"] - 262144) / 10, raw["map_id"],
                  raw["facing"] / 1024 * tau) if raw["pos_ok"] else None,
        key_action=ACTIONS[raw["key_index"]], key=key,
    ), m


class ScreenReader:
    """Finds the strip once, then captures only that small area each time."""

    def __init__(self, sct):
        self.sct = sct
        self.area: dict | None = None
        self.marker: Marker | None = None

    def _grab(self, area) -> np.ndarray:
        return np.asarray(self.sct.grab(area))[:, :, [2, 1, 0]]

    def read(self) -> State:
        if self.area is not None:
            # Something may cover the squares that mark the strip, but the bars and
            # tiles have their own checks, so the known place is enough.
            try:
                return decode(self._grab(self.area), self.marker)[0]
            except BridgeNotFound:
                pass  # moved or covered: look at the whole desktop
        desktop = self.sct.monitors[0]
        state, m = decode(self._grab(desktop))
        margin = 4
        left, top = max(0, m.x - margin), max(0, m.y - margin)
        self.area = {"left": desktop["left"] + left, "top": desktop["top"] + top,
                     "width": round(STRIP_WIDTH * m.scale) + 2 * margin,
                     "height": round(STRIP_HEIGHT * m.scale) + 2 * margin}
        self.marker = Marker(m.x - left, m.y - top, m.scale)
        return state
