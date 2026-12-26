"""The flight recorder: writes each session to the PC, spots problems and keeps pictures of them.

Everything stays in the recordings folder next to the app. It must never disturb the
game, so any failure here switches the recording off and lets the bot play on.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
import queue
import re
import shutil
import threading
from typing import Callable

from . import __version__
from .input_control import FocusLost
from .problems import Spotter
from .recording import FILE, FOCUS_LOST, SUMMARY, Note, Pause, Tick, Writer, settings_of
from .scorecard import Scorecard, describe

MAX_BYTES = 500 * 1024 * 1024   # for all sessions together
MAX_PROBLEMS = 40               # with pictures, per session
MIN_SECONDS = 10                # a shorter session without problems is not kept
SAVE_EVERY_MS = 60_000
NAME = re.compile(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d")


def sessions(folder: Path) -> list[Path]:
    """Recorded sessions, oldest first. Anything else in the folder is left alone."""
    try:
        return sorted(p for p in folder.iterdir() if NAME.fullmatch(p.name) and p.is_dir() and not p.is_symlink())
    except OSError:
        return []


def prune(folder: Path, limit: int = MAX_BYTES, keep: Path | None = None) -> None:
    """Delete the oldest sessions until the rest fits."""
    found = sessions(folder)
    sizes = {p: sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) for p in found}
    total = sum(sizes.values())
    for path in found:
        if total <= limit:
            break
        if path != keep:
            shutil.rmtree(path, ignore_errors=True)
            total -= sizes[path]


def summaries(folder: Path, count: int = 20) -> list[dict]:
    """The latest sessions, newest first."""
    found = []
    for path in reversed(sessions(folder)):
        try:
            found.append({**json.loads((path / SUMMARY).read_text(encoding="utf-8")), "folder": path.name})
        except (OSError, ValueError):
            continue
        if len(found) == count:
            break
    return found


class Camera:
    """Keeps small pictures of the last seconds, and writes them down when something happens.

    `open_grab` is called on the camera's own thread and returns a function that gives
    an image of the WoW window, or None while WoW is not the active window.
    """
    EVERY_S = 2.0
    BEFORE = 5
    SMALL = 960

    def __init__(self, folder: Path, open_grab: Callable[[], Callable]):
        self.folder, self.open_grab = folder, open_grab
        self.jobs: queue.Queue = queue.Queue()
        self.recent: deque = deque(maxlen=self.BEFORE)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def save(self, name: str) -> list[str]:
        """Ask for pictures. Returns the names the files will have, if WoW can be seen."""
        self.jobs.put(name)
        return [f"{name}-before.jpg", f"{name}.jpg"]

    def close(self) -> None:
        self.jobs.put(None)
        self.thread.join(5)

    def _run(self) -> None:
        try:
            grab = self.open_grab()
            while True:
                try:
                    name = self.jobs.get(timeout=self.EVERY_S)
                except queue.Empty:
                    image = grab()
                    if image is not None:
                        image.thumbnail((self.SMALL, self.SMALL))
                        self.recent.append(image)
                    continue
                if name is None:
                    return
                self._write(name, grab())
        except Exception:
            return  # pictures are extra: the recording goes on without them

    def _write(self, name: str, image) -> None:
        from PIL import Image
        if self.recent:  # all of them below each other, oldest at the top
            width, height = max(i.width for i in self.recent), sum(i.height for i in self.recent)
            sheet, y = Image.new("RGB", (width, height)), 0
            for small in self.recent:
                sheet.paste(small, (0, y))
                y += small.height
            sheet.save(self.folder / f"{name}-before.jpg", quality=70)
        if image is not None:
            image.save(self.folder / f"{name}.jpg", quality=85)


def windows_grab(allowed: list[str]) -> Callable[[], Callable]:
    """Pictures of the inside of the WoW window, and only while it is the active one."""
    def open_grab():
        from mss import mss
        from PIL import Image
        from .input_control import game_has_focus
        from .motor import game_area
        sct = mss()

        def grab():
            area = game_area() if game_has_focus(allowed) else None
            if area is None:
                return None
            shot = sct.grab(area)
            if game_area() != area or not game_has_focus(allowed):
                return None  # another window came to the front meanwhile
            return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return grab
    return open_grab


def _safely(method):
    def run(self, *args, **options):
        if self.broken:
            return None
        try:
            return method(self, *args, **options)
        except Exception as exc:
            self.broken = True
            self.report("log", f"The recording stopped: {exc!r}. PriestBot plays on.")
            return None
    return run


class Flight:
    """Called by the bot at every step. Only `mark` may come from another thread."""

    def __init__(self, folder: Path, cfg, live: bool, report: Callable[[str, object], None],
                 open_grab: Callable | None = None, moves: bool = True, limit: int = MAX_BYTES,
                 wall=datetime.now):
        """`report(kind, value)` tells the window about problems. `folder` holds all sessions."""
        self.root, self.cfg, self.live, self.report, self.limit, self.wall = folder, cfg, live, report, limit, wall
        self.broken, self.moves = False, moves
        self.open_grab = open_grab
        self.camera: Camera | None = None
        self.writer: Writer | None = None
        self.folder: Path | None = None
        self.spotter, self.score = Spotter(live), Scorecard()
        self.problems: list[dict] = []
        self.marks: queue.SimpleQueue = queue.SimpleQueue()
        self.tick: Tick | None = None
        self.settings: dict = {}
        self.paused: Pause | None = None
        self.begin_ms: int | None = None
        self.now_ms = self.saved_ms = 0
        self._open()

    @_safely
    def _open(self) -> None:
        self.started = self.wall()
        self.folder = self.root / self.started.strftime("%Y-%m-%d_%H-%M-%S")
        self.folder.mkdir(parents=True)
        prune(self.root, self.limit, self.folder)
        self.settings = settings_of(self.cfg)
        self.writer = Writer(self.folder / FILE, {
            "version": __version__, "started": self.started.isoformat(timespec="seconds"), "live": self.live,
            "moves": self.moves, "settings": self.settings})
        if self.open_grab:
            self.camera = Camera(self.folder, self.open_grab)

    # ------------------------------------------------------------ from the bot
    def watch(self, look: Callable[[], float | None]) -> Callable[[], float | None]:
        """Remember what each search for the nameplate returned, so a replay sees the same."""
        def watched():
            try:
                angle = look()
            except FocusLost:
                if self.tick:
                    self.tick.looks.append(FOCUS_LOST)
                raise
            if self.tick:
                self.tick.looks.append(angle)
            return angle
        return watched

    @_safely
    def see(self, now: float, state, keys: dict[str, str]) -> None:
        self._finish()
        settings = settings_of(self.cfg)
        changed = {k: v for k, v in settings.items() if v != self.settings[k]}
        self.settings = settings
        self.tick = Tick(round(now * 1000), state, keys, settings=changed or None)

    @_safely
    def decided(self, decision, bodies: int, killed: bool) -> None:
        self.tick.decision, self.tick.bodies, self.tick.killed = decision, bodies, killed

    @_safely
    def pressed(self, action: str) -> None:
        self.tick.pressed = action

    @_safely
    def pause(self, now: float, reason: str, blind: bool = False) -> None:
        self._finish()
        event, old = Pause(round(now * 1000), reason, blind), self.paused
        if old is None or (old.reason, old.blind) != (reason, blind) or event.ms - old.ms >= 1000:
            self.paused = event
            self._add(event)

    @_safely
    def note(self, text: str) -> None:
        if self.begin_ms is not None:
            self.writer.write(Note(self.tick.ms if self.tick else self.now_ms, text))

    def mark(self) -> None:
        """The player saw something wrong."""
        self.marks.put("You marked this moment")

    def close(self) -> dict | None:
        """Finish the files. Returns the summary, or None if nothing was kept."""
        self._end()
        if self.camera:
            self.camera.close()
        if self.writer:
            try:
                self.writer.close()
            except OSError:
                pass
        return self._keep()

    # ---------------------------------------------------------------- inside
    @_safely
    def _end(self) -> None:
        self._finish()

    @_safely
    def _keep(self) -> dict | None:
        if self.now_ms - (self.begin_ms or 0) < MIN_SECONDS * 1000 and not self.problems:
            shutil.rmtree(self.folder, ignore_errors=True)
            return None
        for problem in self.problems:  # without those that could not be taken
            problem["pictures"] = [name for name in problem["pictures"] if (self.folder / name).is_file()]
        summary = self._save()
        prune(self.root, self.limit, self.folder)
        return summary

    def _finish(self) -> None:
        """The last look is complete once the next thing happens."""
        tick, self.tick = self.tick, None
        if tick:
            self.paused = None
            self._add(tick)

    def _add(self, event) -> None:
        if self.begin_ms is None:
            self.begin_ms = self.saved_ms = event.ms
        self.now_ms = event.ms
        self.writer.write(event)
        self.score.see(event)
        for problem in self.spotter.see(event):
            self._problem(problem.kind, problem.text)
        while not self.marks.empty():
            self._problem("marked", self.marks.get())
        if event.ms - self.saved_ms >= SAVE_EVERY_MS:
            self.saved_ms = event.ms
            self._save()

    def _problem(self, kind: str, text: str) -> None:
        self.score.problem(kind)
        pictures = []
        if self.camera and len(self.problems) < MAX_PROBLEMS:
            pictures = self.camera.save(f"{len(self.problems) + 1:02d}-{kind.replace(' ', '-')}")
        self.writer.write(Note(self.now_ms, f"{kind}: {text}", "problem", pictures))
        self.problems.append({"second": round((self.now_ms - self.begin_ms) / 1000, 1), "clock":
                              self.wall().strftime("%H:%M:%S"), "kind": kind, "text": text, "pictures": pictures})
        self.report("problem", (kind, text))

    def _save(self) -> dict:
        summary = {"version": __version__, "started": self.started.isoformat(timespec="seconds"), "live": self.live,
                   **self.score.result(), "problems": self.problems}
        path = self.folder / SUMMARY
        part = path.with_suffix(".tmp")
        part.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
        part.replace(path)
        return summary


def closing_line(summary: dict, folder: Path) -> str:
    earlier = [s for s in summaries(folder) if s["started"] != summary["started"] and s["live"] == summary["live"]]
    return "Session: " + describe(summary, earlier)
