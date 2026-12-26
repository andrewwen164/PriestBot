"""Searching, walking and patrolling on a simulated map."""
from math import hypot

import numpy as np
import pytest

from priestbot.config import Config
from priestbot.motor import find_marker
from priestbot.patrol import Follower, Recorder, angle_to
from priestbot.protocol import Pose
from test_rotation import play
from wow_sim import World

ROUTE = {"map": 530, "points": [[x, 0.0] for x in range(0, 61, 2)] + [[60.0, y] for y in range(2, 61, 2)]}


def text(bot):
    return " | ".join(str(v) for k, v in bot.out if k in ("log", "status"))


@pytest.mark.parametrize("spot", [(38, 0), (-38, 0), (0, -38), (-25, 28), (20, 5)])
@pytest.mark.parametrize("latency", [.05, .3])
def test_finds_and_walks_to_an_enemy(spot, latency):
    game = World([spot], latency=latency)
    play(game, 60, motor=game)
    assert game.kills == 1 and "refused" not in [s for _, s in game.log]
    assert hypot(game.x, game.y) < 14  # only as far as needed
    assert not game.held and game.early == [] and game.clipped == 0


def test_works_without_a_readable_position():
    game = World([(-38, 5)], show_position=False)
    play(game, 60, motor=game)
    assert game.kills == 1


def test_stays_put_when_walking_is_off():
    game = World([(38, 0), (-20, 0)])
    play(game, 60, cfg=Config(walk=False), motor=game)
    assert game.path == [] and game.kills == 1  # the one in reach, found by turning


def test_never_moves_in_practice_or_without_a_motor():
    for options in ({"live": False}, {"motor": None}):
        game = World([(38, 0)])
        play(game, 20, **{"motor": game, **options})
        assert game.path == [] and game.facing == 0


def test_gives_up_on_an_enemy_behind_a_wall():
    game = World([(38, 0), (-20, 3)], walls=[(12, 0, 8)])
    bot = play(game, 60, motor=game)
    assert game.kills == 1 and game.jumped >= 3
    assert "Cannot reach this enemy" in text(bot) and not game.held


def test_patrol_goes_back_and_forth_and_fights_on_the_way():
    game = World([(60, 85), (95, 20)])
    play(game, 150, cfg=Config(patrol=True, route=ROUTE), motor=game)
    assert game.kills == 2
    corner = [p for p in game.path if hypot(p[0] - 60, p[1] - 60) < 4]
    assert corner and game.path[-1] != corner[-1]
    assert min(hypot(x, y) for x, y in game.path[game.path.index(corner[0]):]) < 5  # came back


def test_patrol_stays_close_to_the_route():
    game = World()
    play(game, 60, cfg=Config(patrol=True, route=ROUTE, search=False), motor=game)
    assert len(game.path) > 3000
    away = max(min(hypot(x - p[0], y - p[1]) for p in ROUTE["points"]) for x, y in game.path)
    assert away < 3


@pytest.mark.parametrize("change, message", [
    ({"walls": [(20, 0, 5)]}, "Something blocks your patrol route"),
    ({"show_position": False}, "does not show your position"),
    ({"route": {}}, "Record a patrol route first"),
    ({"route": {**ROUTE, "map": 1}}, "another zone"),
    ({"route": {"map": 530, "points": [[500, 0], [520, 0]]}}, "too far"),
])
def test_patrol_stops_with_a_reason(change, message):
    route = change.pop("route", ROUTE)
    game = World(**change)
    bot = play(game, 60, cfg=Config(patrol=True, route=route), motor=game)
    assert message in text(bot) and "Stopped" in text(bot)


def test_walking_key_is_released_whatever_happens():
    game = World()
    bot = play(game, 12, cfg=Config(patrol=True, route=ROUTE, search=False), motor=game)
    assert game.held == {"w"}
    bot.focused = lambda: False
    bot.step()
    assert not game.held
    bot.focused = lambda: True
    for _ in range(40):
        game.advance(.05)
        bot.step()
    assert game.held == {"w"}
    bot.stop.set()
    bot.run()
    assert not game.held


def test_recording_a_route():
    recorder = Recorder()
    for x in range(0, 30):
        recorder.add(Pose(float(x), 0, 5, 0))
    route = recorder.finish()
    assert route["map"] == 5 and len(route["points"]) == 15
    with pytest.raises(ValueError, match="jumped"):
        recorder.add(Pose(90, 0, 5, 0))
    with pytest.raises(ValueError, match="zone"):
        recorder.add(Pose(30, 0, 6, 0))
    with pytest.raises(ValueError, match="too short"):
        Recorder().finish()


def test_route_directions():
    assert angle_to(Pose(0, 0, 1, 0), 0, 5) == pytest.approx(1.571, abs=.01)  # y is to the left
    follower = Follower({"map": 1, "points": [[x, 0] for x in range(0, 21, 2)]})
    assert follower.aim(Pose(0, 0, 1, 0)) == (4, 0)
    assert follower.aim(Pose(3, 0, 1, 0)) == (6, 0)  # looks a little ahead
    for x in range(4, 21):
        goal = follower.aim(Pose(x, 0, 1, 0))
    assert goal[0] < 20 and follower.step == -1  # turned around at the end


def test_marker_must_be_unique():
    image = np.zeros((600, 900, 3), dtype=np.uint8)

    def paint(x):
        for i, color in enumerate(((0, 235, 173), (255, 56, 204), (255, 201, 36))):
            image[100:108, x + i * 12:x + i * 12 + 8] = color
    assert find_marker(image) is None
    paint(300)
    assert find_marker(image) == pytest.approx(316 / 900, abs=.002)
    paint(600)
    assert find_marker(image) is None


def test_turns_to_an_enemy_that_attacks_from_behind():
    game = World([(-8, 0)])
    game.combat = True
    bot = play(game, 40, motor=game)
    assert game.kills == 1 and game.path == [], text(bot)
