"""v0.37.7: no phantom obstacle detection; hard patrol stop cannot be recovered."""
import sys
from types import SimpleNamespace

from priestbot import input_control
from priestbot.engine import PriestEngine, Decision
from priestbot.patrol import PatrolForwardProgressWatchdog, Pose, PatrolNavigator
from priestbot.recovery import RecoveryCoordinator
from test_v0336_farming_controller import farming_config, idle


def pose(x, tick, facing=0):
    return Pose(x, 0, 1, facing, tick % 256)


def test_watchdog_never_assumes_w_active_from_planned_motion():
    watch = PatrolForwardProgressWatchdog()
    for t in range(30):
        assert watch.observe(pose(0,t),float(t),'forward') is None
    assert not watch.armed


def test_watchdog_needs_confirmed_straight_hold_and_fresh_readings():
    watch = PatrolForwardProgressWatchdog()
    watch.arm_after_keydown(pose(0, 1), 10)
    assert watch.observe(pose(0, 2), 10.25, 'forward') is None
    # Do not flag a stall while steering or waiting for forward alignment.
    for t in (11, 12, 13, 14, 15):
        assert watch.observe(pose(0, t+10), t, 'turn_left') is None
    for t in (15.1, 15.5, 16., 16.5, 17., 17.5):
        assert watch.observe(pose(0, int(t*10)), t, 'forward') is None
    assert 'obstacle not confirmed' in watch.observe(pose(0, 181), 18.2, 'forward')


def test_watchdog_distinguishes_stale_ticks_from_verified_stall():
    watch = PatrolForwardProgressWatchdog()
    watch.arm_after_keydown(pose(0,1), 0)
    for t in (0.1, 1, 2, 4, 10):
        assert watch.observe(pose(0,1),t,'forward') is None
    # Elsewhere the main live steering gate releases W on stale telemetry.
    assert watch.fresh_samples == 0


def test_watchdog_progress_resets_timeout_and_turn_resets_alignment_window():
    watch = PatrolForwardProgressWatchdog()
    watch.arm_after_keydown(pose(0,1),0)
    for t, x in ((.1,0),(.5,.25),(1,.51),(2,.8),(3.1,1.2),(4.8,1.9),(6.2,2.5)):
        assert watch.observe(pose(x,int(t*10)+2),t,'forward') is None
    assert watch.observe(pose(2.5,100),7,'turn_right') is None
    assert watch.observe(pose(2.5,101),7.2,'forward') is None
    assert watch.observe(pose(2.5,102),7.3,'forward') is None


def test_hard_patrol_stop_not_converted_to_target_skip_or_recovery():
    cfg = farming_config(use_shield=False, use_heal=False)
    engine = PriestEngine(cfg)
    rec = RecoveryCoordinator()
    bad = Decision(None, 'PATROL PAUSED: continuous W did not move; obstacle not confirmed', stop=True)
    for t in (10., 10.5, 11., 20.):
        decision, _ = rec.resolve(bad, engine, idle(), t)
        assert decision is bad and decision.stop
        assert decision.action is None
        assert not rec.skip_times


def test_live_hard_patrol_failure_stays_terminal_through_recovery_coordinator():
    cfg = farming_config(use_shield=False, use_heal=False, use_renew=False,
                         use_fortitude=False, use_inner_fire=False)
    engine = PriestEngine(cfg)
    obs = idle(position_tick=1)
    engine._remember_patrol_origin(obs)
    assert engine.patrol_nav is not None
    engine.patrol_nav.pause('W binding not producing position change; obstacle not confirmed')
    engine.patrol_active = True
    coordinator = RecoveryCoordinator()
    decision = engine.update(obs, 10)
    final, _ = coordinator.resolve(decision, engine, obs, 10)
    assert final.stop and 'W binding' in final.reason
    assert final.action is None and engine.behavior.state == 'PAUSED'
    assert not coordinator.skip_times


def test_motor_reports_w_down_only_after_driver_succeeds(monkeypatch):
    calls=[]
    fake = SimpleNamespace(keyDown=lambda key, **kwargs: calls.append(('down',key)),
                           keyUp=lambda key, **kwargs: calls.append(('up',key)))
    monkeypatch.setitem(sys.modules, 'pydirectinput', fake)
    monkeypatch.setattr(input_control, 'game_has_focus', lambda _: True)
    events=[]
    result = input_control.hold_game_patrol_forward_until(
        'w','left','right',['wow.exe'],max_seconds=1,
        probe=iter([('forward',''),('stop','target acquired')]).__next__,
        probe_interval_s=.10,
        forward_started=lambda t: events.append(('started',len(calls))))
    assert result=='target acquired'
    assert events == [('started',1)]
    assert calls==[('down','w'),('up','w')]


def test_motor_does_not_arm_when_driver_fails(monkeypatch):
    import pytest
    calls=[]
    def fail_down(key, **kwargs):
        calls.append(('down',key))
        raise OSError('input rejected')
    monkeypatch.setitem(sys.modules,'pydirectinput',SimpleNamespace(
        keyDown=fail_down, keyUp=lambda key,**kw: calls.append(('up',key))))
    monkeypatch.setattr(input_control, 'game_has_focus',lambda _:True)
    events=[]
    with pytest.raises(OSError, match='input rejected'):
        input_control.hold_game_patrol_forward_until(
            'w','left','right',['wow.exe'],max_seconds=1,
            probe=lambda: ('forward',''), forward_started=lambda t: events.append(t))
    assert events==[]
    assert calls==[('down','w'),('up','w')]
