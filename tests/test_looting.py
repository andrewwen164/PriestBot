"""Looting in the simulated game, with the real addon and its rules."""
import pytest

from priestbot.config import Config
from test_rotation import play
from wow_sim import Game

LOOT = [("coin", 0), ("Ruined Pelt", 0), ("Linen Cloth", 1), ("Green Belt", 2), ("Quest Paw", 1), ("Recipe: Stew", 1)]


@pytest.mark.parametrize("latency", [.05, .4])
@pytest.mark.parametrize("drop_target", [False, True])
def test_takes_only_what_the_rules_allow(latency, drop_target):
    cfg = Config(loot_items=["linen cloth", "contains:recipe"])
    game = Game(latency=latency, rules=cfg, loot=LOOT, drop_target=drop_target)
    play(game, 90, cfg=cfg)
    assert game.kills >= 3 and game.bad_interacts == 0 and game.early == []
    assert game.taken[:5] == ["coin", "Linen Cloth", "Green Belt", "Quest Paw", "Recipe: Stew"]
    assert len(game.taken) >= 5 * (game.kills - 1)


def test_looting_switched_off():
    cfg = Config(loot=False)
    game = Game(rules=cfg, loot=LOOT)
    play(game, 60, cfg=cfg)
    assert game.taken == [] and game.window is None and game.kills >= 2


def test_full_bags_do_not_stop_the_fight():
    cfg = Config()
    game = Game(rules=cfg, loot=LOOT, bags_full=True)
    bot = play(game, 90, cfg=cfg)
    assert game.kills >= 3 and game.window is None
    assert sum("bags" in str(v) for k, v in bot.out if k == "log") == 1


def test_corpse_out_of_reach_is_left_behind():
    cfg = Config()
    game = Game(rules=cfg)  # interacting does nothing
    play(game, 60, cfg=cfg)
    assert game.kills >= 2
