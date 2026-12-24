"""Settings, key names, installer files, background keys and lost telemetry."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

from priestbot import __version__, install_core
from priestbot import notify
from priestbot.background_input import GameWindow, post_game_key
from priestbot.bot import Bot, KeyMap, Watcher
from priestbot.config import Config
from priestbot.keybindings import ACTION_LABELS, binding_from_event, normalize_binding
from priestbot.loot import apply_rules, parse_items, signature
from priestbot.protocol import ACTIONS, KEYS, BridgeNotFound, State
from priestbot.setup_check import DONE, TODO, WARNING, Setup, addon_is_current, next_step, steps

ROOT = Path(__file__).resolve().parents[1]


def test_old_settings_are_backed_up_and_only_safe_ones_kept(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"allowed_processes": ["x.exe"], "heal_below": .6, "keys": {"pain": "3"}}))
    cfg = Config.load(path)
    assert (cfg.allowed_processes, cfg.heal_below, cfg.keys) == (["x.exe"], .30, {})
    assert (tmp_path / "config.before-1.0.json").exists()
    cfg.keys = {"pain": "e"}
    cfg.save(path)
    assert Config.load(path) == cfg


def test_every_key_the_addon_can_report_is_valid():
    assert set(ACTION_LABELS) == set(ACTIONS)
    for key in KEYS:
        assert normalize_binding(key) == key
        assert normalize_binding("shift+" + key) == "shift+" + key


def test_typed_keys_win_over_found_keys():
    keys = KeyMap({"pain": "e"})
    keys.learn(State(1, 1, 0, key_action="pain", key="3"))
    keys.learn(State(1, 1, 0, key_action="heal", key="alt+tab"))
    assert keys.all() == {"pain": "e"}


def test_release_zip(tmp_path):
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "build_release.py"), str(tmp_path)],
                         capture_output=True, text=True, check=True).stdout.strip()
    version, files = install_core.inspect_zip(Path(out))
    assert version == __version__ == install_core.APP_VERSION
    assert not any(name.startswith("tests/") for name in files)
    toc = (ROOT / "addons/PriestBridge/PriestBridge.toc").read_text()
    assert f"## Version: {version}" in toc


def test_addon_install_backs_up_the_old_one(tmp_path):
    addons = tmp_path / "AddOns"
    (addons / "PriestBridge").mkdir(parents=True)
    (addons / "PriestBridge" / "PriestBridge.lua").write_text("old")
    source = ROOT / "addons" / "PriestBridge"
    assert install_core.copy_addon(source, addons, tmp_path / "backup")
    assert not install_core.copy_addon(source, addons, tmp_path / "backup")
    assert [p.read_text() for p in (tmp_path / "backup").rglob("*.lua")] == ["old"]


@pytest.mark.parametrize("name", ["../config.json", "config.json", "addons/Other/x.lua", "/a.py", "C:/x.py"])
def test_unexpected_release_paths_are_refused(name):
    assert not install_core.allowed_release_path(name)


def test_background_keys_are_released_in_order():
    sent = []

    class Api:
        valid = staticmethod(lambda target: True)
        scan_code = staticmethod(lambda vk: 1)
        post = staticmethod(lambda hwnd, msg, vk, param: sent.append((msg, vk)))
    window = GameWindow(1, 2, "wow.exe", "WoW")
    post_game_key("shift+3", window, ["wow.exe"], api=Api(), press_s=0)
    assert sent == [(0x100, 0x10), (0x100, 0x33), (0x101, 0x33), (0x101, 0x10)]


def test_a_frozen_strip_pauses_then_stops():
    now, sent = [0.0], []
    bot = Bot(Config(), lambda: State(1, 1, 0), lambda *a: sent.append(a), lambda: True,
              lambda *a: None, True, clock=lambda: now[0])
    alive = []
    for _ in range(80):
        alive.append(bot.step())
        now[0] += .5
    assert not sent and alive[0] and not alive[-1]


def test_a_covered_strip_sends_nothing():
    def missing():
        raise BridgeNotFound("gone")
    bot = Bot(Config(), missing, lambda *a: pytest.fail("pressed a key"), lambda: True,
              lambda *a: None, True)
    assert bot.step()


def test_loot_and_discord_settings_come_back_from_the_backup(tmp_path):
    """1.0.0 dropped them, but kept a copy of the old file."""
    old = {"enable_autoloot": True, "loot_whitelist": ["Linen Cloth"], "loot_quality": {"0": False, "1": False, "2": True},
           "enable_sector_search": True, "enable_movement": False, "use_well_fed": True,
           "patrol_route": {"points": [{"x": 1.5, "y": 2, "map_id": 4097, "facing": 1}, {"x": 9, "y": 2, "map_id": 4097}]},
           "discord_death_alerts": True, "discord_webhook_url": "secret", "keys": {"pain": "3"}}
    (tmp_path / "config.before-1.0.json").write_text(json.dumps(old))
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"version": 2, "heal_below": .4}))
    cfg = Config.load(path)
    assert (cfg.loot, cfg.loot_items, cfg.loot_quality) == (True, ["Linen Cloth"], [2])
    assert (cfg.discord_alerts, cfg.discord_webhook, cfg.heal_below, cfg.keys) == (True, "secret", .4, {})
    assert (cfg.search, cfg.walk, cfg.patrol, cfg.stat_food) == (True, False, False, True)
    assert cfg.route == {"map": 1, "points": [[1.5, 2], [9, 2]]}
    cfg.loot_items = []
    cfg.save(path)
    assert Config.load(path).loot_items == []  # only once


def test_loot_rules_text():
    assert parse_items("Linen Cloth\nlinen cloth\n 2589 \nContains: Recipe") == ["Linen Cloth", "item:2589", "contains:Recipe"]
    for bad in ("contains:", "x" * 81, "K\u00f6nig"):
        with pytest.raises(ValueError):
            parse_items(bad)
    cfg = Config(loot_items=['a"] = 1}} os.exit() --', "contains:", "\u00e9"])
    text = apply_rules("-- LOOT_RULES_BEGIN\nold\n-- LOOT_RULES_END\n", cfg)
    assert r'["a\"] = 1}} os.exit() --"] = true' in text and "old" not in text
    assert signature(cfg) != signature(Config())


def test_installed_addon_must_have_the_current_rules(tmp_path):
    root, addons = tmp_path / "app", tmp_path / "AddOns"
    (root / "addons").mkdir(parents=True)
    addons.mkdir()
    shutil.copytree(ROOT / "addons" / "PriestBridge", root / "addons" / "PriestBridge")
    install_core.save_settings(root, {"addons_dir": str(addons)})
    assert not addon_is_current(root)
    assert install_core.install_addon_for_user(root)
    assert addon_is_current(root)
    Config(loot_items=["Silk Cloth"]).save(root / "config.json")
    assert not addon_is_current(root)


STILL = Config(loot=False, search=False, walk=False)


def test_setup_checklist():
    keys = dict.fromkeys(ACTIONS, "x")
    assert next_step(steps(Setup(), STILL)).title == "Open WoW"
    assert next_step(steps(Setup(True, False, "gone"), STILL)).command == "install_addon"
    assert "/reload" in next_step(steps(Setup(True, True, "gone"), STILL)).detail
    assert [s.state for s in steps(Setup(True, True, None, keys), Config(search=False, walk=False))] == [DONE] * 3
    assert steps(Setup(True, True, None, keys, False), STILL)[1].state == WARNING
    del keys["shadowform"]
    assert "Shadowform" in steps(Setup(True, True, None, keys), STILL)[2].title
    assert steps(Setup(True, True, None, keys), Config(loot=False, search=False, walk=False, disabled=["shadowform"]))[2].state == DONE
    keys = {a: "x" for a in ACTIONS if a != "interact"}
    assert "Interact" in steps(Setup(True, True, None, keys), Config(search=False, walk=False))[2].detail
    keys = {a: "x" for a in ACTIONS if a != "forward"}
    assert "Move Forward" in steps(Setup(True, True, None, keys), Config())[2].detail
    assert "nameplates" in steps(Setup(True, True, None, keys, True, False), Config())[3].title
    assert next_step(steps(Setup(True, True, None, keys), Config(patrol=True))).command == "show_moving"
    del keys["next_target"]
    assert steps(Setup(True, True, None, keys), STILL)[2].state == TODO


def test_watcher_collects_keys_and_notices_a_lost_addon():
    now, states = [0.0], [State(1, 1, 0, key_action=a, key="3", heartbeat=i, loot_rules=5) for i, a in enumerate(ACTIONS)]

    def read():
        if not states:
            raise BridgeNotFound("gone")
        return states.pop(0)
    watcher = Watcher(Config(), read, lambda: True, lambda: True, lambda: 5, clock=lambda: now[0])
    for _ in ACTIONS:
        assert watcher.setup.keys is None
        watcher.look()
        now[0] += .1
    assert set(watcher.setup.keys) == set(ACTIONS) and watcher.setup.rules_loaded
    watcher.look()
    assert watcher.setup.problem == "gone" and watcher.state is None


@pytest.mark.parametrize("event, key", [
    (("exclam", 49, 1, True), "shift+1"), (("Tab", 9, 0, True), "tab"), (("underscore", 0xBD, 1, True), "shift+-"),
    (("Shift_L", 16, 1, True), None), (("q", 24, 4, False), "ctrl+q")])
def test_pressing_a_key_to_choose_it(event, key):
    assert binding_from_event(*event) == key


def test_only_discord_webhooks_are_contacted():
    good = "https://discord.com/api/webhooks/123/abcdefghijklmnop"
    assert notify.valid_webhook(good)
    for bad in ("http" + good[5:], good.replace("discord.com", "discord.com.evil.io"), good + "/../x", good + "?a=b", ""):
        assert not notify.valid_webhook(bad)
        with pytest.raises(ValueError):
            notify.send(bad, "x")
    failed = []
    notify.send_in_background("bad-secret", "x", failed.append)
    for _ in range(100):
        time.sleep(.01)
        if failed:
            break
    assert failed and "secret" not in failed[0]


def test_death_is_reported_only_when_playing():
    for live in (True, False):
        out = []
        states = iter([State(1, 1, 0, key_action=a, heartbeat=i) for i, a in enumerate(ACTIONS)]
                      + [State(0, 1, 0, player_dead=True, heartbeat=99)])
        bot = Bot(Config(), lambda: next(states), lambda *a: None, lambda: True, lambda k, v: out.append(k), live)
        while bot.step():
            pass
        assert ("died" in out) == live
