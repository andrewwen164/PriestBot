"""The window opens, shows a reading and saves its settings."""
import json

import pytest

from priestbot.protocol import State


def test_window(tmp_path, monkeypatch):
    tk = pytest.importorskip("tkinter")
    from priestbot import app as module
    from priestbot.config import Config
    path = tmp_path / "config.json"
    monkeypatch.setattr(module, "LOG_PATH", tmp_path / "log")
    monkeypatch.setattr(module.Config, "load", classmethod(lambda cls: Config()))
    save = Config.save
    monkeypatch.setattr(module.Config, "save", lambda self: save(self, path))
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    app = module.App(root)
    assert not app.live.get()  # never presses keys straight after launch
    app.events.put(("state", (State(.5, .4, .3, gcd=True), {"pain": "3"})))
    app._poll()
    assert "50%" in app.vitals.get() and "running" in app.timing.get()
    assert app.found["pain"].get() == "3" and app.found["heal"].get() == "not found"
    app.manual["heal"].set("Shift+E")
    app.enabled["sw_death"].set(False)
    assert app.save_settings()
    saved = Config.from_dict(json.loads(path.read_text()))
    assert saved.keys == {"heal": "shift+e"} and saved.disabled == ["sw_death"]
    app.close()
