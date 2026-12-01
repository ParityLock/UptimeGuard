"""UptimeGuard entry point (GUI tray app + CLI flags: --install, --uninstall, --guard, --status, --debug)."""

from __future__ import annotations

import argparse
import ctypes
import logging
import sys
import threading
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler
from typing import Any

import pystray

from uptimeguard import APP_NAME, APP_VERSION
from uptimeguard.config import ConfigManager
from uptimeguard.i18n import tr
from uptimeguard.icons import render_tray_icon
from uptimeguard.notifications import send_toast
from uptimeguard.scheduler import RebootSchedule, RebootScheduler
from uptimeguard.session import (
    clear_pending_restore,
    execute_reboot,
    restore_session,
    save_session_snapshot,
    should_auto_restore,
)
from uptimeguard.stats import StatsManager
from uptimeguard.telemetry import (
    LEVEL_RANK,
    EventLogCounters,
    SystemSnapshot,
    collect_telemetry,
    is_fullscreen_or_gaming,
    is_in_quiet_hours,
)
from uptimeguard.ui import UIManager
from uptimeguard.watchdog import (
    SingleInstance,
    Win32EventListener,
    install_watchdog_tasks,
    is_watchdog_installed,
    uninstall_watchdog_tasks,
)


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class UptimeGuardApp:
    def __init__(self, debug: bool = False) -> None:
        self.cfg = ConfigManager()
        self.stats = StatsManager(self.cfg.stats_path)
        self.debug = debug
        self._setup_logging()

        self.snooze_until: datetime = datetime.min
        self.last_notify_time: datetime = datetime.min
        self.last_health_check: datetime = datetime.min
        self.last_level: str = "OK"
        self.stop_event = threading.Event()

        self.latest_snapshot: SystemSnapshot = collect_telemetry(self.cfg.data, self.lang(), include_eventlog=True)
        self._cached_events = EventLogCounters(
            sleep_count=self.latest_snapshot.sleep_count,
            hibernate_count=self.latest_snapshot.hibernate_count,
            gpu_resets=self.latest_snapshot.gpu_resets,
            pnp_errors=self.latest_snapshot.pnp_errors,
            shell_crashes=self.latest_snapshot.shell_crashes,
        )
        self.last_health_check = datetime.now()
        self.last_level = self.latest_snapshot.effective_level
        self.stats.record(
            self.latest_snapshot.last_boot,
            self.latest_snapshot.uptime_hours,
            self.latest_snapshot.sleep_count,
            self.latest_snapshot.hibernate_count,
        )

        self._last_icon_sig: tuple[Any, ...] | None = None
        self._menu_lang: str | None = None

        self.ui = UIManager(self)
        self.scheduler = RebootScheduler(on_trigger=self._on_schedule_trigger)
        self.win32_listener = Win32EventListener(
            on_resume=self._on_power_resume,
            on_wake=self._on_second_instance_wake,
        )
        self.tray: pystray.Icon | None = None

    def _setup_logging(self) -> None:
        self.log = logging.getLogger(APP_NAME)
        self.log.setLevel(logging.DEBUG if self.debug else logging.INFO)
        if not self.log.handlers:
            fmt = logging.Formatter("[%(asctime)s] [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
            fh = RotatingFileHandler(self.cfg.log_path, maxBytes=512 * 1024, backupCount=1, encoding="utf-8")
            fh.setFormatter(fmt)
            self.log.addHandler(fh)
            if self.debug:
                sh = logging.StreamHandler(sys.stdout)
                sh.setFormatter(fmt)
                self.log.addHandler(sh)

    def lang(self) -> str:
        return self.cfg.resolved_language()

    def _build_tray_menu(self) -> pystray.Menu:
        lang = self.lang()
        msg_key = "tray_messages_on" if self.cfg.data.get("notificationsEnabled", True) else "tray_messages_off"
        return pystray.Menu(
            pystray.MenuItem(tr(lang, "tray_dashboard"), lambda: self.ui.post(self.ui.show_flyout), default=True),
            pystray.MenuItem(tr(lang, "tray_check"), lambda: self.refresh_now(force_notify=True, force_health=True)),
            pystray.MenuItem(tr(lang, msg_key), lambda: self.toggle_notifications()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(tr(lang, "tray_reboot"), lambda: self.ui.post(self.ui.show_reboot_dialog)),
            pystray.MenuItem(tr(lang, "tray_schedule"), lambda: self.ui.post(self.ui.show_schedule_dialog)),
            pystray.MenuItem(tr(lang, "tray_restore"), lambda: threading.Thread(target=self._run_restore, args=(True,), daemon=True).start()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(tr(lang, "tray_settings"), lambda: self.ui.post(self.ui.show_settings_dialog)),
            pystray.MenuItem(tr(lang, "tray_exit"), lambda: self.quit_app()),
        )

    def _update_tray_visual(self) -> None:
        if not self.tray:
            return
        snap = self.latest_snapshot
        style = str(self.cfg.data.get("iconStyle", "halo"))
        offset_y = int(self.cfg.data.get("iconOffsetY", -2))
        days_bucket = int(snap.uptime_hours // 24) if style == "days" else int(snap.uptime_hours)
        icon_sig = (snap.effective_level, style, offset_y, days_bucket if style == "days" else 0)
        if icon_sig != self._last_icon_sig:
            self._last_icon_sig = icon_sig
            self.tray.icon = render_tray_icon(
                snap.effective_level,
                style=style,
                offset_y=offset_y,
                uptime_hours=snap.uptime_hours,
            )

        title = f"{APP_NAME} | {snap.uptime_str} | {snap.total_sleeps} sleeps"
        self.tray.title = title[:120]

        cur_lang = self.lang()
        if cur_lang != self._menu_lang:
            self._menu_lang = cur_lang
            self.tray.menu = self._build_tray_menu()
            try:
                self.tray.update_menu()
            except Exception:
                pass

    def _can_notify_now(self, force: bool = False) -> bool:
        if force:
            return True
        if not self.cfg.data.get("notificationsEnabled", True):
            return False
        now = datetime.now()
        if now < self.snooze_until:
            return False
        if is_in_quiet_hours(self.cfg.data, now):
            return False
        if self.cfg.data.get("suppressInFullscreen", True) and is_fullscreen_or_gaming():
            return False
        return True

    def _notify_snapshot(self, snap: SystemSnapshot, force: bool = False) -> None:
        if not self._can_notify_now(force=force):
            return
        lang = self.lang()
        reasons_str = f"{snap.fatigue_summary}. " if snap.reasons else ""
        lvl = snap.effective_level
        if lvl == "CRITICAL":
            title = tr(lang, "notify_critical_title", uptime=snap.uptime_str)
            body = tr(lang, "notify_critical_body", reasons=reasons_str, boot=snap.last_boot.strftime("%d.%m %H:%M"))
            send_toast(title, body, urgent=True, fallback_tray=self.tray)
        elif lvl == "ALERT":
            title = tr(lang, "notify_alert_title", uptime=snap.uptime_str)
            body = tr(lang, "notify_alert_body", reasons=reasons_str, s=snap.sleep_count, h=snap.hibernate_count, boot=snap.last_boot.strftime("%d.%m %H:%M"))
            send_toast(title, body, urgent=True, fallback_tray=self.tray)
        elif lvl == "WARN":
            title = tr(lang, "notify_warn_title", uptime=snap.uptime_str)
            body = tr(lang, "notify_warn_body", reasons=reasons_str, s=snap.sleep_count, h=snap.hibernate_count)
            send_toast(title, body, urgent=False, fallback_tray=self.tray)
        elif force:
            title = tr(lang, "notify_ok_title", uptime=snap.uptime_str)
            body = tr(lang, "notify_ok_body", s=snap.sleep_count, h=snap.hibernate_count, rem=snap.hours_to_warn)
            send_toast(title, body, urgent=False, fallback_tray=self.tray)
        self.last_notify_time = datetime.now()
        self.log.info("Notification sent [%s]: %s", lvl, snap.fatigue_summary)

    def refresh_now(self, force_notify: bool = False, force_health: bool = False) -> None:
        now = datetime.now()
        health_interval = max(2, int(self.cfg.data.get("healthCheckIntervalMinutes", 10)))
        need_health = force_health or force_notify or ((now - self.last_health_check).total_seconds() >= health_interval * 60)

        snap = collect_telemetry(
            self.cfg.data,
            self.lang(),
            include_eventlog=need_health,
            cached_events=self._cached_events,
        )
        if need_health:
            self.last_health_check = now
            self._cached_events = EventLogCounters(
                sleep_count=snap.sleep_count,
                hibernate_count=snap.hibernate_count,
                gpu_resets=snap.gpu_resets,
                pnp_errors=snap.pnp_errors,
                shell_crashes=snap.shell_crashes,
            )

        old_level = self.last_level
        self.latest_snapshot = snap
        self.last_level = snap.effective_level

        self.stats.record(snap.last_boot, snap.uptime_hours, snap.sleep_count, snap.hibernate_count)
        self._update_tray_visual()

        level_escalated = LEVEL_RANK.get(snap.effective_level, 0) > LEVEL_RANK.get(old_level, 0)
        if force_notify:
            self._notify_snapshot(snap, force=True)
            return

        # Immediate notification when transitioning UP (e.g. OK -> WARN yellow!)
        if level_escalated and self.cfg.data.get("notifyOnLevelIncrease", True):
            self.log.info("Level escalated: %s -> %s (%s)", old_level, snap.effective_level, snap.fatigue_summary)
            self._notify_snapshot(snap, force=False)
            return

        # Periodic cooldown notifications when already overdue
        if snap.effective_level != "OK":
            cd_map = {
                "WARN": int(self.cfg.data.get("warnCooldownMinutes", 240)),
                "ALERT": int(self.cfg.data.get("alertCooldownMinutes", 60)),
                "CRITICAL": int(self.cfg.data.get("criticalCooldownMinutes", 30)),
            }
            cd = cd_map.get(snap.effective_level, 60)
            elapsed_min = (now - self.last_notify_time).total_seconds() / 60.0
            if self.last_notify_time == datetime.min:
                if self.cfg.data.get("notifyOnStartupIfOverdue", True):
                    self._notify_snapshot(snap, force=False)
            elif elapsed_min >= cd:
                self._notify_snapshot(snap, force=False)

    def toggle_notifications(self) -> bool:
        new_val = not bool(self.cfg.data.get("notificationsEnabled", True))
        self.cfg.data["notificationsEnabled"] = new_val
        self.cfg.save(self.cfg.data)
        self.log.info("Notifications toggled -> %s", "ON" if new_val else "OFF")
        if self.tray:
            self.tray.menu = self._build_tray_menu()
            try:
                self.tray.update_menu()
            except Exception:
                pass
        return new_val

    def snooze_one_hour(self) -> None:
        self.snooze_until = datetime.now() + timedelta(hours=1)
        lang = self.lang()
        send_toast(
            tr(lang, "snooze_title"),
            tr(lang, "snooze_body", until=self.snooze_until.strftime("%H:%M")),
            fallback_tray=self.tray,
        )
        self.log.info("Snoozed until %s", self.snooze_until.strftime("%H:%M"))

    def perform_smart_reboot(self, selected_items: list[dict[str, Any]], copy_last_cmd: bool = True, graceful: bool = True) -> None:
        save_session_snapshot(
            self.cfg.snapshot_path,
            self.cfg.restore_flag_path,
            selected_items,
            copy_last_cmd=copy_last_cmd,
            use_graceful=graceful,
        )
        self.log.info("Initiating Smart Reboot (graceful=%s, items=%d)", graceful, len(selected_items))
        execute_reboot(graceful=graceful, delay_sec=2)

    def perform_clean_reboot(self) -> None:
        clear_pending_restore(self.cfg.restore_flag_path)
        self.log.info("Initiating Clean Reboot")
        execute_reboot(graceful=False, delay_sec=2)

    def _run_restore(self, force: bool = False) -> None:
        apps, folders, terms = restore_session(self.cfg.snapshot_path, self.cfg.restore_flag_path, force=force)
        if apps or folders or terms:
            lang = self.lang()
            send_toast(
                tr(lang, "restore_done_title"),
                tr(lang, "restore_done_body", apps=apps, folders=folders, terms=terms),
                fallback_tray=self.tray,
            )
            self.log.info("Session restored: %d apps, %d folders, %d terminals", apps, folders, terms)

    def _on_power_resume(self) -> None:
        self.log.info("Win32 WM_POWERBROADCAST Resume detected -> scanning fatigue & sleep count")
        self.refresh_now(force_health=True)

    def _on_second_instance_wake(self) -> None:
        self.log.info("Second instance launch detected -> opening flyout dashboard")
        lang = self.lang()
        snap = self.latest_snapshot
        send_toast(
            tr(lang, "already_running_title"),
            tr(lang, "already_running_body", uptime=snap.uptime_str, level=tr(lang, f"level_{snap.effective_level}"), fatigue=snap.fatigue_summary),
            fallback_tray=self.tray,
        )
        self.ui.post(self.ui.show_flyout)

    def _on_schedule_trigger(self, sched: RebootSchedule) -> None:
        self.log.info("Scheduled reboot triggered (%s) -> showing 60s countdown warning", sched.description)
        self.ui.post(lambda: self.ui.show_countdown_warning(sched, seconds=60))

    def _monitor_loop(self) -> None:
        # Notify on startup if already overdue
        if self.latest_snapshot.effective_level != "OK" and self.cfg.data.get("notifyOnStartupIfOverdue", True):
            self._notify_snapshot(self.latest_snapshot, force=False)

        while not self.stop_event.is_set():
            interval = max(15, int(self.cfg.data.get("checkIntervalSeconds", 60)))
            if self.stop_event.wait(interval):
                break
            try:
                self.refresh_now(force_notify=False, force_health=False)
            except Exception as e:
                self.log.exception("Monitor loop error: %s", e)

    def quit_app(self) -> None:
        self.log.info("Exiting UptimeGuard.")
        self.stop_event.set()
        self.scheduler.cancel()
        self.win32_listener.stop()
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.ui.shutdown()

    def run(self) -> None:
        self.log.info("Starting %s v%s (lang=%s)", APP_NAME, APP_VERSION, self.lang())
        self.win32_listener.start()

        # Auto-restore session if a real reboot just happened after Smart Reboot
        if should_auto_restore(self.cfg.restore_flag_path):
            threading.Thread(target=self._run_restore, args=(False,), daemon=True).start()

        snap = self.latest_snapshot
        style = str(self.cfg.data.get("iconStyle", "halo"))
        offset_y = int(self.cfg.data.get("iconOffsetY", -2))
        self._last_icon_sig = (snap.effective_level, style, offset_y, int(snap.uptime_hours // 24) if style == "days" else 0)
        self._menu_lang = self.lang()

        icon_img = render_tray_icon(
            snap.effective_level,
            style=style,
            offset_y=offset_y,
            uptime_hours=snap.uptime_hours,
        )
        self.tray = pystray.Icon(
            APP_NAME,
            icon_img,
            f"{APP_NAME} | {snap.uptime_str} | {snap.total_sleeps} sleeps",
            self._build_tray_menu(),
        )

        threading.Thread(target=self._monitor_loop, daemon=True, name="MonitorLoop").start()
        threading.Thread(target=self.tray.run, daemon=True, name="TrayThread").start()

        self.ui.run_mainloop()


def print_cli_status() -> None:
    cfg = ConfigManager()
    lang = cfg.resolved_language()
    snap = collect_telemetry(cfg.data, lang, include_eventlog=True)
    stats = StatsManager(cfg.stats_path)
    wd = is_watchdog_installed()
    print(f"\n=== {APP_NAME} v{APP_VERSION} Status ===")
    print(f"Last real boot : {snap.last_boot.strftime('%d.%m.%Y %H:%M:%S')}")
    print(f"Current uptime : {snap.uptime_str} ({snap.uptime_hours} h)")
    print(f"Sleep / Hibern : {snap.sleep_count} sleep | {snap.hibernate_count} hibernate (total: {snap.total_sleeps})")
    print(f"Effective lvl  : {snap.effective_level} (uptime={snap.uptime_level}, fatigue={snap.fatigue_level})")
    print(f"Fatigue state  : {snap.fatigue_summary}")
    print(f"Kernel / UI    : NonPagedPool={snap.nonpaged_mb}MB | DWM={snap.dwm_mb}MB | ExplorerHandles={snap.explorer_handles} | PendingWU={snap.pending_reboot}")
    print(f"Longest streak : {stats.longest_streak_hours()} h | Avg: {stats.average_uptime_hours()} h")
    print(f"Watchdog tasks : {'INSTALLED' if wd else 'NOT INSTALLED'}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} v{APP_VERSION}")
    parser.add_argument("--install", action="store_true", help="Install Task Scheduler autostart & 5-min watchdog")
    parser.add_argument("--uninstall", action="store_true", help="Remove Task Scheduler autostart & watchdog")
    parser.add_argument("--guard", action="store_true", help="Silent watchdog check (revive app if not running)")
    parser.add_argument("--status", action="store_true", help="Print current system uptime & fatigue telemetry")
    parser.add_argument("--debug", action="store_true", help="Print live logs to console")
    args = parser.parse_args()

    if args.status:
        print_cli_status()
        return 0

    if args.install:
        ok, msg = install_watchdog_tasks()
        print(f"Install Watchdog: {'OK' if ok else 'FAILED'} ({msg})")
        return 0 if ok else 1

    if args.uninstall:
        ok, msg = uninstall_watchdog_tasks()
        print(f"Uninstall Watchdog: {'OK' if ok else 'FAILED'} ({msg})")
        return 0 if ok else 1

    single = SingleInstance()

    if args.guard:
        if single.already_running:
            single.release()
            return 0
    elif single.already_running:
        single.notify_existing()
        single.release()
        return 0

    _enable_dpi_awareness()
    try:
        app = UptimeGuardApp(debug=args.debug)
        app.run()
    finally:
        single.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
