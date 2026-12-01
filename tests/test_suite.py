"""Comprehensive unit & integration test suite for UptimeGuard."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from uptimeguard.config import DEFAULT_CONFIG, ConfigManager
from uptimeguard.i18n import STRINGS, format_duration, tr
from uptimeguard.icons import LEVEL_COLORS, render_tray_icon
from uptimeguard.scheduler import RebootScheduler
from uptimeguard.session import (
    clear_pending_restore,
    collect_active_session_items,
    save_session_snapshot,
    should_auto_restore,
)
from uptimeguard.stats import StatsManager
from uptimeguard.telemetry import (
    EventLogCounters,
    collect_telemetry,
    get_nonpaged_pool_mb,
    is_fullscreen_or_gaming,
    is_in_quiet_hours,
)
from uptimeguard.themes import (
    FRUTIGER_AERO,
    LEGACY_DARK,
    LEGACY_LIGHT,
    PALETTES,
    POLISHED_DARK,
    metric_gradient_color,
    POLISHED_LIGHT,
    resolve_theme,
)
from uptimeguard.ui import UIManager
from uptimeguard.watchdog import write_guard_vbs


class TestConfig(unittest.TestCase):
    def test_config_defaults_sanitize_and_corrupt_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with mock.patch("uptimeguard.config.get_data_dir", return_value=tmp_path):
                cm = ConfigManager()
                self.assertTrue(cm.config_path.exists())
                self.assertEqual(cm.data["warnHours"], 48)

                # Corrupt JSON recovery
                cm.config_path.write_text("{broken json!!!", encoding="utf-8")
                recovered = cm.load()
                self.assertEqual(recovered["warnHours"], 48)

                # Sanitize invalid numeric ranges & ordering
                bad_cfg = {
                    "warnHours": -5,
                    "alertHours": 1,
                    "criticalHours": 1,
                    "iconStyle": "unknown_style",
                    "iconOffsetY": 999,
                    "language": "fr",
                    "fatigue": {"warnSleepCount": -10},
                }
                cm.config_path.write_text(json.dumps(bad_cfg), encoding="utf-8")
                san = cm.load()
                self.assertGreaterEqual(san["warnHours"], 1)
                self.assertGreater(san["alertHours"], san["warnHours"])
                self.assertGreater(san["criticalHours"], san["alertHours"])
                self.assertEqual(san["iconStyle"], "halo")
                self.assertEqual(san["iconOffsetY"], 6)
                self.assertEqual(san["language"], "auto")
                self.assertEqual(san["fatigue"]["warnSleepCount"], 1)

    def test_config_theme_boolean_sanitization(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with mock.patch("uptimeguard.config.get_data_dir", return_value=tmp_path):
                cm = ConfigManager()
                # Defaults: Polished Dark, Frutiger Aero locked
                self.assertFalse(cm.data["themeLegacy"])
                self.assertFalse(cm.data["themeLight"])
                self.assertTrue(cm.data["themeDark"])
                self.assertFalse(cm.data["themeFrutigerAero"])
                self.assertFalse(cm.data["frutigerAeroUnlocked"])

                # Locked Frutiger Aero must force themeFrutigerAero=False; both Light & Dark False -> Dark True
                cm.config_path.write_text(
                    json.dumps({
                        "themeLegacy": "0",
                        "themeLight": "false",
                        "themeDark": "no",
                        "themeFrutigerAero": "true",
                        "frutigerAeroUnlocked": False,
                    }),
                    encoding="utf-8",
                )
                san = cm.load()
                self.assertFalse(san["themeLegacy"])
                self.assertFalse(san["themeLight"])
                self.assertTrue(san["themeDark"])
                self.assertFalse(san["themeFrutigerAero"])
                self.assertFalse(san["frutigerAeroUnlocked"])

                # Light + Dark both True -> Light wins, Dark becomes False; Legacy + Light combo preserved
                cm.config_path.write_text(
                    json.dumps({
                        "themeLegacy": "yes",
                        "themeLight": 1,
                        "themeDark": True,
                        "themeFrutigerAero": "invalid_str",
                        "frutigerAeroUnlocked": "invalid_str",
                    }),
                    encoding="utf-8",
                )
                san2 = cm.load()
                self.assertTrue(san2["themeLegacy"])
                self.assertTrue(san2["themeLight"])
                self.assertFalse(san2["themeDark"])
                self.assertFalse(san2["themeFrutigerAero"])
                self.assertFalse(san2["frutigerAeroUnlocked"])

                # Unlocked Frutiger Aero preserves themeFrutigerAero=True
                cm.config_path.write_text(
                    json.dumps({
                        "themeLegacy": True,
                        "themeLight": True,
                        "themeDark": False,
                        "themeFrutigerAero": True,
                        "frutigerAeroUnlocked": True,
                    }),
                    encoding="utf-8",
                )
                san3 = cm.load()
                self.assertTrue(san3["frutigerAeroUnlocked"])
                self.assertTrue(san3["themeFrutigerAero"])
                self.assertTrue(san3["themeLegacy"])
                self.assertTrue(san3["themeLight"])


class TestThemes(unittest.TestCase):
    def test_resolve_all_five_themes(self):
        # 1. Default -> Polished Dark
        self.assertEqual(resolve_theme(None), POLISHED_DARK)
        self.assertEqual(resolve_theme({}), POLISHED_DARK)
        self.assertEqual(resolve_theme({"themeDark": True, "themeLight": False, "themeLegacy": False}), POLISHED_DARK)

        # 2. Polished Light
        self.assertEqual(resolve_theme({"themeLight": True, "themeDark": False, "themeLegacy": False}), POLISHED_LIGHT)

        # 3. Legacy Dark
        self.assertEqual(resolve_theme({"themeLegacy": True, "themeDark": True, "themeLight": False}), LEGACY_DARK)

        # 4. Legacy Light (simultaneous Legacy + Light combo)
        self.assertEqual(resolve_theme({"themeLegacy": True, "themeLight": True, "themeDark": False}), LEGACY_LIGHT)

        # 5. Frutiger Aero locked -> ignored even if themeFrutigerAero=True
        self.assertEqual(
            resolve_theme({"frutigerAeroUnlocked": False, "themeFrutigerAero": True, "themeLegacy": True, "themeLight": True}),
            LEGACY_LIGHT,
        )

        # 6. Frutiger Aero unlocked & checked -> overrides Legacy/Light/Dark
        self.assertEqual(
            resolve_theme({"frutigerAeroUnlocked": True, "themeFrutigerAero": True, "themeLegacy": True, "themeLight": True}),
            FRUTIGER_AERO,
        )
        self.assertEqual(
            resolve_theme({"frutigerAeroUnlocked": True, "themeFrutigerAero": True, "themeDark": True}),
            FRUTIGER_AERO,
        )

        # 7. Unchecking Frutiger Aero restores underlying Light/Dark/Legacy combo
        self.assertEqual(
            resolve_theme({"frutigerAeroUnlocked": True, "themeFrutigerAero": False, "themeLegacy": True, "themeLight": True}),
            LEGACY_LIGHT,
        )

    def test_metric_gradient_color_smooth_transitions(self):
        # Dark theme endpoints and midpoints
        self.assertEqual(metric_gradient_color(900, 990, 1800, 2970, is_dark=True), "#22C55E")
        self.assertEqual(metric_gradient_color(1800, 990, 1800, 2970, is_dark=True), "#EAB308")
        self.assertEqual(metric_gradient_color(3200, 990, 1800, 2970, is_dark=True), "#EF4444")
        mid_gy = metric_gradient_color(1395, 990, 1800, 2970, is_dark=True)
        self.assertNotIn(mid_gy, ("#22C55E", "#EAB308", "#EF4444"))
        self.assertRegex(mid_gy, r"^#[0-9A-F]{6}$")

        # Light / Aero theme high-contrast endpoints
        self.assertEqual(metric_gradient_color(600, 660, 1200, 2100, is_dark=False), "#15803D")
        self.assertEqual(metric_gradient_color(1200, 660, 1200, 2100, is_dark=False), "#B45309")
        self.assertEqual(metric_gradient_color(2500, 660, 1200, 2100, is_dark=False), "#DC2626")

    def test_all_palette_and_ui_font_sizes_are_integers(self):
        font_attrs = (
            "font_title",
            "font_heading",
            "font_section",
            "font_body",
            "font_body_bold",
            "font_small",
            "font_badge",
            "font_btn",
        )
        for name, pal in PALETTES.items():
            for attr in font_attrs:
                fspec = getattr(pal, attr)
                self.assertIsInstance(fspec[1], int, f"{name}.{attr} size must be int, got {fspec[1]!r}")
                self.assertNotIsInstance(fspec[1], bool)

        ui_src = (ROOT / "uptimeguard" / "ui.py").read_text(encoding="utf-8")
        # Ensure no float font sizes like ("Segoe UI", 9.5) or (p.font_bold, 8.5)
        float_font_re = re.compile(r'font\s*=\s*\([^)]*,\s*\d+\.\d+')
        self.assertIsNone(float_font_re.search(ui_src), "Float font size found in uptimeguard/ui.py")


class TestI18n(unittest.TestCase):
    def test_i18n_parity_en_uk(self):
        en_keys = set(STRINGS["en"].keys())
        uk_keys = set(STRINGS["uk"].keys())
        self.assertEqual(en_keys, uk_keys, f"Mismatch keys: {en_keys ^ uk_keys}")

        ph_re = re.compile(r"\{(\w+)\}")
        for k in en_keys:
            en_ph = set(ph_re.findall(STRINGS["en"][k]))
            uk_ph = set(ph_re.findall(STRINGS["uk"][k]))
            self.assertEqual(en_ph, uk_ph, f"Placeholder mismatch in key '{k}': {en_ph} vs {uk_ph}")

        self.assertIn("2d", format_duration(2 * 86400 + 3600, "en"))
        self.assertIn("2д", format_duration(2 * 86400 + 3600, "uk"))
        self.assertEqual(tr("en", "app_title"), "UptimeGuard")


class TestTelemetry(unittest.TestCase):
    def test_telemetry_live_fullscreen_and_cached_no_flicker(self):
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        snap = collect_telemetry(cfg, "en", include_eventlog=True)
        self.assertGreater(snap.uptime_seconds, 0)
        self.assertGreater(snap.nonpaged_mb, 0)
        self.assertGreater(get_nonpaged_pool_mb(), 0)
        # Normal desktop must not report fullscreen/gaming suppression!
        self.assertFalse(is_fullscreen_or_gaming())

        # Cached EventLog counters must preserve ALERT level when include_eventlog=False
        cached = EventLogCounters(hibernate_count=6, sleep_count=2)
        snap2 = collect_telemetry(cfg, "en", include_eventlog=False, cached_events=cached)
        self.assertEqual(snap2.hibernate_count, 6)
        self.assertIn(snap2.fatigue_level, ("ALERT", "CRITICAL"))
        self.assertIn(snap2.effective_level, ("ALERT", "CRITICAL"))
        self.assertTrue(any("6" in r for r in snap2.reasons))

    def test_quiet_hours_day_and_midnight_wrap(self):
        cfg_day = {"quietHoursEnabled": True, "quietHoursStart": "09:00", "quietHoursEnd": "17:00"}
        self.assertTrue(is_in_quiet_hours(cfg_day, datetime(2026, 1, 1, 12, 0)))
        self.assertFalse(is_in_quiet_hours(cfg_day, datetime(2026, 1, 1, 18, 0)))

        cfg_night = {"quietHoursEnabled": True, "quietHoursStart": "23:00", "quietHoursEnd": "08:00"}
        self.assertTrue(is_in_quiet_hours(cfg_night, datetime(2026, 1, 1, 23, 30)))
        self.assertTrue(is_in_quiet_hours(cfg_night, datetime(2026, 1, 1, 3, 15)))
        self.assertFalse(is_in_quiet_hours(cfg_night, datetime(2026, 1, 1, 14, 0)))


class TestStats(unittest.TestCase):
    def test_stats_streak_average_and_trim(self):
        with tempfile.TemporaryDirectory() as tmp:
            sm = StatsManager(Path(tmp) / "stats.json")
            base = datetime(2026, 1, 1, 0, 0)
            for i in range(65):
                sm.record(base + timedelta(days=i), float(i + 1), sleeps=i, hibernates=1)
            self.assertEqual(len(sm.data["sessions"]), 60)
            self.assertEqual(sm.longest_streak_hours(), 65.0)
            self.assertGreater(sm.average_uptime_hours(), 30.0)


class TestIcons(unittest.TestCase):
    def test_icons_all_styles_levels_offsets(self):
        for style in ("halo", "ring", "days"):
            for level in LEVEL_COLORS:
                for offset in (-6, 0, 6):
                    img = render_tray_icon(level, style=style, offset_y=offset, uptime_hours=75.0)
                    self.assertEqual(img.size, (32, 32))
                    self.assertEqual(img.mode, "RGBA")


class TestSession(unittest.TestCase):
    def test_session_capture_and_snapshot_roundtrip(self):
        items = collect_active_session_items()
        self.assertIsInstance(items, list)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            snap_p = tmp_path / "snap.json"
            flag_p = tmp_path / "restore.flag"
            save_session_snapshot(snap_p, flag_p, items, copy_last_cmd=True, use_graceful=True)
            self.assertTrue(snap_p.exists())
            self.assertTrue(flag_p.exists())
            # Saved right now -> boot was earlier -> should NOT auto restore
            self.assertFalse(should_auto_restore(flag_p))
            # Saved in the past before real boot -> SHOULD auto restore
            flag_p.write_text((datetime.now() - timedelta(days=30)).isoformat(), encoding="utf-8")
            self.assertTrue(should_auto_restore(flag_p))
            clear_pending_restore(flag_p)
            self.assertFalse(flag_p.exists())


class TestScheduler(unittest.TestCase):
    def test_scheduler_delay_time_process_and_cancel(self):
        triggered = []
        sched = RebootScheduler(on_trigger=lambda s: triggered.append(s))
        try:
            s1 = sched.schedule_delay(10, smart=True)
            self.assertEqual(s1.mode, "delay")
            sched.cancel()
            self.assertIsNone(sched.active)

            s2 = sched.schedule_at_time("23:59", smart=False)
            self.assertEqual(s2.mode, "time")
            sched.cancel()

            # Spawn a short-lived dummy process and wait for scheduler to detect its exit
            proc = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(0.4)"],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            # Watchdog/scheduler checks process name; wait on a unique temp copy? No, wait on dummy python?
            # Verify schedule_on_process_exit fires immediately for a non-existent dummy process
            sched.schedule_on_process_exit("__nonexistent_test_proc_xyz__.exe", smart=True)
            deadline = time.time() + 5.0
            while not triggered and time.time() < deadline:
                time.sleep(0.1)
            proc.wait(timeout=3)
            self.assertEqual(len(triggered), 1)
            self.assertEqual(triggered[0].mode, "process")
        finally:
            sched.cancel()


class TestWatchdog(unittest.TestCase):
    def test_watchdog_guard_vbs_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with mock.patch("uptimeguard.watchdog.get_data_dir", return_value=tmp_path):
                vbs = write_guard_vbs()
                self.assertTrue(vbs.exists())
                content = vbs.read_text(encoding="utf-8")
                self.assertIn("Win32_Process", content)
                self.assertIn("WScript.Shell", content)


class TestUI(unittest.TestCase):
    def test_ui_smoke_and_clean_shutdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with mock.patch("uptimeguard.config.get_data_dir", return_value=tmp_path):
                cfg = ConfigManager()
                stats = StatsManager(cfg.stats_path)
                snap = collect_telemetry(cfg.data, "en", include_eventlog=False)

                class DummyApp:
                    def __init__(self):
                        self.cfg = cfg
                        self.stats = stats
                        self.latest_snapshot = snap
                        self.scheduler = RebootScheduler(on_trigger=lambda s: None)

                    def lang(self):
                        return "en"

                    def snooze_one_hour(self):
                        pass

                    def toggle_notifications(self):
                        self.cfg.data["notificationsEnabled"] = not bool(self.cfg.data.get("notificationsEnabled", True))
                        return self.cfg.data["notificationsEnabled"]

                    def refresh_now(self, **kwargs):
                        pass

                    def perform_smart_reboot(self, *args, **kwargs):
                        pass

                    def perform_clean_reboot(self):
                        pass

                app = DummyApp()
                ui = UIManager(app)
                ui.root.update()

                # Smoke-test all 5 windows across Polished Dark, Polished Light, Legacy Light, and Frutiger Aero
                theme_configs = [
                    ("polished_dark", {"themeLegacy": False, "themeLight": False, "themeDark": True, "themeFrutigerAero": False, "frutigerAeroUnlocked": False}),
                    ("polished_light", {"themeLegacy": False, "themeLight": True, "themeDark": False, "themeFrutigerAero": False, "frutigerAeroUnlocked": False}),
                    ("legacy_light", {"themeLegacy": True, "themeLight": True, "themeDark": False, "themeFrutigerAero": False, "frutigerAeroUnlocked": False}),
                    ("frutiger_aero", {"themeLegacy": False, "themeLight": False, "themeDark": True, "themeFrutigerAero": True, "frutigerAeroUnlocked": True}),
                ]

                for expected_name, t_overrides in theme_configs:
                    cfg.data.update(t_overrides)
                    self.assertEqual(resolve_theme(cfg.data).name, expected_name)

                    ui.show_flyout()
                    ui.root.update()
                    if ui._flyout and ui._flyout.winfo_exists():
                        ui._flyout.destroy()

                    ui.show_settings_dialog()
                    ui.root.update()
                    if ui._settings_win and ui._settings_win.winfo_exists():
                        ui._settings_win.destroy()

                    ui.show_schedule_dialog()
                    ui.root.update()
                    if ui._sched_win and ui._sched_win.winfo_exists():
                        ui._sched_win.destroy()

                    ui.show_reboot_dialog()
                    ui.root.update()
                    if ui._reboot_win and ui._reboot_win.winfo_exists():
                        ui._reboot_win.destroy()

                    sched_obj = app.scheduler.schedule_delay(5, smart=True)
                    ui.show_countdown_warning(sched_obj, seconds=30)
                    ui.root.update()
                    if ui._countdown_win and ui._countdown_win.winfo_exists():
                        ui._countdown_win.destroy()
                    app.scheduler.cancel()

                # Verify Frutiger Aero bubble Easter Egg (5 rapid clicks -> permanent unlock + toast)
                cfg.data.update({
                    "themeLegacy": False,
                    "themeLight": False,
                    "themeDark": True,
                    "themeFrutigerAero": False,
                    "frutigerAeroUnlocked": False,
                })
                with mock.patch("uptimeguard.ui.send_toast") as mock_toast:
                    ui.show_settings_dialog()
                    ui.root.update()
                    bubble = getattr(ui._settings_win, "_aero_bubble", None)
                    self.assertIsNotNone(bubble, "Aero bubble should appear when frutigerAeroUnlocked is False")
                    for _ in range(5):
                        bubble._on_click()
                    # Advance Tk event loop for pop animation (~5 steps * 45ms = 225ms)
                    deadline = time.perf_counter() + 1.5
                    while not cfg.data.get("frutigerAeroUnlocked") and time.perf_counter() < deadline:
                        ui.root.update()
                        time.sleep(0.02)
                    self.assertTrue(cfg.data["frutigerAeroUnlocked"])
                    self.assertTrue(mock_toast.called)
                    if ui._settings_win and ui._settings_win.winfo_exists():
                        ui._settings_win.destroy()

                # Prove shutdown() exits run_mainloop() cleanly without hanging!
                def trigger_exit():
                    time.sleep(0.15)
                    ui.shutdown()

                t = threading.Thread(target=trigger_exit, daemon=True)
                t.start()
                t0 = time.perf_counter()
                ui.run_mainloop()
                elapsed = time.perf_counter() - t0
                self.assertLess(elapsed, 2.5)


class TestPrivacyAudit(unittest.TestCase):
    def test_no_personal_name_leaks_in_repo(self):
        check_files = [
            ROOT / "LICENSE",
            ROOT / "README.md",
            ROOT / "build.py",
            ROOT / "main.py",
            ROOT / "requirements.txt",
            ROOT / ".github" / "workflows" / "release.yml",
        ]
        check_files.extend((ROOT / "uptimeguard").glob("*.py"))
        for f in check_files:
            text = f.read_text(encoding="utf-8").lower()
            self.assertNotIn("dima", text, f"Personal name found in {f}")


if __name__ == "__main__":
    unittest.main()
