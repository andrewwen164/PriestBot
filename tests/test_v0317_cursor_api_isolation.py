"""v0.31.7: PyDirectInput and PriestBot must not share mutable WinAPI signatures.

Replicates the reported native ctypes.ArgumentError using two independently
named POINT structures with identical memory layouts. The error only appears
when our cursor snapshot overwrites the global GetCursorPos signature.
"""
import ctypes
from ctypes import wintypes
import sys
import types

import pytest

from priestbot import input_control as motor


class PyDirectInputPoint(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]


def setup_cursor_driver(monkeypatch):
    loc = [412, 208]
    events = []
    focus = [True]

    def pdi_cursor(pointer):
        pointer.contents.x, pointer.contents.y = loc
        return 1

    # Exactly the native Windows function-pointer type mismatch in the log:
    # PyDirectInput uses its own POINT; our app uses ctypes.wintypes.POINT.
    shared_getter = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(PyDirectInputPoint))(pdi_cursor)

    def private_cursor(pointer):
        pointer.contents.x, pointer.contents.y = loc
        return 1

    isolated_getter = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(wintypes.POINT))(private_cursor)

    def private_setter(x, y):
        loc[:] = [x, y]
        events.append(('restore', x, y))
        return 1

    isolated_setter = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_int)(private_setter)
    shared = types.SimpleNamespace(GetCursorPos=shared_getter)
    private = types.SimpleNamespace(GetCursorPos=isolated_getter, SetCursorPos=isolated_setter)

    def pdi_position():
        cursor = PyDirectInputPoint()
        shared.GetCursorPos(ctypes.byref(cursor))  # raises if someone changed argtypes
        return cursor.x, cursor.y

    def down(*, button):
        assert pdi_position() == tuple(loc)
        events.append(('down', button))

    def up(*, button):
        assert pdi_position() == tuple(loc)
        events.append(('up', button))

    def move(x, y, **kwargs):
        assert kwargs.get('relative') is True
        assert pdi_position() == tuple(loc)
        loc[0] += x
        loc[1] += y
        events.append(('move', x, y))

    monkeypatch.setattr(motor.sys, 'platform', 'win32')
    monkeypatch.setattr(ctypes, 'windll', types.SimpleNamespace(user32=shared), raising=False)

    def new_user32(lib, **kwargs):
        assert lib.lower() == 'user32'
        assert kwargs.get('use_last_error') is True
        return private

    monkeypatch.setattr(ctypes, 'WinDLL', new_user32, raising=False)
    monkeypatch.setattr(motor, 'game_has_focus', lambda allowed: focus[0])
    monkeypatch.setattr(sys.modules['time'], 'sleep', lambda seconds: None)
    monkeypatch.setitem(sys.modules, 'pydirectinput',
                        types.SimpleNamespace(mouseDown=down, mouseUp=up, moveRel=move))
    return loc, events, shared, private, pdi_position, focus


def test_original_pointer_error_reproduced_with_shared_signature():
    # This is the exact reason earlier releases crashed on the first camera pan.
    get = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(PyDirectInputPoint))(lambda _: 1)
    with pytest.raises(ctypes.ArgumentError, match='expected LP_PyDirectInputPoint'):
        get(ctypes.byref(wintypes.POINT()))


def test_twelve_camera_pans_do_not_break_pydirectinput_position(monkeypatch):
    loc, events, shared, private, pdi_position, focus = setup_cursor_driver(monkeypatch)
    original_global_argtypes = shared.GetCursorPos.argtypes
    for _ in range(12):
        motor.drag_game_camera(['wow.exe'], pixels=100)
        assert loc == [412, 208]
        assert pdi_position() == (412, 208)
        assert shared.GetCursorPos.argtypes == original_global_argtypes
    assert len([x for x in events if x[0] == 'restore']) == 12
    assert len([x for x in events if x == ('up', 'left')]) == 12


def test_camera_alignment_and_two_button_walk_do_not_break_cursor(monkeypatch):
    loc, events, shared, private, pdi_position, focus = setup_cursor_driver(monkeypatch)
    original_global_argtypes = shared.GetCursorPos.argtypes
    motor.align_game_character_to_camera(['wow.exe'])
    assert loc == [412, 208]
    probes = [0]
    def signal():
        probes[0] += 1
        return 'opening spell in range' if probes[0] >= 3 else None
    result = motor.hold_game_mouse_forward_until(
        ['wow.exe'], max_seconds=.6,
        probe=signal, probe_interval_s=.10)
    assert result == 'opening spell in range'
    assert loc == [412, 208]
    assert shared.GetCursorPos.argtypes == original_global_argtypes
    assert events[-3:] == [('up','left'), ('up','right'), ('restore',412,208)]
    assert pdi_position() == (412, 208)


def test_private_cursor_failure_does_not_change_shared_signature(monkeypatch):
    loc, events, shared, private, pdi_position, focus = setup_cursor_driver(monkeypatch)
    original_global_argtypes = shared.GetCursorPos.argtypes
    private.GetCursorPos = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(wintypes.POINT))(lambda ptr: 0)
    with pytest.raises(RuntimeError, match='Cannot read desktop cursor position'):
        motor.drag_game_camera(['wow.exe'])
    assert events == []
    assert shared.GetCursorPos.argtypes == original_global_argtypes
    assert pdi_position() == (412, 208)


def test_native_pointer_fault_switches_camera_scan_to_keyboard_without_shutdown():
    from priestbot.config import Config
    from priestbot.engine import Observation, PriestEngine
    from priestbot.recovery import downgrade_camera_survey_on_pointer_fault

    cfg = Config(enable_movement=True, enable_vision_approach=True,
                 enable_sector_search=True, camera_search_enabled=True,
                 enable_stationary_tracking=False, use_shield=False,
                 use_pain=False, search_sweep_turns=12, action_delay_s=.1)
    engine = PriestEngine(cfg)
    empty = Observation(1., 1., 0., target_exists=False, target_dead=False)
    assert engine.update(empty, 0).action == 'next_target'
    assert engine.update(empty, .3).action == 'next_target'
    assert engine.update(empty, .6).action == 'camera_pan_right'
    ptr_error = ctypes.ArgumentError('argument 1: TypeError: expected LP_POINT instance instead of pointer to POINT')
    assert downgrade_camera_survey_on_pointer_fault(engine, 'camera_pan_right', ptr_error)
    assert engine.camera_survey_unavailable
    assert not engine.camera_survey_needs_alignment
    assert not engine.camera_survey_mouse_approach
    decision = engine.update(empty, 1.0)
    assert decision.action == 'turn_right'
    assert not decision.stop
    assert cfg.camera_search_enabled  # user preference is NOT changed


def test_fallback_not_used_on_other_input_or_unrelated_failures():
    from priestbot.config import Config
    from priestbot.engine import PriestEngine
    from priestbot.recovery import downgrade_camera_survey_on_pointer_fault
    engine = PriestEngine(Config())
    error = ctypes.ArgumentError('expected LP_POINT instance instead of pointer to POINT')
    assert not downgrade_camera_survey_on_pointer_fault(engine, 'next_target', error)
    assert not downgrade_camera_survey_on_pointer_fault(engine, 'camera_pan_right', RuntimeError('focus lost'))
    assert not engine.camera_survey_unavailable
