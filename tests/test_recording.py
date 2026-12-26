"""The flight recorder: what it writes, what it notices, and replaying it."""
from datetime import datetime
import json
from pathlib import Path

import pytest

from priestbot import engine as engine_module, flight as flight_module
from priestbot.bot import Bot
from priestbot.config import Config
from priestbot.flight import Flight, closing_line, prune, sessions, summaries
from priestbot.movement import LOOK_ANGLE, Decision
from priestbot.protocol import BridgeNotFound, State, decode
from priestbot.recording import FILE, Pause, Tick, read
from priestbot.problems import Spotter
from priestbot.replay import replay, report
from wow_sim import World


RECORDINGS = Path(__file__).parent / "recordings"


def record(folder, game, seconds, cfg=None, live=True, covered=(), marks=(), **options):
    """Play the simulated game with the recorder on. `covered` is when the strip is hidden."""
    cfg, out, marker, start = cfg or Config(), [], [None], game.now
    emit = lambda kind, value: out.append((kind, value))
    flight = Flight(folder, cfg, live, emit, **options)

    def look():
        if covered and covered[0] <= game.now - start < covered[1]:
            raise BridgeNotFound("The strip is covered.")
        state, marker[0] = decode(game.screenshot(), marker[0])
        return state
    bot = Bot(cfg, look, lambda action, key: game.press(key), lambda: True, emit, live,
              clock=lambda: game.now, motor=game, flight=flight)
    marks = list(marks)
    while game.now < start + seconds:
        for _ in range(5):
            game.advance(.01)
        if marks and game.now - start >= marks[0]:
            marks.pop(0)
            flight.mark()
        if not bot.step():
            break
    summary = flight.close()
    assert not flight.broken, out
    return summary, sessions(folder)[-1] if sessions(folder) else None, out


def kinds(summary):
    return [p["kind"] for p in summary["problems"]]


COIN = [("coin", 0)]


def test_a_good_session_has_no_problems_and_replays_exactly(tmp_path):
    game = World([(32, 0), (-18, 5), (5, 28), (5, -28)], rules=Config(), loot=COIN)
    summary, path, _ = record(tmp_path, game, 110)
    assert summary["kills"] == game.kills >= 3 and summary["problems"] == []
    assert summary["looted"] == len(game.taken) and summary["left_behind"] == 0
    result = replay(path)
    assert result.ticks > 1500 and result.different == 0 and result.guessed == 0
    assert (path / FILE).stat().st_size < 60_000  # about 2 MB an hour


def test_a_session_with_several_enemies_replays_exactly(tmp_path):
    game = World([(30, 0)], ambush=2, rules=Config(), loot=COIN, hide_spell_ids=True)
    _, path, _ = record(tmp_path, game, 90, covered=(20, 21))
    result = replay(path)
    assert result.ticks > 1000 and result.different == 0


def test_spinning_is_noticed_and_the_fixed_version_does_something_else(tmp_path, monkeypatch):
    """What 1.7.0 did: an enemy attacks, and it keeps looking around for one."""
    game = World([(20, 0)], mob_damage=.005)
    game.combat = True
    with monkeypatch.context() as old:
        old.setattr(engine_module.ShadowEngine, "_fight", lambda self, s, keys, can, engaged, now:
                    self.mover.turn(LOOK_ANGLE, now, "Looking for enemies") if now >= self.mover.settled_at
                    else Decision(None, "Looking for enemies"))
        summary, path, out = record(tmp_path, game, 20)
    assert "spinning" in kinds(summary) and any(kind == "problem" for kind, _ in out)
    result = replay(path)
    at = next(ms for ms, p in result.problems if p.kind == "spinning")
    assert any("shield" in text for d in result.near(at) for text in d.now)
    assert "PROBLEM spinning" in report(result)


def test_covered_strip_is_noticed(tmp_path):
    summary, _, _ = record(tmp_path, World([(30, 0)]), 20, covered=(5, 12))
    assert kinds(summary) == ["blind"] and 6 <= summary["time"]["paused"] <= 8


def test_old_addon_is_named():
    spotter, found = Spotter(), []
    for ms in range(0, 5000, 50):
        found += spotter.see(Pause(ms, "WoW is still running an older PriestBridge. Type /reload in WoW.", True))
    assert [p.kind for p in found] == ["old addon"]


def test_full_bags_and_unlooted_bodies_are_noticed(tmp_path):
    summary, _, _ = record(tmp_path, World([(20, 0)], rules=Config(), loot=[("Silk", 2)], bags_full=True), 60)
    assert kinds(summary) == ["bags full"]
    far = World([(28, 0)], rules=Config(), loot=COIN, click_to_move=False, walls=[(9, 0, 7)])
    summary, _, _ = record(tmp_path / "far", far, 70)
    assert "missed loot" in kinds(summary) and summary["left_behind"] == 1


def test_death_empty_bags_and_repeated_errors():
    def see(changes):
        spotter, found = Spotter(), []
        for i, (state, pressed) in enumerate(changes):
            found += spotter.see(Tick(i * 1000, State(**{"hp": 1, "mana": .2, "target_hp": 0, **state}), {}, None, pressed))
        return [p.kind for p in found]
    assert see([({}, "drink"), ({}, None), ({}, None)] * 4 + [({}, None)] * 2) == ["no drink"]
    assert see([({}, "drink"), ({"drinking": True}, None), ({}, None)] * 4) == []
    assert see([({"error": "range", "error_seq": i}, "mind_flay") for i in range(6)]) == ["same error"]


def test_marking_and_pictures(tmp_path):
    from PIL import Image
    monkey = lambda: (lambda: Image.new("RGB", (1600, 900), "red"))
    summary, path, _ = record(tmp_path, World([(30, 0)]), 15, marks=[6], open_grab=monkey)
    assert kinds(summary) == ["marked"] and summary["problems"][0]["pictures"] == ["01-marked.jpg"]
    assert Image.open(path / "01-marked.jpg").size == (1600, 900)
    assert 2 <= summary["problems"][0]["second"] <= 4  # it began when the keys were known


def test_private_settings_are_never_recorded(tmp_path):
    secret = "https://discord.com/api/webhooks/1/abcdefghijklmnop"
    _, path, _ = record(tmp_path, World([(30, 0)]), 15, cfg=Config(discord_webhook=secret))
    assert "webhook" not in json.dumps(read(path)[0]) and secret not in str(list(read(path)[1]))


def test_settings_changed_on_the_way_are_replayed(tmp_path):
    cfg = Config()
    game = World([(30, 0), (-30, 0)])
    press = game.press

    def change(key):
        cfg.shield_every_pull, cfg.disabled = False, ["pain"]
        press(key)
    game.press = change
    _, path, _ = record(tmp_path, game, 50, cfg=cfg)
    assert replay(path).different == 0


def test_a_recording_that_was_cut_off_can_be_read(tmp_path):
    _, path, _ = record(tmp_path, World([(30, 0)]), 30)
    whole = len(list(read(path)[1]))
    data = (path / FILE).read_bytes()
    (path / FILE).write_bytes(data[:len(data) // 2])
    assert 100 < len(list(read(path)[1])) < whole


def test_old_sessions_make_room_and_other_files_stay(tmp_path):
    for day in (1, 2, 3):
        folder = tmp_path / f"2026-12-0{day}_10-00-00"
        folder.mkdir()
        (folder / FILE).write_bytes(b"x" * 100)
    (tmp_path / "my notes").mkdir()
    prune(tmp_path, 250)
    assert [p.name[:10] for p in sessions(tmp_path)] == ["2026-12-02", "2026-12-03"]
    prune(tmp_path, 50, keep=tmp_path / "2026-12-03_10-00-00")
    assert len(sessions(tmp_path)) == 1 and (tmp_path / "my notes").exists()


def test_a_full_disk_does_not_stop_the_bot(tmp_path, monkeypatch):
    def full(*_):
        raise OSError("No space left")
    monkeypatch.setattr(flight_module.Writer, "write", full)
    out, game = [], World([(30, 0)])
    flight = Flight(tmp_path, Config(), True, lambda kind, value: out.append((kind, value)))
    bot = Bot(Config(), lambda: decode(game.screenshot())[0], lambda a, k: game.press(k), lambda: True,
              lambda *_: None, True, clock=lambda: game.now, flight=flight)
    for _ in range(250):
        game.advance(.05)
        assert bot.step()
    flight.close()
    assert len(out) == 1 and "recording stopped" in out[0][1] and game.log


def test_short_runs_are_not_kept_and_sessions_are_compared(tmp_path):
    assert record(tmp_path, World([(30, 0)]), 4)[0] is None and sessions(tmp_path) == []
    for hour, speed in ((10, 30), (11, 50)):
        folder = tmp_path / f"2026-12-01_{hour}-00-00"
        folder.mkdir()
        (folder / "summary.json").write_text(json.dumps(
            {"started": str(datetime(2026, 12, 1, hour)), "live": True, "minutes": 20, "kills_per_hour": speed}))
    now = {"started": "now", "live": True, "minutes": 10, "kills": 10, "kills_per_hour": 60, "looted": 9,
           "left_behind": 1, "deaths": 1, "problem_counts": {"spinning": 1}}
    assert closing_line(now, tmp_path) == ("Session: 10 min, 10 kills, 60 per hour (before: 40), 9 looted, 1 left, "
                                           "1 death, 1 problem")
    assert [s["kills_per_hour"] for s in summaries(tmp_path)] == [50, 30]


def test_a_real_attack_that_1_7_0_answered_by_spinning():
    """Forty seconds read from a video of the real game, with 1.2.0 playing."""
    events = list(read(RECORDINGS / "spinning.jsonl.gz")[1])
    spotter = Spotter()
    assert [p.kind for event in events for p in spotter.see(event)] == ["spinning"]
    engine = engine_module.ShadowEngine(Config(), lambda: None)
    wanted = [(t.ms, engine.decide(t.state, t.keys, t.ms / 1000).action) for t in events]
    attacked = next(t.ms for t in events if t.ms > 266_000 and t.state.attackers)
    assert any(action in ("shield", "mind_blast", "pain") for ms, action in wanted if attacked <= ms < attacked + 6000)
