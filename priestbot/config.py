"""User settings, stored in config.json next to the app."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
import json
from pathlib import Path
import shutil

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.json"
CONFIG_VERSION = 2
OLD_NAME = "config.before-1.0.json"


def old_extras(old: dict) -> dict:
    """Looting, Discord and movement settings from a 0.3x config, under their new names."""
    renamed = {"loot": "enable_autoloot", "loot_money": "loot_take_money", "loot_quest": "loot_take_quest",
               "loot_items": "loot_whitelist", "discord_alerts": "discord_death_alerts",
               "discord_webhook": "discord_webhook_url",
               "search": "enable_sector_search", "walk": "enable_movement", "patrol": "enable_patrol",
               "scream": "use_psychic_scream", "stat_food": "use_well_fed"}
    found = {new: old[name] for new, name in renamed.items() if name in old}
    if isinstance(old.get("loot_quality"), dict):
        found["loot_quality"] = [q for q in range(6) if old["loot_quality"].get(str(q)) is True]
    points = (old.get("patrol_route") or {}).get("points")
    if points:
        found["route"] = {"map": points[0]["map_id"] % 4096, "points": [[p["x"], p["y"]] for p in points]}
    return found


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
    shield_in_fight: bool = True   # again as soon as Weakened Soul is gone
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
    search: bool = True    # turn around to find enemies
    walk: bool = True      # walk to an enemy that is out of range
    patrol: bool = False   # walk the recorded route between fights
    route: dict = field(default_factory=dict)  # {"map": id, "points": [[x, y], ...]}
    scream: bool = True    # Psychic Scream when several enemies attack
    stat_food: bool = False  # keep the Well Fed buff up
    loot: bool = True
    loot_walk: bool = True  # walk to a body that is out of reach
    loot_quality: list[int] = field(default_factory=lambda: [2, 3, 4, 5])  # green and better
    loot_money: bool = True
    loot_quest: bool = True
    loot_items: list[str] = field(default_factory=list)  # always taken, whatever the quality
    overlay: bool = False  # the small window on top of WoW
    overlay_at: list[int] = field(default_factory=list)  # [x, y] on the screen
    record: bool = True    # write each session to the recordings folder, on this PC only
    discord_alerts: bool = False
    discord_webhook: str = ""  # a password: never log it

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        names = {f.name for f in fields(cls)}
        if data.get("version") != CONFIG_VERSION:
            # Before 1.0 every other setting tuned a rotation that no longer exists.
            names = {"allowed_processes", "input_mode"}
            extras = old_extras(data)
            data = {**data, **extras}
            names |= set(extras)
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
            shutil.copy2(path, path.with_name(OLD_NAME))
        elif "walk" not in data and path.with_name(OLD_NAME).exists():
            # 1.0 and 1.1 left some of these settings behind. Pick them up now.
            old = json.loads(path.with_name(OLD_NAME).read_text(encoding="utf-8"))
            data = {**old_extras(old), **data}
        return cls.from_dict(data)

    def save(self, path: Path = CONFIG_PATH) -> None:
        path.write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")
