"""Configuration management and application data paths."""

from __future__ import annotations

import copy
import json
import locale
import os
import sys
from pathlib import Path
from typing import Any


def get_app_dir() -> Path:
    """Directory where the executable or main.py resides."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_data_dir() -> Path:
    """User-writable data directory (%LOCALAPPDATA%\\UptimeGuard or portable)."""
    portable_marker = get_app_dir() / "portable.flag"
    if portable_marker.exists():
        data_dir = get_app_dir() / "data"
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        data_dir = Path(base) / "UptimeGuard"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def detect_default_language() -> str:
    """Auto-detect Ukrainian vs English from Windows locale."""
    try:
        loc = locale.getlocale()[0] or ""
        if loc.lower().startswith(("uk", "ua")):
            return "uk"
    except Exception:
        pass
    try:
        import ctypes

        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        if (lang_id & 0xFF) == 0x22:  # LANG_UKRAINIAN
            return "uk"
    except Exception:
        pass
    return "en"


DEFAULT_CONFIG: dict[str, Any] = {
    "language": "auto",  # "auto", "en", "uk"
    "warnHours": 48,
    "alertHours": 72,
    "criticalHours": 120,
    "checkIntervalSeconds": 60,
    "healthCheckIntervalMinutes": 10,
    "warnCooldownMinutes": 240,
    "alertCooldownMinutes": 60,
    "criticalCooldownMinutes": 30,
    "notifyOnStartupIfOverdue": True,
    "notifyOnLevelIncrease": True,
    "notificationsEnabled": True,
    "quietHoursEnabled": False,
    "quietHoursStart": "23:00",
    "quietHoursEnd": "08:00",
    "suppressInFullscreen": True,
    "iconStyle": "halo",  # "halo", "ring", "days"
    "iconOffsetY": -2,  # -6 to +6 px on 32x32 canvas
    "themeLegacy": False,
    "themeLight": False,
    "themeDark": True,
    "themeFrutigerAero": False,
    "frutigerAeroUnlocked": False,
    "fatigue": {
        "warnSleepCount": 12,
        "alertSleepCount": 25,
        "warnHibernateCount": 3,
        "alertHibernateCount": 6,
        "warnNonPagedPoolMB": 1800,
        "warnDwmRamMB": 1200,
        "warnExplorerHandles": 20000,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


class ConfigManager:
    def __init__(self) -> None:
        self.data_dir = get_data_dir()
        self.config_path = self.data_dir / "config.json"
        self.log_path = self.data_dir / "uptimeguard.log"
        self.stats_path = self.data_dir / "stats.json"
        self.snapshot_path = self.data_dir / "session-snapshot.json"
        self.restore_flag_path = self.data_dir / "restore-pending.flag"
        self.data: dict[str, Any] = self.load()

    def load(self) -> dict[str, Any]:
        if not self.config_path.exists():
            cfg = copy.deepcopy(DEFAULT_CONFIG)
            self.save(cfg)
            return cfg
        try:
            with self.config_path.open("r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                return copy.deepcopy(DEFAULT_CONFIG)
            cfg = _deep_merge(DEFAULT_CONFIG, raw)
            return self._sanitize(cfg)
        except Exception:
            return copy.deepcopy(DEFAULT_CONFIG)

    @staticmethod
    def _sanitize(cfg: dict[str, Any]) -> dict[str, Any]:
        def clamp_int(d: dict[str, Any], key: str, lo: int, hi: int, default: int) -> None:
            try:
                val = int(d.get(key, default))
                d[key] = max(lo, min(hi, val))
            except Exception:
                d[key] = default

        clamp_int(cfg, "warnHours", 1, 2000, 48)
        clamp_int(cfg, "alertHours", 2, 3000, 72)
        clamp_int(cfg, "criticalHours", 3, 5000, 120)
        if cfg["alertHours"] <= cfg["warnHours"]:
            cfg["alertHours"] = cfg["warnHours"] + 1
        if cfg["criticalHours"] <= cfg["alertHours"]:
            cfg["criticalHours"] = cfg["alertHours"] + 1
        clamp_int(cfg, "checkIntervalSeconds", 15, 3600, 60)
        clamp_int(cfg, "healthCheckIntervalMinutes", 2, 120, 10)
        clamp_int(cfg, "iconOffsetY", -6, 6, -2)
        if cfg.get("iconStyle") not in ("halo", "ring", "days"):
            cfg["iconStyle"] = "halo"
        if cfg.get("language") not in ("auto", "en", "uk"):
            cfg["language"] = "auto"

        def sanitize_bool(d: dict[str, Any], key: str, default: bool) -> None:
            val = d.get(key, default)
            if isinstance(val, bool):
                d[key] = val
            elif isinstance(val, (int, float)):
                d[key] = bool(val)
            elif isinstance(val, str):
                low = val.strip().lower()
                if low in ("true", "1", "yes", "on"):
                    d[key] = True
                elif low in ("false", "0", "no", "off"):
                    d[key] = False
                else:
                    d[key] = default
            else:
                d[key] = default

        sanitize_bool(cfg, "notificationsEnabled", True)
        sanitize_bool(cfg, "themeLegacy", False)
        sanitize_bool(cfg, "themeLight", False)
        sanitize_bool(cfg, "themeDark", True)
        sanitize_bool(cfg, "themeFrutigerAero", False)
        sanitize_bool(cfg, "frutigerAeroUnlocked", False)

        if not cfg["frutigerAeroUnlocked"]:
            cfg["themeFrutigerAero"] = False
        if cfg["themeLight"] and cfg["themeDark"]:
            cfg["themeDark"] = False
        if not cfg["themeFrutigerAero"] and not cfg["themeDark"] and not cfg["themeLight"]:
            cfg["themeDark"] = True

        fcfg = cfg.get("fatigue")
        if not isinstance(fcfg, dict):
            fcfg = copy.deepcopy(DEFAULT_CONFIG["fatigue"])
            cfg["fatigue"] = fcfg
        clamp_int(fcfg, "warnSleepCount", 1, 500, 12)
        clamp_int(fcfg, "alertSleepCount", 2, 1000, 25)
        clamp_int(fcfg, "warnHibernateCount", 1, 200, 3)
        clamp_int(fcfg, "alertHibernateCount", 2, 500, 6)
        clamp_int(fcfg, "warnNonPagedPoolMB", 128, 65536, 1800)
        clamp_int(fcfg, "warnDwmRamMB", 128, 32768, 1200)
        clamp_int(fcfg, "warnExplorerHandles", 1000, 500000, 20000)
        return cfg

    def save(self, cfg: dict[str, Any] | None = None) -> None:
        if cfg is not None:
            self.data = cfg
        try:
            with self.config_path.open("w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def resolved_language(self) -> str:
        lang = self.data.get("language", "auto")
        if lang in ("en", "uk"):
            return lang
        return detect_default_language()
