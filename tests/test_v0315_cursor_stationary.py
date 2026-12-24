"""v0.31.5: camera-only survey rotates view without cursor creep.

On non-Windows runners the WinAPI cursor is simulated. The test explicitly
checks that restoration happens AFTER releasing mouselook, not before (which
would rotate the camera back).
"""
import sys
import types

import pytest

from priestbot import input_control as control


def desktop(monkeypatch, *, fail=False):
    pos = [318, 285]
    events = []
    focus = {'value': True}
    monkeypatch.setattr(control, 'game_has_focus', lambda allowed: focus['value'])
    monkeypatch.setattr(control, '_cursor_position', lambda: tuple(pos))

    def restore(origin, allowed):
        if not focus['value']:
            events.append(('skip-restore-unfocused', origin))
            return False
        events.append(('restore', origin))
        pos[:] = origin
        return True

    def move(x, y, **kw):
        events.append(('move', x, y, kw.get('relative')))
        pos[0] += x
        pos[1] += y
        if fail:
            raise RuntimeError('driver failed')

    def mouse_down(*, button):
        events.append(('down', button))

    def mouse_up(*, button):
        events.append(('up', button))

    monkeypatch.setattr(control, '_restore_cursor_position', restore)
    monkeypatch.setitem(sys.modules, 'pydirectinput', types.SimpleNamespace(
        mouseDown=mouse_down, mouseUp=mouse_up, moveRel=move))
    monkeypatch.setattr(__import__('time'), 'sleep', lambda _: None)
    return pos, events, focus


def test_twelve_camera_sectors_restore_mouse_without_undoing_pan(monkeypatch):
    pos, events, focus = desktop(monkeypatch)
    for _ in range(12):
        control.drag_game_camera(['wow.exe'], pixels=100)
        assert pos == [318, 285]
    assert events[:4] == [
        ('down', 'left'), ('move', 100, 0, True),
        ('up', 'left'), ('restore', (318, 285))]
    assert len([event for event in events if event[0] == 'restore']) == 12
    assert all(events[i-1] == ('up', 'left') for i, e in enumerate(events)
               if e[0] == 'restore')


def test_restore_on_driver_error_after_release(monkeypatch):
    pos, events, focus = desktop(monkeypatch, fail=True)
    with pytest.raises(RuntimeError, match='driver failed'):
        control.drag_game_camera(['wow.exe'])
    assert pos == [318, 285]
    assert events[-2:] == [('up', 'left'), ('restore', (318, 285))]


def test_no_cursor_teleport_if_focus_lost(monkeypatch):
    pos, events, focus = desktop(monkeypatch)
    original_move = sys.modules['pydirectinput'].moveRel
    def move_then_switch(x, y, **kw):
        original_move(x, y, **kw)
        focus['value'] = False
    monkeypatch.setattr(sys.modules['pydirectinput'], 'moveRel', move_then_switch)
    control.drag_game_camera(['wow.exe'])
    assert pos == [468, 285]
    assert events[-2:] == [('up', 'left'), ('skip-restore-unfocused', (318, 285))]


def test_alignment_returns_mouse_to_origin_after_right_up(monkeypatch):
    pos, events, focus = desktop(monkeypatch)
    control.align_game_character_to_camera(['wow.exe'])
    assert pos == [318, 285]
    assert events == [('down', 'right'), ('move', 1, 0, True),
                      ('up', 'right'), ('restore', (318, 285))]


def test_two_button_forward_returns_cursor_after_both_up(monkeypatch):
    pos, events, focus = desktop(monkeypatch)
    result = control.hold_game_mouse_forward_until(
        ['wow.exe'], max_seconds=.6,
        probe=lambda: 'in range' if events.count(('down', 'left')) else None,
        probe_interval_s=.10)
    assert result == 'in range'
    assert pos == [318, 285]
    assert events[:3] == [('down', 'right'), ('move', 1, 0, True), ('down', 'left')]
    assert events[-3:] == [('up', 'left'), ('up', 'right'), ('restore', (318, 285))]


def test_restoration_not_attempted_without_a_focused_game(monkeypatch):
    pos, events, focus = desktop(monkeypatch)
    focus['value'] = False
    with pytest.raises(RuntimeError, match='lost focus'):
        control.drag_game_camera(['wow.exe'])
    assert events == []
