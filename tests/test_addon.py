"""The real addon, painted to an image and read back by the real decoder."""
import re

import pytest

from priestbot import protocol
from priestbot.protocol import BridgeNotFound, ScreenReader, decode
from wow_sim import ADDON, SLOT_KEYS, Game


def lua_table(name):
    text = ADDON.read_text(encoding="utf-8")
    return text[text.index(f"local {name} = {{"):].split("\n}", 1)[0]


def test_tables_match_the_addon():
    assert tuple(re.findall(r"'(\w+)'", lua_table("ACTIONS"))) == protocol.ACTIONS
    fields = re.findall(r"\{'(\w+)', (\w+)\}", lua_table("FIELDS"))
    assert tuple((n, 12 if b == "COOLDOWN_ACTIONS" else int(b)) for n, b in fields) == protocol.FIELDS
    keys = re.findall(r"""'((?:\\.|[^'\\])+)'|"(')\"""", lua_table("KEYS"))
    assert tuple((a or b).replace("\\\\", "\\").lower() for a, b in keys) == protocol.KEYS
    assert sum(b for _, b in protocol.FIELDS) <= protocol.TILE_COUNT * 3


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0, 2.25])
def test_read_back(scale):
    game = Game()
    game.hp, game.mana = .75, .5
    game.press("tab")
    game.advance(.05)
    state, _ = decode(game.screenshot(scale))
    assert state.hp == pytest.approx(.75, abs=.01)
    assert state.mana == pytest.approx(.5, abs=.01)
    assert state.target_hp == pytest.approx(1, abs=.01)
    assert (state.target_exists, state.target_dead, state.target_attackable) == (True, False, True)
    assert (state.shadowform, state.inner_fire, state.combat) == (False, False, False)
    assert state.target_seq == 1 and state.ready == set(protocol.COOLDOWN_ACTIONS)


def test_keys_are_found_on_the_action_bar():
    game, found = Game(), {}
    for _ in range(200):
        game.advance(.04)
        state, _ = decode(game.screenshot())
        found[state.key_action] = state.key
    assert found["mind_blast"] == SLOT_KEYS[0] and found["wand"] == "="
    assert found["next_target"] == "tab" and found["drink"] is None


def test_covered_strip_is_rejected():
    game = Game()
    game.advance(.05)
    image = game.screenshot()
    image[440:455, 720:760] = 255
    with pytest.raises(BridgeNotFound):
        decode(image)
    with pytest.raises(BridgeNotFound):
        decode(image * 0)


def test_an_older_addon_asks_for_a_reload(monkeypatch):
    """After an update WoW keeps the old addon, with other fields, until /reload."""
    game = Game()
    game.advance(.05)
    image = game.screenshot()
    monkeypatch.setattr(protocol, "PROTOCOL", protocol.PROTOCOL + 1)
    monkeypatch.setattr(protocol, "FIELDS", tuple(f for f in protocol.FIELDS if f[0] != "target_loot"))
    with pytest.raises(BridgeNotFound, match="/reload"):
        decode(image)


@pytest.mark.parametrize("key, hidden", [("1", False), ("1", True), ("2", False), ("2", True)])
def test_global_cooldown_length(key, hidden):
    """1.5 s from the press. Mind Blast also casts for 1.5 s, so no wait is left after it."""
    game = Game(latency=.05, hide_cooldowns=hidden)
    game.press("tab")
    game.advance(.05)
    game.press(key)
    busy = 0
    for _ in range(250):
        game.advance(.01)
        state, _ = decode(game.screenshot())
        if state.gcd or state.casting:
            busy = game.now - 100.05
    assert busy == pytest.approx(1.53, abs=.07)


def test_a_failed_key_press_does_not_end_a_channel():
    """Up to 0.26 any failed press during a cast made the bot think it was free."""
    game = Game()
    game.press("tab")
    game.press("3")  # Mind Flay reports success as the channel begins
    game.advance(.1)
    game.advance(1.6)
    game.event("UNIT_SPELLCAST_FAILED", "Shadow Word: Pain")
    game.advance(.05)
    state, _ = decode(game.screenshot())
    assert state.channeling and not state.gcd and state.error == "failed"


def test_screen_reader_follows_the_strip_when_it_moves():
    game, grabs = Game(), []

    class Screen:
        monitors = [{"left": -100, "top": 0, "width": 1100, "height": 600}]
        at = (700, 400)
        tooltip = False

        def grab(self, area):
            grabs.append(area["width"])
            image = game.screenshot(at=self.at)
            if self.tooltip:  # its health bar covers the top of the strip, as in a real recording
                image[self.at[1] - 200:self.at[1] + 7, self.at[0] - 50:self.at[0] + 170] = (20, 200, 20)
            x, y = area["left"] + 100, area["top"]
            part = image[y:y + area["height"], x:x + area["width"]]
            return part[:, :, [2, 1, 0]]
    screen = Screen()
    reader = ScreenReader(screen)
    game.advance(.05)
    reader.read(), reader.read()
    assert grabs == [1100, 168]  # the whole desktop once, then only the strip
    screen.tooltip = True
    game.advance(.05)
    assert reader.read().hp == 1 and grabs[2:] == [168]
    screen.tooltip = False
    screen.at = (300, 100)
    assert reader.read().hp == 1


def test_weakened_soul_counts_as_shielded():
    game = Game()
    lua = game.lua
    for name, expected in (("Weakened Soul", True), ("Power Word: Shield", True), ("Renew", False)):
        lua.globals().AuraUtil.FindAuraByName = lua.eval(
            f"function(name, unit, filter) if name == '{name}' and filter == "
            f"'{'HARMFUL' if name == 'Weakened Soul' else 'HELPFUL'}' then return name end end")
        game.advance(.1)
        assert decode(game.screenshot(), None)[0].shield is expected


def test_the_marker_leaves_a_reused_nameplate():
    """WoW gives a nameplate's inner frame to another enemy. The marker must not go with it."""
    from wow_sim import World
    game = World([(20, 0)])
    game.press("tab")
    game.fire("NAME_PLATE_UNIT_ADDED")
    marks = lambda: [w for w in game.lua.globals().frames.values() if w.kind == "Texture" and w.parent.plate and w.shown]
    assert len(marks()) == 3
    game.plate.UnitFrame = None
    game.fire("NAME_PLATE_UNIT_REMOVED")
    assert marks() == []


def test_shadowform_on_the_stance_bar():
    game = Game()
    lua = game.lua.globals()
    lua.other = lua.GetBindingKey
    lua.GetBindingKey = game.lua.eval("function(c) if c == 'SHAPESHIFTBUTTON1' then return 'CTRL-F1' end "
                                      "if c == 'ACTIONBUTTON9' then return nil end return other(c) end")
    game.fire("UPDATE_BINDINGS")
    found = {}
    for _ in range(200):
        game.advance(.04)
        state, _ = decode(game.screenshot())
        found[state.key_action] = state.key
    assert found["shadowform"] == "ctrl+f1"
