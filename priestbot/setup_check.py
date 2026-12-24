"""Works out what the player still has to do before the bot can start."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .install_core import load_settings, rendered_addon
from .keybindings import ACTION_LABELS

CORE_SPELLS = ("shadowform", "mind_blast", "pain", "mind_flay")
DONE, WARNING, TODO, WAITING = "done", "warning", "todo", "waiting"


@dataclass(frozen=True)
class Step:
    title: str
    detail: str
    state: str
    button: str | None = None
    command: str | None = None  # name of the App method the button runs


@dataclass(frozen=True)
class Setup:
    """What the watcher saw. `problem` is None once the addon can be read."""
    game_open: bool = False
    addon_current: bool = False
    problem: str | None = "not checked yet"
    keys: dict[str, str] | None = None  # None until the addon has sent them all
    rules_loaded: bool = True  # WoW runs the current loot rules


def addon_is_current(root: Path) -> bool:
    """True if the addon in the WoW folder is the one that came with this app."""
    target = Path(load_settings(root)["addons_dir"]) / "PriestBridge"
    try:
        return all((target / name).read_bytes() == content for name, content in rendered_addon(root).items())
    except OSError:
        return False


def steps(s: Setup, disabled: list[str], loot: bool = False) -> list[Step]:
    working = s.problem is None
    game = (Step("WoW is open", "", DONE) if s.game_open or working else
            Step("Open WoW", "Log in to your priest and keep the game window visible.", TODO))
    if working and not s.addon_current:
        addon = Step("Update the WoW addon", "Your loot rules or the addon itself have changed.",
                     WARNING, "Install addon", "install_addon")
    elif working and not s.rules_loaded:
        addon = Step("Load your new loot rules", "Type /reload in the WoW chat.", WARNING)
    elif working:
        addon = Step("The addon is working", "", DONE)
    elif not s.addon_current:
        addon = Step("Install the WoW addon", "PriestBridge lets PriestBot see your health, mana and cooldowns.",
                     TODO, "Install addon", "install_addon")
    elif not s.game_open:
        addon = Step("The addon is installed", "It is checked once WoW is open.", WAITING)
    else:
        addon = Step("Load the addon in WoW",
                     "Type /reload in the WoW chat. Keep the small coloured strip in the corner uncovered.", TODO)
    if not working or s.keys is None:
        keys = Step("Find your spell keys", "This happens by itself once the addon is working.", WAITING)
    else:
        missing = [a for a in CORE_SPELLS if a not in s.keys and a not in disabled]
        needed = {"last_target": "Target Last Target", "interact": "Interact With Target"} if loot else {}
        no_loot = [name for action, name in needed.items() if action not in s.keys]
        if "next_target" not in s.keys and "next_target" not in disabled:
            keys = Step("Set a target key", "WoW needs a key for Target Nearest Enemy, usually Tab.",
                        TODO, "Open spells", "show_spells")
        elif missing:
            names = " and ".join([", ".join(ACTION_LABELS[a] for a in missing[:-1])] * (len(missing) > 1)
                                 + [ACTION_LABELS[missing[-1]]])
            keys = Step(f"No key for {names}", "Put it on an action bar slot that has a key. The bot skips it until then.",
                        WARNING, "Open spells", "show_spells")
        elif no_loot:
            keys = Step("Set the looting keys", f"In WoW's key bindings, choose a key for {' and '.join(no_loot)}.",
                        WARNING, "Open spells", "show_spells")
        else:
            keys = Step("Your spell keys were found", "", DONE)
    return [game, addon, keys]


def next_step(items: list[Step]) -> Step | None:
    return next((step for step in items if step.state == TODO), None)
