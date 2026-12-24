"""Settings, key names, installer files, background keys and lost telemetry."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from priestbot import __version__, install_core
from priestbot.background_input import GameWindow, post_game_key
from priestbot.bot import Bot, KeyMap
from priestbot.config import Config
from priestbot.keybindings import ACTION_LABELS, normalize_binding
from priestbot.protocol import ACTIONS, KEYS, BridgeNotFound, State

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
