"""The window opens, explains the next step, and saves what the player changes."""
from types import SimpleNamespace

import pytest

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
    app.events.put(("record", None))
    for x in range(0, 41, 4):
        walk(x)
    assert "Recording: 40 yards" in app.route_message["text"]
    app.events.put(("record", None))
    app._poll()
    assert app.cfg.route["map"] == 7 and "Saved: 40 yards" in app.route_message["text"]
    app.show("Play")
    app.events.put(("record", None))  # F10 may be one of the player's own keys
    app._poll()
    assert app.recorder is None
