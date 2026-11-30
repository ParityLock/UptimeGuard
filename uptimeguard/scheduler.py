"""Reboot Scheduler: delay (N min), wall-clock time (HH:MM), or on process exit, with warning callback."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

import psutil


@dataclass
class RebootSchedule:
    mode: str  # "delay", "time", "process"
    target_time: datetime | None = None
    process_name: str = ""
    smart_reboot: bool = True
    description: str = ""


class RebootScheduler:
    def __init__(self, on_trigger: Callable[[RebootSchedule], None]) -> None:
        self.on_trigger = on_trigger
        self.active: RebootSchedule | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def schedule_delay(self, minutes: int, smart: bool = True) -> RebootSchedule:
        self.cancel()
        target = datetime.now() + timedelta(minutes=max(1, minutes))
        sched = RebootSchedule(
            mode="delay",
            target_time=target,
            smart_reboot=smart,
            description=f"{target.strftime('%H:%M')} (+{minutes}m)",
        )
        self._start(sched)
        return sched

    def schedule_at_time(self, hhmm: str, smart: bool = True) -> RebootSchedule:
        self.cancel()
        now = datetime.now()
        h, m = [int(x) for x in hhmm.strip().split(":")]
        target = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        sched = RebootSchedule(
            mode="time",
            target_time=target,
            smart_reboot=smart,
            description=target.strftime("%d.%m %H:%M"),
        )
        self._start(sched)
        return sched

    def schedule_on_process_exit(self, process_name: str, smart: bool = True) -> RebootSchedule:
        self.cancel()
        pname = process_name.strip()
        if not pname.lower().endswith(".exe"):
            pname += ".exe"
        sched = RebootSchedule(
            mode="process",
            process_name=pname,
            smart_reboot=smart,
            description=f"after {pname} exits",
        )
        self._start(sched)
        return sched

    def cancel(self) -> None:
        self._stop_event.set()
        self.active = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._stop_event.clear()

    def _start(self, sched: RebootSchedule) -> None:
        self.active = sched
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, args=(sched,), daemon=True, name="RebootScheduler")
        self._thread.start()

    def _loop(self, sched: RebootSchedule) -> None:
        while not self._stop_event.is_set():
            if sched.mode in ("delay", "time") and sched.target_time:
                if datetime.now() >= sched.target_time:
                    self.active = None
                    self.on_trigger(sched)
                    return
            elif sched.mode == "process":
                target_low = sched.process_name.lower()
                alive = any(
                    (p.info.get("name") or "").lower() == target_low
                    for p in psutil.process_iter(["name"])
                )
                if not alive:
                    self.active = None
                    self.on_trigger(sched)
                    return
            self._stop_event.wait(3.0)
