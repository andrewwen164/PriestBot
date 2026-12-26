"""Looting in the simulated game, with the real addon and its rules."""
import pytest

from priestbot.config import Config
from test_rotation import play
from wow_sim import Game, World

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


@pytest.mark.parametrize("full", [True, "silent"])
def test_full_bags_still_get_the_money_of_every_kill(full):
    """Seen in a real recording: after one full bag, five kills were not looted at all."""
    cfg = Config()
    game = Game(rules=cfg, loot=[("Green Belt", 2), ("Quest Paw", 1), ("coin", 0)], bags_full=full)
    bot = play(game, 120, cfg=cfg)
    assert game.kills >= 4 and game.window is None
    assert set(game.taken) == {"coin"} and len(game.taken) >= game.kills - 1
    assert sum("bags" in str(v) for k, v in bot.out if k == "log") == 1


def test_corpse_out_of_reach_is_left_behind():
    cfg = Config()
    game = Game(rules=cfg)  # interacting does nothing
    play(game, 60, cfg=cfg)
    assert game.kills >= 2


def test_an_item_the_client_hides_is_looked_up_or_reported():
    cfg = Config()
    game = Game(rules=cfg, loot=[("Blue Ring", "hidden"), ("coin", 0)])
    game.item_info = {"Blue Ring": 3}
    bot = play(game, 40, cfg=cfg)
    assert "Blue Ring" in game.taken and not any("left behind" in str(v) for _, v in bot.out)
    game = Game(rules=cfg, loot=[("Blue Ring", "hidden"), ("coin", 0)])
    bot = play(game, 40, cfg=cfg)
    assert "coin" in game.taken and "Blue Ring" not in game.taken
    assert any("left behind" in str(v) for _, v in bot.out)


def test_wow_auto_loot_stays_off_while_the_rules_are_on():
    game = Game(rules=Config())
    assert game.auto_loot == "0"
    game.auto_loot = "1"
    game.fire("CVAR_UPDATE", "autoLootDefault", "1")
    assert game.auto_loot == "0"
    assert Game(rules=Config(loot=False)).auto_loot == "1"


@pytest.mark.parametrize("click_to_move", [True, False])
@pytest.mark.parametrize("latency", [.05, .3])
@pytest.mark.parametrize("spot", [(28, 0), (-22, 12), (3, 0)])
def test_walks_to_the_body(click_to_move, latency, spot):
    """The enemy dies where it stood. If WoW does not walk there, the bot does."""
    cfg = Config()
    game = World([spot], rules=cfg, loot=LOOT, click_to_move=click_to_move, latency=latency)
    play(game, 60, cfg=cfg, motor=game)
    assert game.kills == 1 and "Green Belt" in game.taken
    assert not game.held and game.cvars["autoInteract"] == "0"  # the player's own setting is back


def test_does_not_walk_to_the_body_when_switched_off():
    cfg = Config(loot_walk=False)
    game = World([(28, 0)], rules=cfg, loot=LOOT)
    play(game, 60, cfg=cfg, motor=game)
    assert game.kills == 1 and game.taken == [] and game.path == []


@pytest.mark.parametrize("click_to_move", [True, False])
def test_a_body_behind_a_wall_is_left_behind(click_to_move):
    cfg = Config()
    game = World([(28, 0), (-20, 3)], walls=[(12, 0, 4)], rules=cfg, loot=LOOT, click_to_move=click_to_move)
    play(game, 120, cfg=cfg, motor=game)
    assert game.kills == 2 and not game.held and game.going_to is None


@pytest.fixture
def on_the_way():
    """A bot and its game, stopped while WoW walks to the body."""
    cfg = Config()
    game = World([(29, 0)], rules=cfg, loot=LOOT)
    bot = play(game, 1, cfg=cfg, motor=game)
    while not (game.going_to and game.x > 6):
        assert game.now < 200
        steps(game, bot, 1)
    return game, bot


def steps(game, bot, count):
    for _ in range(count):
        game.advance(.05)
        bot.step()


def test_an_attack_on_the_way_to_the_body_stops_the_walk(on_the_way):
    game, bot = on_the_way
    game.combat = True
    steps(game, bot, 8)
    assert game.going_to is None


def test_stopping_the_bot_stops_the_walk(on_the_way):
    game, bot = on_the_way
    bot.stop.set()
    bot.run()
    assert game.going_to is None


@pytest.mark.parametrize("latency", [.05, .3])
def test_goes_back_to_bodies_left_during_a_chain_of_attacks(latency):
    """Seen in a real recording: three of nine bodies were left when the next enemy attacked."""
    cfg = Config()
    game = World([(26, 6)], rules=cfg, loot=LOOT, ambush=2, latency=latency)
    play(game, 300, cfg=cfg, motor=game)
    assert game.kills == 3 and game.bodies == []
    assert game.cvars["SoftTargetInteract"] == "1" and game.cvars["autoInteract"] == "0" and not game.held


def test_without_the_interact_key_old_bodies_are_left_soon():
    cfg = Config()
    game = World([(26, 6)], rules=cfg, loot=LOOT, ambush=5, soft=False)
    bot = play(game, 300, cfg=cfg, motor=game)
    assert game.kills == 6 and bot.engine.looter.misses == 3
    assert not bot.engine.looter.waiting and not game.held


def test_an_empty_body_is_not_walked_to():
    cfg = Config()
    game = World([(28, 0)], rules=cfg)
    play(game, 60, cfg=cfg, motor=game)
    assert game.kills == 1 and game.path == []
