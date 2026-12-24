"""v0.31.6: exact Win32 pointer regression, persistent no-input telemetry
recovery, and engine emergency recovery instead of killing worker."""
import ctypes
from ctypes import wintypes
import types

from priestbot import input_control
from priestbot.config import Config
from priestbot.engine import PriestEngine, Observation, Decision
from priestbot.recovery import RecoveryCoordinator
from priestbot.telemetry_guard import TelemetryGuard


def test_windows_cursor_uses_private_user32_wrapper(monkeypatch):
    """Cursor snapshots must never mutate ctypes.windll.user32.GetCursorPos."""
    called = []

    class FakeUser32:
        pass

    shared = FakeUser32()
    shared.GetCursorPos = types.SimpleNamespace(argtypes=('pydirectinput private POINT',))
    isolated = FakeUser32()

    def get_cursor_pos(pointer):
        assert type(pointer._obj) is wintypes.POINT
        assert isolated.GetCursorPos.argtypes == (ctypes.POINTER(wintypes.POINT),)
        pointer._obj.x = 392
        pointer._obj.y = 187
        called.append(True)
        return 1

    isolated.GetCursorPos = get_cursor_pos
    monkeypatch.setattr(input_control.sys, 'platform', 'win32')
    monkeypatch.setattr(ctypes, 'windll', types.SimpleNamespace(user32=shared), raising=False)
    monkeypatch.setattr(ctypes, 'WinDLL', lambda *args, **kw: isolated, raising=False)
    assert input_control._cursor_position() == (392, 187)
    assert shared.GetCursorPos.argtypes == ('pydirectinput private POINT',)
    assert called == [True]


def test_persistent_guard_waits_for_two_new_frames_even_after_long_outage():
    guard = TelemetryGuard(1.5, 2, persistent=True)
    assert guard.failed(10.0, 'addon missing').state == 'pause'
    assert guard.failed(70.0, 'addon missing').state == 'pause'
    assert guard.succeeded(71.0).state == 'pause'
    assert guard.succeeded(71.3).state == 'recovered'
    assert guard.succeeded(71.6).state == 'good'


def test_missing_nameplate_recovery_skips_target_instead_of_stopping():
    engine = PriestEngine(Config())
    engine.target_since = 2.0
    engine.pending_movement = 'vision_approach'
    coord = RecoveryCoordinator()
    obs = Observation(.80, .75, .25, target_exists=True, target_dead=False)
    bad = Decision(None, 'Selected target nameplate missing too long; stopped safely', stop=True)
    result, new_state = coord.resolve(bad, engine, obs, 10.0)
    assert new_state
    assert not result.stop
    assert result.action == 'clear_target'
    assert 'RECOVERING' in result.reason
    assert engine.target_since is None
    assert engine.pending_movement is None
    assert engine.camera_survey_needs_alignment is False


def test_repeated_failed_target_clearances_back_off_without_killing_worker():
    engine = PriestEngine(Config())
    coord = RecoveryCoordinator()
    obs = Observation(.99, .90, .40, target_exists=True)
    bad = Decision(None, 'Spell range never became reachable; approach timed out', stop=True)
    for n in range(8):
        result, _ = coord.resolve(bad, engine, obs, 20.0 + 2*n)
        assert result.action == 'clear_target'
        assert not result.stop
    result, _ = coord.resolve(bad, engine, obs, 36.0)
    assert result.action is None
    assert not result.stop
    assert 'cool down' in result.reason


def test_critical_no_mana_keeps_worker_alive_but_sends_no_keys():
    engine = PriestEngine(Config())
    coord = RecoveryCoordinator()
    obs = Observation(.10, .03, .20, target_exists=True)
    bad = Decision(None, 'Critical health and insufficient mana; stopped', stop=True)
    result, _ = coord.resolve(bad, engine, obs, 10.0)
    assert result.action is None and not result.stop
    assert result.reason.startswith('PAUSED')


def test_low_hp_heals_before_clearing_stuck_target():
    cfg = Config()
    cfg.use_heal = True
    engine = PriestEngine(cfg)
    coord = RecoveryCoordinator()
    obs = Observation(.30, .80, .20, target_exists=True)
    result, _ = coord.resolve(Decision(None, 'Selected target steering turn limit reached', stop=True),
                              engine, obs, 15.0)
    assert result.action == 'heal'
    assert not result.stop


def test_no_target_timeout_returns_to_respawn_wait_not_stop():
    cfg = Config()
    cfg.respawn_wait_s = 5.0
    engine = PriestEngine(cfg)
    coord = RecoveryCoordinator()
    obs = Observation(.90, .80, 0, target_exists=False, target_dead=False)
    result, _ = coord.resolve(Decision(None, 'No reachable mobs for too long; stopped', stop=True),
                              engine, obs, 40.0)
    assert not result.stop and result.action is None
    assert engine.no_target_since == 40.0
    assert engine.next_search_at == 45.0


def test_recovery_resumes_normally_when_sensor_reappears():
    engine = PriestEngine(Config())
    coord = RecoveryCoordinator()
    bad = Decision(None, 'Sensor readings out of range; paused', stop=True)
    obs = Observation(1.2, .5, .2, target_exists=True)
    result, _ = coord.resolve(bad, engine, obs, 10.0)
    assert result.action is None and not result.stop
    resumed, transitioned = coord.resolve(Decision('wand', 'Wanding'), engine,
                                           Observation(.8,.8,.2), 12.0)
    assert resumed.action == 'wand' and transitioned


def test_cast_rate_limit_is_not_bypassed_by_recovery():
    engine = PriestEngine(Config())
    coord = RecoveryCoordinator()
    obs = Observation(.99, .88, .4)
    result, _ = coord.resolve(Decision(None, 'Action-rate safety limit; stopped', stop=True),
                              engine, obs, 10.0)
    assert result.action is None and not result.stop
    assert 'cast-rate' in result.reason
