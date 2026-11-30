"""Native Windows telemetry: real boot time, EventLog sleep/fatigue, kernel pool, fullscreen detect."""

from __future__ import annotations

import ctypes
import re
import winreg
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import psutil

from .i18n import format_duration, tr

LEVEL_RANK = {"OK": 0, "WARN": 1, "ALERT": 2, "CRITICAL": 3}


def higher_level(a: str, b: str) -> str:
    return b if LEVEL_RANK.get(b, 0) > LEVEL_RANK.get(a, 0) else a


class _PERFORMANCE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("CommitTotal", ctypes.c_size_t),
        ("CommitLimit", ctypes.c_size_t),
        ("CommitPeak", ctypes.c_size_t),
        ("PhysicalTotal", ctypes.c_size_t),
        ("PhysicalAvailable", ctypes.c_size_t),
        ("SystemCache", ctypes.c_size_t),
        ("KernelTotal", ctypes.c_size_t),
        ("KernelPaged", ctypes.c_size_t),
        ("KernelNonpaged", ctypes.c_size_t),
        ("PageSize", ctypes.c_size_t),
        ("HandleCount", ctypes.c_ulong),
        ("ProcessCount", ctypes.c_ulong),
        ("ThreadCount", ctypes.c_ulong),
    ]


def get_nonpaged_pool_mb() -> int:
    """Fast (<1ms) Non-Paged Pool reading via psapi.GetPerformanceInfo."""
    try:
        pi = _PERFORMANCE_INFORMATION()
        pi.cb = ctypes.sizeof(pi)
        if ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(pi), pi.cb):
            bytes_val = pi.KernelNonpaged * pi.PageSize
            return int(round(bytes_val / (1024 * 1024)))
    except Exception:
        pass
    return 0


def is_fullscreen_or_gaming() -> bool:
    """Detect fullscreen apps / DirectX games / Presentation Mode via SHQueryUserNotificationState."""
    try:
        state = ctypes.c_int(0)
        hr = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
        if hr == 0:
            # Only suppress for genuine fullscreen D3D (3) or Presentation Mode (4); state 2 (QUNS_BUSY) fires on normal Windows 11 desktops
            return state.value in (3, 4)
    except Exception:
        pass
    return False


def is_in_quiet_hours(cfg: dict[str, Any], now: datetime | None = None) -> bool:
    if not cfg.get("quietHoursEnabled", False):
        return False
    now = now or datetime.now()
    try:
        sh, sm = [int(x) for x in str(cfg.get("quietHoursStart", "23:00")).split(":")]
        eh, em = [int(x) for x in str(cfg.get("quietHoursEnd", "08:00")).split(":")]
        cur = now.hour * 60 + now.minute
        start = sh * 60 + sm
        end = eh * 60 + em
        if start <= end:
            return start <= cur < end
        return cur >= start or cur < end
    except Exception:
        return False


def check_pending_windows_reboot() -> bool:
    """Check Windows Update / CBS pending reboot registry keys."""
    keys = [
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired",
    ]
    for path in keys:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path):
                return True
        except OSError:
            continue
    return False


def get_real_boot_time() -> datetime:
    """Real OS boot time (catches Fast Startup accurately, matches Win32_OperatingSystem.LastBootUpTime)."""
    # GetTickCount64 measures elapsed ms since last real boot (including sleep/hibernate time)
    ms = ctypes.windll.kernel32.GetTickCount64()
    return datetime.fromtimestamp(datetime.now().timestamp() - (ms / 1000.0))


def _query_event_log_xml(channel: str, xpath: str, max_events: int = 200) -> list[str]:
    """Query Windows Event Log natively via win32evtlog (fast, no subprocess)."""
    results: list[str] = []
    try:
        import win32evtlog

        handle = win32evtlog.EvtQuery(
            channel,
            win32evtlog.EvtQueryChannelPath | win32evtlog.EvtQueryReverseDirection,
            xpath,
            None,
        )
        while len(results) < max_events:
            events = win32evtlog.EvtNext(handle, min(32, max_events - len(results)))
            if not events:
                break
            for ev in events:
                xml = win32evtlog.EvtRender(ev, win32evtlog.EvtRenderEventXml)
                results.append(xml)
    except Exception:
        pass
    return results


@dataclass
class SystemSnapshot:
    last_boot: datetime
    uptime_seconds: float
    uptime_hours: float
    uptime_str: str
    uptime_level: str
    fatigue_level: str
    effective_level: str
    sleep_count: int
    hibernate_count: int
    total_sleeps: int
    gpu_resets: int
    pnp_errors: int
    shell_crashes: int
    pending_reboot: bool
    nonpaged_mb: int
    dwm_mb: int
    explorer_handles: int
    reasons: list[str] = field(default_factory=list)
    fatigue_summary: str = ""
    hours_to_warn: float = 0.0
    hours_to_alert: float = 0.0


@dataclass
class EventLogCounters:
    sleep_count: int = 0
    hibernate_count: int = 0
    gpu_resets: int = 0
    pnp_errors: int = 0
    shell_crashes: int = 0


def query_eventlog_counters(since: datetime) -> EventLogCounters:
    c = EventLogCounters()
    boot_utc = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    sys_xpath = (
        f"*[System[(EventID=506 or EventID=42 or EventID=4101 or EventID=219) "
        f"and TimeCreated[@SystemTime>='{boot_utc}']]]"
    )
    for xml in _query_event_log_xml("System", sys_xpath, max_events=250):
        if "Microsoft-Windows-Kernel-Power" in xml:
            if "<EventID>506</EventID>" in xml or ">506</EventID>" in xml:
                c.sleep_count += 1
            elif "<EventID>42</EventID>" in xml or ">42</EventID>" in xml:
                m = re.search(r"Name=['\"]TargetState['\"]>(\d+)<", xml)
                target = int(m.group(1)) if m else 0
                if target == 5:
                    c.hibernate_count += 1
                elif target == 4:
                    c.sleep_count += 1
        elif "Name='Display'" in xml or 'Name="Display"' in xml:
            if ">4101</EventID>" in xml:
                c.gpu_resets += 1
        elif "Microsoft-Windows-Kernel-PnP" in xml and ">219</EventID>" in xml:
            c.pnp_errors += 1

    app_xpath = (
        f"*[System[Provider[@Name='Application Error'] and EventID=1000 "
        f"and TimeCreated[@SystemTime>='{boot_utc}']]]"
    )
    for xml in _query_event_log_xml("Application", app_xpath, max_events=40):
        low = xml.lower()
        if "dwm.exe" in low or "explorer.exe" in low:
            c.shell_crashes += 1
    return c


def collect_telemetry(
    cfg: dict[str, Any],
    lang: str,
    include_eventlog: bool = True,
    cached_events: EventLogCounters | None = None,
) -> SystemSnapshot:
    now = datetime.now()
    last_boot = get_real_boot_time()
    uptime_sec = max(0.0, (now - last_boot).total_seconds())
    uptime_hours = round(uptime_sec / 3600.0, 2)

    warn_h = float(cfg.get("warnHours", 48))
    alert_h = float(cfg.get("alertHours", 72))
    crit_h = float(cfg.get("criticalHours", 120))

    uptime_level = "OK"
    if uptime_hours >= crit_h:
        uptime_level = "CRITICAL"
    elif uptime_hours >= alert_h:
        uptime_level = "ALERT"
    elif uptime_hours >= warn_h:
        uptime_level = "WARN"

    if include_eventlog:
        ev = query_eventlog_counters(last_boot)
    elif cached_events is not None:
        ev = cached_events
    else:
        ev = EventLogCounters()

    sleep_count = ev.sleep_count
    hibernate_count = ev.hibernate_count
    gpu_resets = ev.gpu_resets
    pnp_errors = ev.pnp_errors
    shell_crashes = ev.shell_crashes

    pending_reboot = check_pending_windows_reboot()
    nonpaged_mb = get_nonpaged_pool_mb()

    dwm_mb = 0
    explorer_handles = 0
    for proc in psutil.process_iter(["name", "memory_info", "num_handles"]):
        try:
            name = (proc.info.get("name") or "").lower()
            if name == "dwm.exe":
                mi = proc.info.get("memory_info")
                if mi:
                    dwm_mb = max(dwm_mb, int(round(mi.rss / (1024 * 1024))))
            elif name == "explorer.exe":
                nh = proc.info.get("num_handles") or 0
                explorer_handles = max(explorer_handles, int(nh))
        except Exception:
            continue

    fcfg = cfg.get("fatigue", {})
    fatigue_level = "OK"
    reasons: list[str] = []

    if hibernate_count >= int(fcfg.get("alertHibernateCount", 6)):
        fatigue_level = higher_level(fatigue_level, "ALERT")
        reasons.append(tr(lang, "reason_hibs", n=hibernate_count))
    elif hibernate_count >= int(fcfg.get("warnHibernateCount", 3)):
        fatigue_level = higher_level(fatigue_level, "WARN")
        reasons.append(tr(lang, "reason_hibs", n=hibernate_count))

    if sleep_count >= int(fcfg.get("alertSleepCount", 25)):
        fatigue_level = higher_level(fatigue_level, "ALERT")
        reasons.append(tr(lang, "reason_sleeps", n=sleep_count))
    elif sleep_count >= int(fcfg.get("warnSleepCount", 12)):
        fatigue_level = higher_level(fatigue_level, "WARN")
        reasons.append(tr(lang, "reason_sleeps", n=sleep_count))

    if gpu_resets >= 3:
        fatigue_level = higher_level(fatigue_level, "ALERT")
        reasons.append(tr(lang, "reason_gpu", n=gpu_resets))
    elif gpu_resets >= 1:
        fatigue_level = higher_level(fatigue_level, "WARN")
        reasons.append(tr(lang, "reason_gpu", n=gpu_resets))

    if pnp_errors >= 3:
        fatigue_level = higher_level(fatigue_level, "WARN")
        reasons.append(tr(lang, "reason_pnp", n=pnp_errors))

    if shell_crashes >= 1:
        fatigue_level = higher_level(fatigue_level, "WARN")
        reasons.append(tr(lang, "reason_shell", n=shell_crashes))

    if pending_reboot:
        fatigue_level = higher_level(fatigue_level, "WARN")
        reasons.append(tr(lang, "reason_wu"))

    if nonpaged_mb >= int(fcfg.get("warnNonPagedPoolMB", 1800)):
        fatigue_level = higher_level(fatigue_level, "WARN")
        reasons.append(tr(lang, "reason_np", mb=nonpaged_mb))

    if dwm_mb >= int(fcfg.get("warnDwmRamMB", 1200)):
        fatigue_level = higher_level(fatigue_level, "WARN")
        reasons.append(tr(lang, "reason_dwm", mb=dwm_mb))

    if explorer_handles >= int(fcfg.get("warnExplorerHandles", 20000)):
        fatigue_level = higher_level(fatigue_level, "WARN")
        reasons.append(tr(lang, "reason_exp", n=explorer_handles))

    effective = higher_level(uptime_level, fatigue_level)
    summary = ", ".join(reasons) if reasons else tr(lang, "fresh_state")

    return SystemSnapshot(
        last_boot=last_boot,
        uptime_seconds=uptime_sec,
        uptime_hours=uptime_hours,
        uptime_str=format_duration(uptime_sec, lang),
        uptime_level=uptime_level,
        fatigue_level=fatigue_level,
        effective_level=effective,
        sleep_count=sleep_count,
        hibernate_count=hibernate_count,
        total_sleeps=sleep_count + hibernate_count,
        gpu_resets=gpu_resets,
        pnp_errors=pnp_errors,
        shell_crashes=shell_crashes,
        pending_reboot=pending_reboot,
        nonpaged_mb=nonpaged_mb,
        dwm_mb=dwm_mb,
        explorer_handles=explorer_handles,
        reasons=reasons,
        fatigue_summary=summary,
        hours_to_warn=round(max(0.0, warn_h - uptime_hours), 1),
        hours_to_alert=round(max(0.0, alert_h - uptime_hours), 1),
    )
