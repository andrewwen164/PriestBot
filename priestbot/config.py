"""User settings, stored in config.json next to the app."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
import json
from pathlib import Path
import shutil

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.json"
CONFIG_VERSION = 2


@dataclass
class Config:
    version: int = CONFIG_VERSION
    allowed_processes: list[str] = field(
        default_factory=lambda: ["wow.exe", "wowclassic.exe", "wowt.exe", "wowb.exe"])
    input_mode: str = "foreground"  # foreground | background
    disabled: list[str] = field(default_factory=list)  # spells switched off in the app
    keys: dict[str, str] = field(default_factory=dict)  # only keys typed in by hand
    # All thresholds are fractions of the full bar.
    shield_every_pull: bool = True
    shield_below: float = 0.50     # emergency Power Word: Shield
    heal_below: float = 0.30       # leave Shadowform and Flash Heal if Shield is not available
    vampiric_below: float = 0.90   # Vampiric Embrace only when there is something to heal
    conserve_mana: float = 0.30    # below this: Shadow Word: Pain and wand only
    wand_finish_below: float = 0.20  # finish the mob with the wand
    death_below: float = 0.10      # Shadow Word: Death costs 30% health if it does not kill
    rest_mana_below: float = 0.35
    rest_health_below: float = 0.50
    rest_until: float = 0.85
    pain_duration_s: float = 24.0  # 18 without Improved Shadow Word: Pain

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        names = {f.name for f in fields(cls)}
        if data.get("version") != CONFIG_VERSION:
            # Before 1.0 every other setting tuned a rotation that no longer exists.
            names = {"allowed_processes", "input_mode"}
        cfg = cls(**{k: v for k, v in data.items() if k in names})
        cfg.version = CONFIG_VERSION
        if cfg.input_mode not in ("foreground", "background"):
            cfg.input_mode = "foreground"
        return cfg

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "Config":
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != CONFIG_VERSION:
            shutil.copy2(path, path.with_name("config.before-1.0.json"))
        return cls.from_dict(data)

    def save(self, path: Path = CONFIG_PATH) -> None:
        path.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")
