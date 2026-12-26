"""The window opens, explains the next step, and saves what the player changes."""
import sys
from types import SimpleNamespace

import pytest

from priestbot.overlay import HotkeyFilter
from priestbot.protocol import Pose, State
from priestbot.setup_check import Setup

KEYS = {"pain": "3", "mind_blast": "q", "mind_flay": "4", "shadowform": "5", "next_target": "tab",
        "last_target": "g", "interact": "f",
        "turn": "right", "turn_left": "left", "forward": "w"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    tk = pytest.importorskip("tkinter")
    from priestbot import app as module
    monkeypatch.setattr(module, "LOG_PATH", tmp_path / "log")
    monkeypatch.setattr(module.Config, "load", classmethod(lambda cls: cls()))
    monkeypatch.setattr(module.Config, "save", lambda self: None)
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    monkeypatch.setattr(module.App, "_in_front", lambda self: True)  # no WoW here
    app = module.App(root)
    yield app
    app.close()


def test_start_explains_what_is_missing(app, monkeypatch):
    monkeypatch.setattr(app, "_work", lambda *args: None)
    assert app.mode.get() == "practice"  # never presses keys straight after launch
    app.toggle()
    assert not app.running and "Open WoW" in app.status["text"]
    app.events.put(("setup", (Setup(True, True, None, KEYS), State(.5, .4, .3, target_exists=True))))
    app._poll()
    assert app.status["text"] == "Ready to practice" and app.meters["Health"].value == .5
    app.toggle()
    assert app.running and app.start_button.text == "Stop"
    app.events.put(("status", "Shadow Word: Pain: Keeping it up"))
    app._poll()
    assert (app.status["text"], app.hint["text"]) == ("Would press Shadow Word: Pain", "Keeping it up")
    app.events.put(("status", "Stopped: You died"))
    app.events.put(("done", None))
    app._poll()
    assert not app.running and app.status["text"] == "Stopped: You died"


def test_changing_a_key(app):
    press = lambda name: app._captured(SimpleNamespace(keysym=name, keycode=0, state=0))
    app.keys = dict(KEYS)
    app._capture("heal")
    press("3")
    assert "already used for Shadow Word: Pain" in app.spells_hint["text"] and not app.cfg.keys
    press("F9")
    assert "cannot use" in app.spells_hint["text"]
    press("e")
    assert app.cfg.keys == {"heal": "e"} and app.key_buttons["heal"].text == "E" and app.capturing is None
    app.set_key("heal", None)
    assert app.cfg.keys == {}
    app.spell_switches["sw_death"].press()
    assert app.cfg.disabled == ["sw_death"]


def test_loot_rules_and_log(app):
    app.root.update()
    assert app.loot_message["text"] == ""
    app.items.insert("end", "Silk Cloth\ncontains:")
    app.save_loot()
    assert "not finished" in app.loot_message["text"] and app.cfg.loot_items == []
    app.items.delete("2.0", "end")
    app.save_loot()
    assert app.cfg.loot_items == ["Silk Cloth"]
    app.log_area.configure(state="normal")
    app.log_area.delete("1.0", "end")
    for text in ("a", "b", "b", "b", "c"):
        app.log(text)
    assert [line[7:] for line in app.log_area.get("1.0", "end").split("\n") if line] == ["a", "b  (×3)", "c"]


def test_every_screen_opens(app):
    for name in app.screens:
        app.show(name)
        app.root.update()


def test_useful_items_are_added_once(app):
    app.items.insert("end", "wool cloth")
    app.add_useful_items()
    lines = app.items.get("1.0", "end").strip().splitlines()
    assert lines[0] == "wool cloth" and "Wool Cloth" not in lines and "Silk Cloth" in lines
    app.add_useful_items()
    assert app.items.get("1.0", "end").strip().splitlines() == lines


def test_recording_a_route(app):
    app.toggle_recording()
    assert "checklist" in app.route_message["text"] and not app.recorder
    app.show("Moving")

    def walk(x):
        app.events.put(("setup", (Setup(True, True, None, KEYS), State(1, 1, 0, pose=Pose(x, 0, 7, 0)))))
        app._poll()
    walk(0)
    app.events.put(("hotkey", "record"))
    for x in range(0, 41, 4):
        walk(x)
    assert "Recording: 40 yards" in app.route_message["text"]
    app.events.put(("hotkey", "record"))
    app._poll()
    assert app.cfg.route["map"] == 7 and "Saved: 40 yards" in app.route_message["text"]
    assert app.overlay.visible and "Shift+F6 turns patrol on" in app.overlay.status["text"]
    app.events.put(("hotkey", "patrol"))
    app._poll()
    assert app.cfg.patrol and app.patrol_switch.value and app.overlay.patrol.text.startswith("Patrol: on")


def test_overlay_controls(app, monkeypatch):
    monkeypatch.setattr(app, "_work", lambda *args: None)
    app.events.put(("hotkey", "overlay"))
    app.events.put(("hotkey", "patrol"))
    app._poll()
    overlay = app.overlay
    assert overlay.visible and not app.cfg.patrol and "Record a route first" in overlay.status["text"]
    app.events.put(("setup", (Setup(True, True, None, KEYS), State(1, 1, 0))))
    overlay.mode.press()
    app.listener = app.listener or SimpleNamespace(stop=lambda: None)
    app._poll()
    assert app.mode.get() == "live" and overlay.start.text.startswith("Start playing")
    overlay.start.press()
    app._poll()
    assert app.running and overlay.start.text.startswith("Stop")
    overlay.mode.press()  # not while it plays
    assert app.mode.get() == "live"
    overlay.start.press()
    assert app.stop.is_set()
    overlay._grab(SimpleNamespace(x_root=overlay.at[0] + 5, y_root=overlay.at[1] + 5))
    overlay._drag(SimpleNamespace(x_root=105, y_root=65))
    overlay._drop(None)
    assert app.cfg.overlay_at == [100, 60]
    overlay.place(99999, -99999)
    assert overlay.at[0] < app.root.winfo_screenwidth() and overlay.at[1] >= app.root.winfo_vrooty()
    app.toggle_overlay()
    assert not overlay.visible and app.cfg.overlay is False


def test_a_held_hotkey_counts_once():
    now = [0.0]
    keys = HotkeyFilter(lambda: now[0])
    seen = []
    for _ in range(40):  # Windows repeats a held key
        seen.append(keys.pressed("f6"))
        now[0] += .1 if len(seen) > 1 else .5
    assert [k for k in seen if k] == ["f6"]
    now[0] += 1
    keys.pressed("shift")
    assert keys.pressed("f6") == "shift+f6"
    keys.released("shift")
    now[0] += 1
    assert keys.pressed("f6") == "f6"


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows")
def test_clicking_the_overlay_leaves_the_game_active(app):
    """A real mouse click, with another program's window in the WoW window's place."""
    import ctypes
    import subprocess
    import time
    user32 = ctypes.WinDLL("user32")
    game = subprocess.Popen([sys.executable, "-c", "import tkinter as t; r=t.Tk(); r.title('game'); "
                             "r.geometry('900x600+0+0'); r.after(500, r.focus_force); r.mainloop()"])

    def wait(done):
        until = time.monotonic() + 20
        while not done() and time.monotonic() < until:
            app.root.update()
            time.sleep(.02)
        assert done()
    pid = ctypes.c_ulong()

    def in_front():
        user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
        return pid.value
    try:
        wait(lambda: in_front() == game.pid)
        app.overlay.place(100, 100)
        app._show_overlay(True)
        app.root.update()
        assert in_front() == game.pid
        button = app.overlay.mode
        user32.SetCursorPos(button.winfo_rootx() + 40, button.winfo_rooty() + 12)
        user32.mouse_event(2, 0, 0, 0, 0)
        user32.mouse_event(4, 0, 0, 0, 0)
        wait(lambda: app.mode.get() == "live")
        for _ in range(20):
            app.root.update()
            time.sleep(.02)
        assert in_front() == game.pid
    finally:
        game.kill()


def test_sessions_are_listed_and_moments_can_be_marked(app, tmp_path, monkeypatch):
    import json
    from priestbot import app as module
    monkeypatch.setattr(module, "RECORDINGS", tmp_path)
    app.show("Sessions")
    folder = tmp_path / "2026-12-26_22-05-51"
    folder.mkdir()
    (folder / "summary.json").write_text(json.dumps({
        "version": "1.8.0", "started": "2026-12-26T22:05:51", "live": True, "minutes": 12.0, "kills": 9,
        "kills_per_hour": 45, "looted": 8, "left_behind": 1, "deaths": 0, "problem_counts": {"spinning": 1},
        "problems": [{"clock": "22:09:10", "kind": "spinning", "text": "Turned in place", "pictures": []}]}))
    app.show("Sessions")
    texts = [w["text"] for box in app.session_list.winfo_children() for w in box.winfo_children()]
    assert any("9 kills, 45 per hour, 8 looted, 1 left, 1 problem" in t for t in texts)
    assert "22:09  Turned in place" in texts
    app._hotkey("mark")
    assert app.notice == "Nothing is being recorded right now."
    app.flight, app.worker = SimpleNamespace(mark=lambda: marked.append(1)), object()
    marked = []
    app._hotkey("mark")
    assert marked and app.notice == "Moment saved."
    app.worker = app.flight = None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_pictures_show_only_the_active_game_window(app):
    import os
    import psutil
    from priestbot.flight import windows_grab
    from priestbot.input_control import game_has_focus
    me = [psutil.Process(os.getpid()).name()]
    app.root.attributes("-topmost", True)
    app.root.focus_force()
    for _ in range(20):
        app.root.update()
    if not game_has_focus(me):
        pytest.skip("this window cannot be made the active one here")
    image = windows_grab(me)()()
    assert image.size == (app.root.winfo_width(), app.root.winfo_height())
    assert windows_grab(["wow.exe"])()() is None
