"""The file format of a recorded session: everything the bot saw and decided.

One JSON object per line, compressed. Only what changed is written, so an hour takes a
few megabytes. The file can be read up to the last few seconds even after a crash.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field, fields
import json
from pathlib import Path
from typing import Iterator
import zlib
import gzip

from .config import Config
from .movement import Decision
from .protocol import Pose, State

FORMAT = 1
FILE = "session.jsonl.gz"
SUMMARY = "summary.json"
FLUSH_MS = 5000
# The webhook is a password. Keys are recorded with each look at the game instead.
PRIVATE = {"discord_webhook", "discord_alerts", "overlay", "overlay_at", "keys", "allowed_processes"}
NOT_NEEDED = {"heartbeat", "key_action", "key"}  # change all the time and decide nothing
STATE_FIELDS = tuple(f.name for f in fields(State) if f.name not in NOT_NEEDED)
FOCUS_LOST = "focus lost"


@dataclass
class Tick:
    """One look at the game and what the bot made of it."""
    ms: int
    state: State
    keys: dict[str, str]
    decision: Decision | None = None   # None: WoW stopped being the active window meanwhile
    pressed: str | None = None
    looks: list = field(default_factory=list)  # what searching for the nameplate returned
    bodies: int = 0                    # waiting to be looted
    killed: bool = False
    settings: dict | None = None       # the settings that changed since the tick before


@dataclass
class Pause:
    """The bot could not see or reach the game."""
    ms: int
    reason: str
    blind: bool = False  # WoW is active, but the strip cannot be read


@dataclass
class Note:
    """A line of the log, or a problem with its pictures."""
    ms: int
    text: str
    kind: str = "log"
    pictures: list = field(default_factory=list)


def settings_of(cfg: Config) -> dict:
    return {k: copy.copy(v) for k, v in vars(cfg).items() if k not in PRIVATE}


def _plain(value):
    if isinstance(value, frozenset):
        return sorted(value)
    if isinstance(value, Pose):
        return [value.x, value.y, value.map_id, value.facing]
    return value


class Writer:
    def __init__(self, path: Path, header: dict):
        self.file = gzip.open(path, "wt", encoding="utf-8", compresslevel=6)
        self.state: State | None = None
        self.keys: dict | None = None
        self.decision: Decision | None = None
        self.flushed = None
        self._line({"format": FORMAT, **header})

    def _line(self, data: dict) -> None:
        self.file.write(json.dumps(data, separators=(",", ":")) + "\n")

    def write(self, event: Tick | Pause | Note) -> None:
        if isinstance(event, Tick):
            self._tick(event)
        elif isinstance(event, Pause):
            self._line({"t": event.ms, "pause": event.reason, "blind": event.blind})
        else:
            self._line({"t": event.ms, event.kind: event.text} | ({"pictures": event.pictures} if event.pictures else {}))
        if self.flushed is None or event.ms - self.flushed >= FLUSH_MS:
            self.flushed = event.ms
            self.file.flush()

    def _tick(self, tick: Tick) -> None:
        old, data = self.state, {"t": tick.ms}
        changes = {name: _plain(getattr(tick.state, name)) for name in STATE_FIELDS
                   if old is None or getattr(old, name) != getattr(tick.state, name)}
        self.state = tick.state
        if changes:
            data["s"] = changes
        if tick.keys != self.keys:
            self.keys = data["k"] = tick.keys
        if tick.settings:
            data["c"] = tick.settings
        if tick.looks:
            data["l"] = tick.looks
        if tick.decision is None:
            data["d"] = None
        elif tick.decision != self.decision:
            data["d"] = list(asdict(tick.decision).values())
        self.decision = tick.decision
        for short, value in (("p", tick.pressed), ("b", tick.bodies), ("x", int(tick.killed))):
            if value:
                data[short] = value
        self._line(data)

    def close(self) -> None:
        self.file.close()


def _lines(path: Path) -> Iterator[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        try:
            for line in f:
                yield json.loads(line)
        except (EOFError, ValueError, zlib.error):
            return  # the end was never written


def read(path: Path) -> tuple[dict, Iterator[Tick | Pause | Note]]:
    """The header and the events. `path` may also be the session's folder."""
    path = Path(path)
    lines = _lines(path / FILE if path.is_dir() else path)
    header = next(lines, {})
    if header.get("format") != FORMAT:
        raise ValueError(f"{path} is not a recording this version can read")
    return header, _events(lines)


def _events(lines) -> Iterator[Tick | Pause | Note]:
    state, keys, decision = {"hp": 0.0, "mana": 0.0, "target_hp": 0.0}, {}, None
    known = {f.name for f in fields(State)}
    for data in lines:
        ms = data["t"]
        if "pause" in data:
            yield Pause(ms, data["pause"], data["blind"])
        elif "log" in data or "problem" in data:
            kind = "log" if "log" in data else "problem"
            yield Note(ms, data[kind], kind, data.get("pictures", []))
        else:
            for name, value in data.get("s", {}).items():
                if name == "ready":
                    value = frozenset(value)
                elif name == "pose" and value is not None:
                    value = Pose(*value)
                if name in known:  # a field a later version dropped
                    state[name] = value
            keys = data.get("k", keys)
            if "d" in data:
                decision = Decision(*data["d"]) if data["d"] is not None else None
            yield Tick(ms, State(**state), keys, decision, data.get("p"), data.get("l", []),
                       data.get("b", 0), bool(data.get("x")), data.get("c"))
