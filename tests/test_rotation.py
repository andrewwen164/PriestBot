"""The whole bot playing the simulated game: addon, decoder, engine, keys."""
import pytest

from priestbot.bot import Bot
from priestbot.config import Config
from priestbot.protocol import decode
from wow_sim import Game


def play(game, seconds, live=True, lag=.05, cfg=None, motor=None):
    """Run the bot at a realistic pace. `lag` is the time between two looks."""
    out, marker = [], [None]

    def read():
        state, marker[0] = decode(game.screenshot(), marker[0])
        return state
    bot = Bot(cfg or Config(), read, lambda action, key: game.press(key), lambda: True,
              lambda kind, value: out.append((kind, value)), live, clock=lambda: game.now, motor=motor)
    bot.out = out
    end = game.now + seconds
    while game.now < end:
        for _ in range(round(lag / .01)):
            game.advance(.01)
        if not bot.step():
            break
    return bot


@pytest.mark.parametrize("latency", [.03, .15, .4])
@pytest.mark.parametrize("hidden", [False, True])
def test_never_presses_during_a_global_cooldown_or_cuts_mind_flay(latency, hidden):
    game = Game(latency=latency, hide_cooldowns=hidden, hide_spell_ids=hidden)
    play(game, 120)
    assert game.early == []
    assert game.clipped == 0
    assert game.kills >= 3


def test_no_time_is_wasted_between_spells():
    game = Game()
    play(game, 25)
    start = next(i for i, (_, s) in enumerate(game.log) if s == "Mind Blast")
    fight = game.log[start:start + 5]
    busy = {"Mind Blast": 1.58, "Mind Flay": 3.08}  # cast or channel plus latency
    gaps = [b[0] - a[0] - busy.get(a[1], 1.5) for a, b in zip(fight, fight[1:])]
    assert max(gaps) <= .12, (fight, gaps)


def test_order_of_a_pull():
    game = Game(mob_damage=0)
    play(game, 30)
    spells = [s for _, s in game.log]
    assert spells[:8] == ["Shadowform", "Inner Fire", "Power Word: Fortitude",
                          "Power Word: Shield", "Mind Blast", "Shadow Word: Pain",
                          "Devouring Plague", "Mind Flay"]


def test_shadowform_is_left_only_to_heal():
    game = Game(mob_damage=.06)
    play(game, 60, cfg=Config(disabled=["shield"], heal_below=.5))
    assert "Flash Heal" in [s for _, s in game.log]  # the simulator fails if cast in Shadowform
    assert game.early == []


def test_test_mode_presses_nothing():
    game = Game()
    bot = play(game, 5, live=False)
    assert game.log == []
    assert ("log", "Would press Shadowform [9]: Shadowform is missing") in bot.out


def test_dead_keyboard_stops_the_bot():
    game = Game()
    game.press("tab")
    game.press = lambda key: None
    bot = play(game, 60)
    assert ("log", "Stopped: WoW is not reacting to key presses") in bot.out
