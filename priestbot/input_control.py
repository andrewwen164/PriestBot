"""Windows-only focus-guarded keyboard sending. No hidden/background inputs."""
from __future__ import annotations
import os
import sys


def foreground_process() -> tuple[str, str]:
    """Return (executable base name, window title) for actual foreground window."""
    if sys.platform != "win32":
        raise OSError("Live keyboard mode requires Windows")
    import ctypes
    import psutil
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    # Explicit Win64 pointer types: ctypes default c_int truncates HWND on 64-bit Windows.
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.GetWindowTextW.restype = ctypes.c_int
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "", ""
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        exe = psutil.Process(pid.value).name().lower()
    except (psutil.Error, OSError):
        exe = ""
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length+1)
    user32.GetWindowTextW(hwnd, buffer, length+1)
    return exe, buffer.value


def game_has_focus(allowed_processes: list[str]) -> bool:
    exe, title = foreground_process()
    return bool(title) and exe.casefold() in {v.strip().casefold() for v in allowed_processes}


def press_game_key(key: str, allowed_processes: list[str]):
    if not game_has_focus(allowed_processes):
        raise RuntimeError("Game lost focus; no key was sent")
    from .keybindings import parse_binding
    import pydirectinput
    modifiers, base = parse_binding(key)
    # No scripted mouse movement, keyboard hook evasion, or injected DLLs.
    # Hold each modifier only for the discrete spell keypress. Always release it,
    # even if pressing the key fails or foreground focus changes unexpectedly.
    held = []
    try:
        for modifier in modifiers:
            pydirectinput.keyDown(modifier)
            held.append(modifier)
        if not game_has_focus(allowed_processes):
            raise RuntimeError("Game lost focus during modifier input; spell key was not sent")
        pydirectinput.press(base)
    finally:
        for modifier in reversed(held):
            pydirectinput.keyUp(modifier)


def _cursor_user32():
    """Create *private* ctypes user32 function wrappers for cursor operations.

    PyDirectInput (and other input libraries) calls the globally cached
    ``ctypes.windll.user32.GetCursorPos`` with its own ``POINT`` subclass.
    Setting ``argtypes`` on that global function changes the type accepted
    by PyDirectInput, causing its fail-safe mouse checks to raise the exact
    ``expected LP_POINT ... instead of pointer to POINT`` exception.

    Each WinDLL instance owns independent function wrappers. Keep our WinAPI
    signatures isolated, and NEVER modify the global windll signatures.
    """
    import ctypes
    return ctypes.WinDLL('user32', use_last_error=True)


def _cursor_position() -> tuple[int, int] | None:
    """Snapshot desktop cursor without contaminating other libraries' WinAPI.

    Live Windows input fails closed if GetCursorPos itself fails. Test hosts
    without Win32 return None; no synthetic cursor restoration is attempted.
    """
    if sys.platform != 'win32':
        return None
    import ctypes
    from ctypes import wintypes
    cursor = wintypes.POINT()
    getter = _cursor_user32().GetCursorPos
    getter.argtypes = (ctypes.POINTER(wintypes.POINT),)
    getter.restype = wintypes.BOOL
    if not getter(ctypes.byref(cursor)):
        raise RuntimeError('Cannot read desktop cursor position; camera pan cancelled')
    return int(cursor.x), int(cursor.y)


def _restore_cursor_position(position: tuple[int, int] | None,
                             allowed_processes: list[str]) -> bool:
    """Restore cursor after mouse-up only when WoW remains focused.

    Use private function wrappers for SetCursorPos too, so we don't write
    global ctypes signatures used by a different mouse-control library.
    """
    if position is None or not game_has_focus(allowed_processes):
        return False
    import ctypes
    from ctypes import wintypes
    setter = _cursor_user32().SetCursorPos
    setter.argtypes = (ctypes.c_int, ctypes.c_int)
    setter.restype = wintypes.BOOL
    if not setter(int(position[0]), int(position[1])):
        raise RuntimeError('Could not restore cursor after camera movement')
    return True


def drag_game_camera(allowed_processes: list[str], *, pixels: int = 150, cancelled=None):
    """Rotate camera with left drag, WITHOUT accumulating desktop cursor drift.

    Save cursor position before dragging, release left mouse on *all* exits,
    then restore the cursor to that location while the game still has focus.
    Do not restore if another window took focus, to avoid hijacking its mouse.
    The cursor snap-back happens AFTER button-up, not during mouselook, so it
    does not undo or reverse the camera rotation.
    """
    import pydirectinput
    import time
    if not isinstance(pixels, int) or not 20 <= pixels <= 240:
        raise ValueError('Camera sweep requires 20-240 pixels per sector')
    if cancelled and cancelled():
        raise RuntimeError('Camera survey cancelled')
    if not game_has_focus(allowed_processes):
        raise RuntimeError('Game lost focus; cannot move camera')
    origin = _cursor_position()  # before mouseDown and moveRel
    held = False
    try:
        held = True  # driver could send mouseDown then raise
        pydirectinput.mouseDown(button='left')
        # Shorter hold before motion: acquire LMB mouselook without
        # spending 60 ms idle at every sector.
        time.sleep(.04)
        if cancelled and cancelled():
            raise RuntimeError('Camera survey cancelled')
        if not game_has_focus(allowed_processes):
            raise RuntimeError('Game lost focus during camera survey')
        pydirectinput.moveRel(pixels, 0, relative=True)
        # Keep a brief post-drag settling frame; mouse-up MUST still
        # occur before restoring the desktop cursor.
        time.sleep(.025)
        if cancelled and cancelled():
            raise RuntimeError('Camera survey cancelled')
    finally:
        # Release first. Restoring while left is held would turn the camera
        # backward and could undo the intended scan.
        try:
            if held:
                pydirectinput.mouseUp(button='left')
        finally:
            _restore_cursor_position(origin, allowed_processes)


def align_game_character_to_camera(allowed_processes: list[str], *, cancelled=None):
    """Best-effort WoW RMB mouselook alignment after a camera-only sweep.

    Requires Click-to-Move OFF: some clients treat RMB release as ground click.
    Never walks or uses keyboard movement. Tested at the input-call level only.
    """
    import pydirectinput
    import time
    if cancelled and cancelled():
        raise RuntimeError('Camera alignment cancelled')
    if not game_has_focus(allowed_processes):
        raise RuntimeError('Game lost focus; cannot align facing')
    origin = _cursor_position()
    held = False
    try:
        held = True
        pydirectinput.mouseDown(button='right')
        # Allow WoW to process the held button, then nudge one relative pixel
        # to register mouselook without materially rotating the viewport.
        time.sleep(.06)
        if cancelled and cancelled():
            raise RuntimeError('Camera alignment cancelled')
        if not game_has_focus(allowed_processes):
            raise RuntimeError('Game lost focus during facing alignment')
        pydirectinput.moveRel(1,0,relative=True)
        time.sleep(.05)
    finally:
        try:
            if held:
                pydirectinput.mouseUp(button='right')
        finally:
            _restore_cursor_position(origin, allowed_processes)


def hold_game_key(key: str, allowed_processes: list[str], *,
                  seconds: float, cancelled=None):
    """Hold a movement key briefly; release even on focus loss or F9.

    Unlike a spell keypress, walking/turning needs a key *hold*.  The hold
    cannot continue when another app takes focus, to avoid typing into it.
    """
    from .keybindings import parse_binding
    import pydirectinput
    import time
    mods, base = parse_binding(key)
    if mods:
        raise ValueError('Movement binds must be single keys without modifiers')
    if not .025 <= seconds <= 1.5:
        raise ValueError('Movement pulse outside 0.025-1.5s safety limits')
    if not game_has_focus(allowed_processes):
        raise RuntimeError('Game lost focus; cannot move')
    if cancelled and cancelled():
        raise RuntimeError('Movement cancelled')
    # PyDirectInput defaults to a 100ms pause *after* keyDown/keyUp. That
    # overwhelms a 25ms fine-steering pulse and causes alternating overshoots.
    # We time the hold ourselves and keep focus/cancellation checks below.
    pydirectinput.keyDown(base, _pause=False)
    try:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if cancelled and cancelled():
                raise RuntimeError('Movement cancelled')
            if not game_has_focus(allowed_processes):
                raise RuntimeError('Game lost focus during movement; key released')
            time.sleep(min(.03, max(0.0, deadline - time.monotonic())))
    finally:
        pydirectinput.keyUp(base, _pause=False)


def hop_game_forward(allowed_processes: list[str], *, forward_key: str,
                     jump_key: str, cancelled=None) -> None:
    """Short W+Jump obstacle hop; release both keys even on interruption.

    Only used by a six-attempt bounded patrol recovery on a verified foreground
    WoW window. A stationary jump alone often cannot clear a low obstacle.
    """
    from .keybindings import parse_binding
    import pydirectinput
    import time
    forwards, forward = parse_binding(forward_key)
    jumps, jump = parse_binding(jump_key)
    if forwards or jumps or forward == jump:
        raise ValueError('Patrol obstacle recovery requires different unmodified forward/jump keys')

    def check_safe():
        if cancelled and cancelled():
            raise RuntimeError('Patrol obstacle jump cancelled')
        if not game_has_focus(allowed_processes):
            raise RuntimeError('Game lost focus during patrol obstacle jump')

    check_safe()
    held = []
    try:
        for key in (forward, jump):
            check_safe()
            held.append(key)  # mark before input; driver could send then fail
            pydirectinput.keyDown(key, _pause=False)
        deadline = time.monotonic() + .15
        while time.monotonic() < deadline:
            check_safe()
            time.sleep(min(.025, max(0., deadline - time.monotonic())))
    finally:
        for key in reversed(held):
            pydirectinput.keyUp(key, _pause=False)


def hold_game_key_until(key: str, allowed_processes: list[str], *,
                        max_seconds: float, probe, cancelled=None,
                        probe_interval_s: float = .20):
    """Keep W depressed while reading LIVE game state, not a sequence of taps.

    ``probe`` returns None while safe/out-of-range, or a short reason to
    release W (spell reached, marker lost, target gone, health, etc.). A hard
    per-target approach cap is enforced by the caller and by max_seconds.
    All exits including F9, focus changes and sensor exceptions release W.
    """
    from .keybindings import parse_binding
    import pydirectinput
    import time
    mods, base = parse_binding(key)
    if mods:
        raise ValueError('Continuous movement needs an unmodified movement key')
    if not .05 <= max_seconds <= 30:
        raise ValueError('Continuous forward hold outside bounded safety window')
    if not .10 <= probe_interval_s <= .75:
        raise ValueError('Continuous approach probe interval must be 100-750 ms')
    if not callable(probe):
        raise ValueError('Continuous approach requires fresh range and vision probe')
    if cancelled and cancelled():
        raise RuntimeError('Movement cancelled')
    if not game_has_focus(allowed_processes):
        raise RuntimeError('Game lost focus; cannot move')
    # A fresh probe before W protects against telemetry changing between the
    # engine decision and actual motor dispatch.
    initial = probe()
    if initial:
        return str(initial)
    held = False
    try:
        # Mark ownership before calling the driver; if it sends the key and
        # then raises, the finally block must still attempt keyUp.
        held = True
        pydirectinput.keyDown(base)
        begin = time.monotonic()
        next_probe = begin + probe_interval_s
        deadline = begin + max_seconds
        while True:
            if cancelled and cancelled():
                raise RuntimeError('Movement cancelled')
            if not game_has_focus(allowed_processes):
                raise RuntimeError('Game lost focus during movement; key released')
            now = time.monotonic()
            if now >= deadline:
                return 'approach safety limit reached'
            if now >= next_probe:
                reason = probe()
                if reason:
                    return str(reason)
                next_probe = time.monotonic() + probe_interval_s
                continue
            time.sleep(min(.03, max(0., next_probe - now), max(0., deadline - now)))
    finally:
        if held:
            pydirectinput.keyUp(base)



def hold_game_patrol_forward_until(forward_key: str, turn_left_key: str,
                                   turn_right_key: str, allowed_processes: list[str], *,
                                   max_seconds: float, probe, cancelled=None,
                                   probe_interval_s: float = .14,
                                   scan_key: str | None = None, scan_sent=None,
                                   forward_started=None):
    """Steer continuously on fresh PriestBridge positions, not individual nodes.

    Callback yields (steering, reason) or (steering, reason, scan_due).
    With scan_key provided, the latter sends ONE Tab (using the configured
    target key) without releasing W. Fresh addon telemetry must authorize
    each Tab. A selected target always stops W before combat/loot decisions.
    W remains depressed while short corrections use the *configured turn
    bindings*. No unobserved motion: failures, stale telemetry, a target, an
    obstacle, an endpoint, loss of focus, or cancellation release all keys.
    """
    from .keybindings import parse_binding
    import pydirectinput
    import time
    if not callable(probe):
        raise ValueError('Patrol requires live pose and safety probe')
    if scan_sent is not None and not callable(scan_sent):
        raise ValueError('Patrol scan callback must be callable')
    if forward_started is not None and not callable(forward_started):
        raise ValueError('Patrol forward-start callback must be callable')
    if scan_key is not None:
        # Validate the target binding before any game input occurs. It can
        # have modifiers; press_game_key handles their guaranteed release.
        parse_binding(scan_key)
    if not .10 <= probe_interval_s <= .30:
        raise ValueError('Patrol probe interval must be 100-300 ms')
    if not .05 <= max_seconds <= 12.0:
        raise ValueError('Patrol continuous hold outside bounded safety window')
    parsed = [parse_binding(k) for k in (forward_key, turn_left_key, turn_right_key)]
    if any(modifiers for modifiers, _ in parsed):
        raise ValueError('Continuous patrol requires unmodified movement/turn bindings')
    forward, left, right = [key for _, key in parsed]
    if len({forward, left, right}) != 3:
        raise ValueError('Patrol movement and turn keys must be distinct')
    if cancelled and cancelled():
        raise RuntimeError('Patrol cancelled')
    if not game_has_focus(allowed_processes):
        raise RuntimeError('Game lost focus before patrol')
    def read_probe():
        result = probe()
        if not isinstance(result, tuple) or len(result) not in (2, 3):
            raise ValueError('Invalid patrol probe result')
        command, reason = result[:2]
        should_scan = result[2] if len(result) == 3 else False
        if type(should_scan) is not bool or (should_scan and scan_key is None):
            raise ValueError('Invalid patrol moving-scan request')
        if command not in ('forward', 'turn_left', 'turn_right', 'stop'):
            raise ValueError('Invalid patrol steering command')
        # No Tab after a target/death/sensor fault or endpoint stop.
        if command == 'stop' and should_scan:
            raise ValueError('Cannot scan after patrol stop')
        return command, reason, should_scan

    initial, reason, scan_due = read_probe()
    if initial == 'stop':
        return reason
    forward_down = False
    turn_down = None
    try:
        forward_down = True
        pydirectinput.keyDown(forward, _pause=False)
        started = time.monotonic()
        # Start progress timing after the physical key was sent, not when
        # the engine decided it wanted to move (which can be seconds earlier).
        if forward_started is not None:
            forward_started(started)
        deadline = started + max_seconds
        # The initial steering command is applied before the first timer tick.
        command = initial
        while True:
            if cancelled and cancelled():
                raise RuntimeError('Patrol cancelled')
            if not game_has_focus(allowed_processes):
                raise RuntimeError('Game lost focus while patrolling')
            desired = {'turn_left': left, 'turn_right': right}.get(command)
            if desired != turn_down:
                if turn_down is not None:
                    old = turn_down
                    turn_down = None
                    pydirectinput.keyUp(old, _pause=False)
                if desired is not None:
                    turn_down = desired
                    pydirectinput.keyDown(desired, _pause=False)
            if scan_due:
                # W remains held through this keyboard tap; on a failed
                # dispatch the enclosing finally releases all movement keys.
                press_game_key(scan_key, allowed_processes)
                if scan_sent is not None:
                    scan_sent(time.monotonic())
            deadline_tick = min(deadline, time.monotonic() + probe_interval_s)
            while time.monotonic() < deadline_tick:
                if cancelled and cancelled():
                    raise RuntimeError('Patrol cancelled')
                if not game_has_focus(allowed_processes):
                    raise RuntimeError('Game lost focus while patrolling')
                time.sleep(min(.025, max(0., deadline_tick - time.monotonic())))
            if time.monotonic() >= deadline:
                return 'patrol continuous safety interval ended'
            command, reason, scan_due = read_probe()
            if command == 'stop':
                return reason
    finally:
        error = None
        if turn_down is not None:
            try:
                pydirectinput.keyUp(turn_down, _pause=False)
            except Exception as exc:
                error = exc
        if forward_down:
            try:
                pydirectinput.keyUp(forward, _pause=False)
            except Exception as exc:
                if error is None:
                    error = exc
        if error is not None:
            raise RuntimeError('Failed to release patrol movement keys') from error

def hold_game_mouse_forward(allowed_processes: list[str], *,
                            seconds: float, cancelled=None):
    """Move toward the existing camera direction with both mouse buttons.

    Right mouse aligns character heading with camera; pressing left while RMB
    stays down moves forward in WoW. This is ONLY used after camera surveying,
    never for arbitrary blind navigation. Always release both mouse buttons.
    """
    if not .05 <= seconds <= 1.5:
        raise ValueError('Mouse-forward pulse outside 0.05-1.5s safety limits')
    return _mouse_forward_motor(allowed_processes, seconds=seconds,
                                cancelled=cancelled)


def hold_game_mouse_forward_until(allowed_processes: list[str], *,
                                  max_seconds: float, probe, cancelled=None,
                                  probe_interval_s: float = .20):
    """Range-supervised continuous approach using RMB+LMB instead of W.

    Polls the *same* fresh addon/CV stop conditions as continuous W. Unlike W,
    this also aligns body facing to the camera before and during movement.
    """
    if not .05 <= max_seconds <= 30:
        raise ValueError('Mouse-forward approach outside bounded safety window')
    if not .10 <= probe_interval_s <= .75:
        raise ValueError('Mouse-forward probe interval must be 100-750 ms')
    if not callable(probe):
        raise ValueError('Mouse-forward approach requires fresh range and vision probe')
    return _mouse_forward_motor(allowed_processes, seconds=max_seconds,
                                probe=probe, cancelled=cancelled,
                                probe_interval_s=probe_interval_s)


def _mouse_forward_motor(allowed_processes, *, seconds, probe=None,
                         cancelled=None, probe_interval_s=.20):
    """Single ownership scope for both buttons, with fail-safe release."""
    import pydirectinput
    import time

    def check_safe():
        if cancelled and cancelled():
            raise RuntimeError('Mouse-forward movement cancelled')
        if not game_has_focus(allowed_processes):
            raise RuntimeError('Game lost focus during mouse-forward movement')

    check_safe()
    # Exactly like the W motor: check range/health/vision *before* sending
    # any hardware input to avoid a step after a stale engine observation.
    if probe is not None:
        reason = probe()
        if reason:
            return str(reason)

    origin = _cursor_position()
    right_down = left_down = False
    try:
        check_safe()
        right_down = True  # mark ownership first: driver may send then raise
        pydirectinput.mouseDown(button='right')
        # Some WoW clients need a minimal relative motion to enter RMB mouselook
        # and snap the character toward the currently surveyed camera heading.
        time.sleep(.06)
        check_safe()
        pydirectinput.moveRel(1, 0, relative=True)
        check_safe()
        # Recheck after alignment but before moving. A spell could already be
        # in range, or the selected target may have disappeared meanwhile.
        if probe is not None:
            reason = probe()
            if reason:
                return str(reason)
        left_down = True
        pydirectinput.mouseDown(button='left')
        begin = time.monotonic()
        next_probe = begin + probe_interval_s
        deadline = begin + seconds
        while True:
            check_safe()
            now = time.monotonic()
            if now >= deadline:
                return 'approach safety limit reached' if probe is not None else None
            if probe is not None and now >= next_probe:
                reason = probe()
                if reason:
                    return str(reason)
                next_probe = time.monotonic() + probe_interval_s
                continue
            wake = min(deadline, next_probe) if probe is not None else deadline
            time.sleep(min(.03, max(0., wake - now)))
    finally:
        # Release left FIRST, stopping forward motion before releasing RMB.
        # Always attempt both releases if the driver raises during one release.
        release_error = None
        if left_down:
            try:
                pydirectinput.mouseUp(button='left')
            except Exception as exc:
                release_error = exc
        if right_down:
            try:
                pydirectinput.mouseUp(button='right')
            except Exception as exc:
                if release_error is None:
                    release_error = exc
        try:
            _restore_cursor_position(origin, allowed_processes)
        finally:
            if release_error is not None:
                raise RuntimeError('Failed to release mouse-forward buttons') from release_error

def dispatch_game_action(action: str, config, *, duration_s: float | None = None,
                         background: bool = False, target=None, cancelled=None,
                         continuous_range_walk: bool = False, range_probe=None,
                         max_walk_seconds: float | None = None,
                         mouse_forward: bool = False,
                         continuous_patrol_walk: bool = False, patrol_probe=None,
                         patrol_scan_sent=None, patrol_forward_started=None):
    """Send exactly one engine action; camera controls are not keyboard binds.

    All paths are mutually exclusive so a camera/facing action cannot fall
    through into ``config.keys[action]`` (v0.31.1 worker-stop regression).
    The caller handles cast reaction timing and confirmed dispatch bookkeeping.
    """
    # Critical: Esc acts as a game-menu toggle when no target exists. Even a
    # fresh addon sample can go stale between observation and key dispatch.
    # A dedicated /cleartarget macro has no such side effect. This guard must
    # run BEFORE foreground/background send and works with old config.json.
    if action == 'clear_target':
        from .keybindings import unsafe_clear_target_binding
        binding = config.keys.get('clear_target', '')
        if unsafe_clear_target_binding(binding):
            raise RuntimeError(
                'UNSAFE CLEAR TARGET: Escape is blocked because it can open the game menu. '
                'In WoW make a /cleartarget macro, bind it to a dedicated key '
                '(suggested Shift+F12), then set PriestBot Configure spell keys '
                '-> Clear target to the same key. No key was sent.')
    allowed = config.allowed_processes
    if mouse_forward and action != 'move_forward':
        raise ValueError('Mouse-forward movement only supports move_forward')
    if mouse_forward and background:
        raise RuntimeError('Camera-aligned mouse-forward requires foreground input')
    if action == 'align_body_to_camera':
        if background:
            raise RuntimeError('Character alignment requires foreground input')
        return align_game_character_to_camera(allowed, cancelled=cancelled)
    if action == 'camera_pan_right':
        if background:
            raise RuntimeError('Camera survey requires foreground input')
        return drag_game_camera(allowed, pixels=config.camera_search_pixels,
                                cancelled=cancelled)
    if action in ('patrol_jump', 'approach_jump'):
        if background:
            raise RuntimeError('Obstacle jump recovery requires foreground input')
        if cancelled and cancelled():
            raise RuntimeError('Patrol jump cancelled')
        # Reuse the user's existing configurable demo Jump key (Space by
        # default), and hold W briefly so the jump can clear low obstacles.
        return hop_game_forward(allowed, forward_key=config.keys['move_forward'],
                                jump_key=config.learning_demo_keys['jump'],
                                cancelled=cancelled)
    if continuous_patrol_walk:
        if action != 'move_forward' or continuous_range_walk or mouse_forward:
            raise ValueError('Continuous patrol requires exclusive W input')
        if background:
            raise RuntimeError('Continuous patrol requires foreground input')
        return hold_game_patrol_forward_until(
            config.keys['move_forward'], config.keys['turn_left'],
            config.keys['turn_right'], allowed, max_seconds=(max_walk_seconds
            if max_walk_seconds is not None else 10.0), probe=patrol_probe,
            cancelled=cancelled,
            scan_key=(config.keys['next_target'] if
                      config.patrol_moving_scan_enabled else None),
            scan_sent=patrol_scan_sent,
            forward_started=patrol_forward_started)
    if continuous_range_walk:
        if action != 'move_forward':
            raise ValueError('Only forward movement supports continuous range guidance')
        if background:
            raise RuntimeError('Continuous range approach requires foreground input')
        kwargs = dict(max_seconds=max_walk_seconds if max_walk_seconds is not None
                      else config.approach_timeout_s,
                      probe=range_probe, cancelled=cancelled,
                      probe_interval_s=config.range_probe_interval_s)
        if mouse_forward:
            return hold_game_mouse_forward_until(allowed, **kwargs)
        return hold_game_key_until(config.keys['move_forward'], allowed, **kwargs)
    if action in ('strafe_left', 'strafe_right'):
        # Demo movement bindings are user-configurable. No default Q/E press
        # unless the separate defensive-kiting switch is explicitly enabled.
        key = config.learning_demo_keys[action]
        seconds = min(.4, duration_s if duration_s is not None else .24)
        if background:
            raise RuntimeError('Defensive kiting requires foreground input')
        return hold_game_key(key, allowed, seconds=seconds, cancelled=cancelled)
    if action in ('move_forward', 'turn_left', 'turn_right'):
        seconds = (duration_s if duration_s is not None else
                   (config.approach_pulse_s if action == 'move_forward'
                    else config.turn_pulse_s))
        if background:
            from .background_input import post_game_hold
            return post_game_hold(config.keys[action], target, allowed,
                                  seconds=seconds, cancelled=cancelled)
        if mouse_forward:
            return hold_game_mouse_forward(allowed, seconds=seconds, cancelled=cancelled)
        return hold_game_key(config.keys[action], allowed, seconds=seconds,
                             cancelled=cancelled)
    if action not in config.keys:
        raise ValueError(f'Unrecognized game action: {action!r}')
    if background:
        from .background_input import post_game_key
        return post_game_key(config.keys[action], target, allowed,
                             cancelled=cancelled)
    return press_game_key(config.keys[action], allowed)
