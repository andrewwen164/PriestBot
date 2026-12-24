"""v0.31.8: broader, faster camera-only survey without cursor drift."""
import sys
import types

from priestbot.config import Config
from priestbot import input_control


def test_existing_default_migrates_to_broader_camera_pan():
    assert Config().camera_search_pixels == 150
    assert Config.from_dict({'camera_search_pixels': 100}).camera_search_pixels == 150
    assert Config.from_dict({'camera_search_pixels': 175}).camera_search_pixels == 175
    assert Config.from_dict({'enable_sector_search': True}).camera_search_pixels == 150


def test_quicker_camera_drag_still_releases_before_cursor_restore(monkeypatch):
    events = []
    pos = [290, 230]

    def down(*, button):
        events.append(('down', button))

    def up(*, button):
        events.append(('up', button))

    def move(x, y, *, relative):
        assert relative
        pos[0] += x
        events.append(('move', x, y))

    def restore(origin, allowed):
        assert events[-1] == ('up', 'left')
        pos[:] = origin
        events.append(('restore', origin))
        return True

    monkeypatch.setattr(input_control, 'game_has_focus', lambda _: True)
    monkeypatch.setattr(input_control, '_cursor_position', lambda: tuple(pos))
    monkeypatch.setattr(input_control, '_restore_cursor_position', restore)
    monkeypatch.setitem(sys.modules, 'pydirectinput', types.SimpleNamespace(
        mouseDown=down, mouseUp=up, moveRel=move))
    import time
    monkeypatch.setattr(time, 'sleep', lambda seconds: events.append(('sleep', seconds)))
    input_control.drag_game_camera(['wow.exe'])
    assert events == [
        ('down','left'),('sleep', .04),('move', 150, 0),
        ('sleep', .025),('up','left'),('restore',(290,230))]
    assert pos == [290,230]
