"""Recurring schedule runner for Town Hall (e.g. weekly project health reviews)."""

from __future__ import annotations

import datetime as dt
import math
import re
import threading
import time
import uuid
from typing import Callable

from .adapter import ParticipantAdapter
from .engine import EventCallback, TownHallEngine
from .models import ScheduleSpec, SessionRecord
from .store import TownHallStore

_HOURS_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")

OnScheduleFinished = Callable[[ScheduleSpec, SessionRecord], None]


def _window(allowed_hours: str) -> tuple[int, int] | None:
    """Start and end in minutes, or None when the text is not a valid window."""
    m = _HOURS_RE.match(allowed_hours)
    if not m:
        return None
    sh, sm, eh, em = (int(x) for x in m.groups())
    start, end = sh * 60 + sm, eh * 60 + em
    if sm > 59 or em > 59 or start >= 24 * 60 or end > 24 * 60:
        return None
    return start, end


def check_schedule(schedule: ScheduleSpec) -> None:
    """Refuse a new schedule that could never run.

    Rows already stored are not checked when they load, so one bad row cannot hide the others.
    """
    if schedule.allowed_hours.strip() and _window(schedule.allowed_hours) is None:
        raise ValueError(f"allowed hours must look like 09:00-21:00, not {schedule.allowed_hours!r}")
    if not math.isfinite(schedule.interval_hours):
        raise ValueError("the interval must be a number of hours")
    schedule.to_session_config()


def in_allowed_hours(allowed_hours: str, now_dt: dt.datetime | None = None) -> bool:
    """Check whether `now_dt` falls inside an optional `HH:MM-HH:MM` window.

    Empty string means always allowed. Supports windows that cross midnight
    (e.g. `22:00-06:00`). Malformed windows fail closed (return False).
    """
    spec = (allowed_hours or "").strip()
    if not spec:
        return True
    window = _window(spec)
    if window is None:
        return False
    start, end = window
    cur_dt = now_dt or dt.datetime.now()
    cur = cur_dt.hour * 60 + cur_dt.minute
    if start == end:
        return True
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


def is_schedule_due(
    schedule: ScheduleSpec,
    *,
    now_ts: float | None = None,
    now_dt: dt.datetime | None = None,
) -> bool:
    """Return True when an enabled schedule is inside its allowed hours and its interval elapsed."""
    if not schedule.enabled:
        return False
    ts = time.time() if now_ts is None else float(now_ts)
    cur_dt = now_dt or dt.datetime.fromtimestamp(ts)
    if not in_allowed_hours(schedule.allowed_hours, cur_dt):
        return False
    if schedule.last_run_at <= 0:
        return True
    return (ts - schedule.last_run_at) >= (schedule.interval_hours * 3600.0)


class TownHallScheduler:
    """Evaluates stored `ScheduleSpec` rows and executes due sessions without overlap."""

    def __init__(
        self,
        store: TownHallStore,
        adapter: ParticipantAdapter | dict[str, ParticipantAdapter],
        *,
        on_event: EventCallback | None = None,
        on_finished: OnScheduleFinished | None = None,
    ):
        self.store = store
        self.adapter = adapter
        self._on_event = on_event
        self._on_finished = on_finished
        self._run_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def run_schedule(
        self,
        schedule: ScheduleSpec,
        *,
        now_ts: float | None = None,
        cancel_event: threading.Event | None = None,
    ) -> SessionRecord:
        """Run one schedule immediately and save its session, including one that could not run."""
        run_ts = time.time() if now_ts is None else float(now_ts)
        sid = uuid.uuid4().hex[:12]
        # Count the run before it starts. After a crash or an error, the next tick must not
        # repeat a review that may already have used quota.
        self.store.mark_schedule_run(schedule.id, run_ts, sid)
        return self._run(schedule, sid, run_ts, cancel_event)

    def _run(
        self, schedule: ScheduleSpec, sid: str, run_ts: float, cancel_event: threading.Event | None,
    ) -> SessionRecord:
        try:
            engine = TownHallEngine(self.adapter, on_event=self._on_event, checkpoints=self.store)
            record = engine.run(schedule.to_session_config(), session_id=sid, cancel_event=cancel_event)
        except Exception as exc:
            record = self.store.get(sid) or SessionRecord(
                id=sid, topic=schedule.topic, mode=schedule.mode, status="failed", workspace=schedule.workspace,
                language=schedule.language, participants=list(schedule.participants), started_at=run_ts,
            )
            record.status = "failed"
            record.error = str(exc) or exc.__class__.__name__
            record.finished_at = time.time()
        self.store.save(record)
        if self._on_finished is not None:
            try:
                self._on_finished(schedule, record)
            except Exception:
                pass
        return record

    def tick(
        self,
        *,
        now_ts: float | None = None,
        now_dt: dt.datetime | None = None,
        cancel_event: threading.Event | None = None,
    ) -> list[SessionRecord]:
        """Run all currently due schedules sequentially; skips immediately if another tick is running."""
        if not self._run_lock.acquire(blocking=False):
            return []
        try:
            ran: list[SessionRecord] = []
            for listed in self.store.list_schedules():
                if cancel_event is not None and cancel_event.is_set():
                    break
                # The schedule before this one may have run for an hour. Meanwhile somebody may have
                # paused, changed or run this one, so read it again and use the current time.
                sched = self.store.get_schedule(listed.id)
                ts = time.time() if now_ts is None else float(now_ts)
                if sched is None or not is_schedule_due(sched, now_ts=ts, now_dt=now_dt):
                    continue
                sid = uuid.uuid4().hex[:12]
                if self.store.claim_schedule(sched, ts, sid):
                    ran.append(self._run(sched, sid, ts, cancel_event))
            return ran
        finally:
            self._run_lock.release()

    def start_background(self, *, poll_seconds: float = 60.0) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.tick(cancel_event=self._stop_event)
                except Exception:
                    pass
                self._stop_event.wait(max(1.0, float(poll_seconds)))

        self._thread = threading.Thread(target=_loop, name="townhall-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
