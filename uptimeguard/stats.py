"""Local streak history and uptime statistics (stats.json)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


class StatsManager:
    def __init__(self, stats_path: Path) -> None:
        self.path = stats_path
        self.data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                with self.path.open("r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {
            "longestStreakHours": 0.0,
            "sessions": [],  # list of {bootIso, peakHours, sleeps, hibernates}
        }

    def _save(self) -> None:
        try:
            with self.path.open("w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def record(self, last_boot: datetime, uptime_hours: float, sleeps: int, hibernates: int) -> None:
        boot_iso = last_boot.strftime("%Y-%m-%dT%H:%M")
        sessions: list[dict[str, Any]] = self.data.setdefault("sessions", [])

        found = None
        for s in sessions:
            if s.get("bootIso") == boot_iso:
                found = s
                break

        if found is None:
            found = {
                "bootIso": boot_iso,
                "peakHours": uptime_hours,
                "sleeps": sleeps,
                "hibernates": hibernates,
            }
            sessions.append(found)
            # Keep last 60 sessions
            if len(sessions) > 60:
                del sessions[:-60]
        else:
            found["peakHours"] = max(float(found.get("peakHours", 0.0)), uptime_hours)
            found["sleeps"] = max(int(found.get("sleeps", 0)), sleeps)
            found["hibernates"] = max(int(found.get("hibernates", 0)), hibernates)

        longest = max(float(self.data.get("longestStreakHours", 0.0)), uptime_hours)
        self.data["longestStreakHours"] = round(longest, 2)
        self._save()

    def longest_streak_hours(self) -> float:
        return float(self.data.get("longestStreakHours", 0.0))

    def average_uptime_hours(self) -> float:
        sessions = self.data.get("sessions", [])
        if not sessions:
            return 0.0
        vals = [float(s.get("peakHours", 0.0)) for s in sessions if s.get("peakHours", 0) > 0]
        if not vals:
            return 0.0
        return round(sum(vals) / len(vals), 1)
