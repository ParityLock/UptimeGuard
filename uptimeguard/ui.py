"""Dark Windows 11 Tkinter UI: Tray Flyout Dashboard, Smart Reboot, Settings, Scheduler, and Countdown."""

from __future__ import annotations

import ctypes
import queue
import re
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

import psutil
import win32api

from . import APP_NAME, APP_VERSION
from .i18n import format_duration, tr
from .scheduler import RebootSchedule
from .session import collect_active_session_items
from .telemetry import SystemSnapshot
from .watchdog import install_watchdog_tasks, is_watchdog_installed, uninstall_watchdog_tasks

BG_DARK = "#18181C"
BG_CARD = "#222228"
BG_INPUT = "#2B2B33"
BORDER = "#34343E"
FG_MAIN = "#F0F0F5"
FG_MUTED = "#A0A0B2"
BTN_GRAY = "#353540"
ACCENT_GREEN = "#229654"
ACCENT_ORANGE = "#D96B27"
ACCENT_RED = "#DC2626"
ACCENT_BLUE = "#3B82F6"

LEVEL_HEX = {
    "OK": "#22C55E",
    "WARN": "#EAB308",
    "ALERT": "#F97316",
    "CRITICAL": "#DC2626",
}


def _apply_dark_titlebar(win: tk.Toplevel) -> None:
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def _get_work_area(root: tk.Tk) -> tuple[int, int, int, int]:
    try:
        mon = win32api.MonitorFromPoint((0, 0))
        info = win32api.GetMonitorInfo(mon)
        work = info.get("Work")
        if work and len(work) == 4:
            return (int(work[0]), int(work[1]), int(work[2]), int(work[3]))
    except Exception:
        pass
    return (0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 48)


def _valid_hhmm(val: str) -> bool:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", val.strip())
    if not m:
        return False
    h, mn = int(m.group(1)), int(m.group(2))
    return 0 <= h <= 23 and 0 <= mn <= 59


def _make_btn(
    parent,
    text: str,
    cmd: Callable[[], None],
    bg: str = BTN_GRAY,
    fg: str = FG_MAIN,
    width: int | None = None,
    font=("Segoe UI Semibold", 9),
):
    btn = tk.Button(
        parent,
        text=text,
        command=cmd,
        bg=bg,
        fg=fg,
        activebackground=bg,
        activeforeground="#FFFFFF",
        relief="flat",
        bd=0,
        padx=12,
        pady=6,
        cursor="hand2",
        font=font,
    )
    if width:
        btn.configure(width=width)
    return btn


class UIManager:
    """Owns the Tkinter event loop on the main thread; all UI calls are marshaled via post()."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.root = tk.Tk()
        self.root.withdraw()
        self._queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._flyout: tk.Toplevel | None = None
        self._settings_win: tk.Toplevel | None = None
        self._reboot_win: tk.Toplevel | None = None
        self._sched_win: tk.Toplevel | None = None
        self._countdown_win: tk.Toplevel | None = None
        self._running = True

    def post(self, fn: Callable[[], None]) -> None:
        self._queue.put(fn)

    def run_mainloop(self) -> None:
        self._poll_queue()
        self.root.mainloop()

    def shutdown(self) -> None:
        # Keep _running True until _do_quit runs inside _poll_queue so root.quit() actually executes!
        self.post(self._do_quit)

    def _do_quit(self) -> None:
        self._running = False
        for w in (self._flyout, self._settings_win, self._reboot_win, self._sched_win, self._countdown_win):
            try:
                if w and w.winfo_exists():
                    w.destroy()
            except Exception:
                pass
        try:
            self.root.quit()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def _poll_queue(self) -> None:
        if not self._running:
            return
        try:
            while True:
                fn = self._queue.get_nowait()
                try:
                    fn()
                except Exception:
                    pass
                if not self._running:
                    return
        except queue.Empty:
            pass
        if self._running:
            self.root.after(80, self._poll_queue)

    # ------------------------------------------------------------------
    # 1. Tray Flyout Dashboard
    # ------------------------------------------------------------------
    def show_flyout(self) -> None:
        if self._flyout and self._flyout.winfo_exists():
            self._flyout.destroy()
            self._flyout = None
            return

        snap: SystemSnapshot = self.app.latest_snapshot
        lang = self.app.lang()
        lvl_color = LEVEL_HEX.get(snap.effective_level, "#22C55E")

        win = tk.Toplevel(self.root)
        self._flyout = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=BORDER)

        card = tk.Frame(win, bg=BG_DARK, padx=16, pady=14)
        card.pack(fill="both", expand=True, padx=1, pady=1)

        # Header with explicit close button
        hdr = tk.Frame(card, bg=BG_DARK)
        hdr.pack(fill="x")
        tk.Label(hdr, text=f"{APP_NAME} v{APP_VERSION}", bg=BG_DARK, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side="left")

        close_btn = tk.Button(
            hdr,
            text="×",
            command=win.destroy,
            bg=BG_DARK,
            fg=FG_MUTED,
            activebackground=BG_CARD,
            activeforeground=FG_MAIN,
            relief="flat",
            bd=0,
            cursor="hand2",
            font=("Segoe UI Bold", 11),
            padx=4,
            pady=0,
        )
        close_btn.pack(side="right", padx=(6, 0))

        pill = tk.Label(
            hdr,
            text=tr(lang, f"level_{snap.effective_level}"),
            bg=lvl_color,
            fg="#111115",
            font=("Segoe UI Bold", 8),
            padx=8,
            pady=2,
        )
        pill.pack(side="right")

        # Big Uptime
        tk.Label(card, text=snap.uptime_str, bg=BG_DARK, fg=FG_MAIN, font=("Segoe UI Semibold", 22)).pack(anchor="w", pady=(6, 0))
        tk.Label(
            card,
            text=f"{tr(lang, 'last_boot')}: {snap.last_boot.strftime('%d.%m.%Y %H:%M')}",
            bg=BG_DARK,
            fg=FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 10))

        # Stats box
        box = tk.Frame(card, bg=BG_CARD, padx=12, pady=10)
        box.pack(fill="x", pady=(0, 10))

        def row(lbl: str, val: str, val_color: str = FG_MAIN):
            r = tk.Frame(box, bg=BG_CARD)
            r.pack(fill="x", pady=2)
            tk.Label(r, text=lbl, bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(side="left")
            tk.Label(r, text=val, bg=BG_CARD, fg=val_color, font=("Segoe UI Semibold", 9)).pack(side="right")

        row(tr(lang, "sleeps"), f"{snap.sleep_count}  |  {tr(lang, 'hibernates')}: {snap.hibernate_count}")
        fat_clr = FG_MAIN if snap.fatigue_level == "OK" else LEVEL_HEX.get(snap.fatigue_level, FG_MAIN)
        row(tr(lang, "fatigue"), snap.fatigue_summary[:34] + ("..." if len(snap.fatigue_summary) > 34 else ""), fat_clr)
        row(tr(lang, "kernel_metrics"), f"NP {snap.nonpaged_mb}MB | DWM {snap.dwm_mb}MB | Hnd {snap.explorer_handles}")

        longest_h = self.app.stats.longest_streak_hours()
        avg_h = self.app.stats.average_uptime_hours()
        row(tr(lang, "streak_record"), format_duration(longest_h * 3600, lang))
        row(tr(lang, "avg_uptime"), format_duration(avg_h * 3600, lang))

        # Active schedule indicator
        sched = self.app.scheduler.active
        sched_text = tr(lang, "sched_active", desc=sched.description) if sched else tr(lang, "sched_none")
        tk.Label(
            card,
            text=sched_text,
            bg=BG_DARK,
            fg=ACCENT_ORANGE if sched else FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 10))

        # Action buttons grid
        btn_row1 = tk.Frame(card, bg=BG_DARK)
        btn_row1.pack(fill="x", pady=(0, 6))
        _make_btn(
            btn_row1,
            tr(lang, "btn_smart_reboot"),
            lambda: (win.destroy(), self.show_reboot_dialog()),
            bg=ACCENT_GREEN,
            fg="#FFFFFF",
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        _make_btn(
            btn_row1,
            tr(lang, "btn_schedule"),
            lambda: (win.destroy(), self.show_schedule_dialog()),
            bg=BTN_GRAY,
        ).pack(side="right", fill="x", expand=True, padx=(4, 0))

        btn_row2 = tk.Frame(card, bg=BG_DARK)
        btn_row2.pack(fill="x")
        _make_btn(
            btn_row2,
            tr(lang, "btn_snooze"),
            lambda: (self.app.snooze_one_hour(), win.destroy()),
            bg=BTN_GRAY,
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        _make_btn(
            btn_row2,
            tr(lang, "btn_settings"),
            lambda: (win.destroy(), self.show_settings_dialog()),
            bg=BTN_GRAY,
        ).pack(side="right", fill="x", expand=True, padx=(4, 0))

        # Dynamic DPI-safe placement inside primary monitor work area
        win.update_idletasks()
        w = max(370, win.winfo_reqwidth())
        h = max(360, win.winfo_reqheight() + 4)
        _, _, work_r, work_b = _get_work_area(self.root)
        x = max(12, work_r - w - 12)
        y = max(12, work_b - h - 12)
        win.geometry(f"{w}x{h}+{x}+{y}")

        win.bind("<Escape>", lambda e: win.destroy())
        win.bind("<FocusOut>", lambda e: win.after(120, lambda: win.destroy() if win.winfo_exists() and win.focus_get() is None else None))
        win.focus_force()

    # ------------------------------------------------------------------
    # 2. Smart Reboot Dialog
    # ------------------------------------------------------------------
    def show_reboot_dialog(self) -> None:
        if self._reboot_win and self._reboot_win.winfo_exists():
            self._reboot_win.lift()
            self._reboot_win.focus_force()
            return

        lang = self.app.lang()
        snap = self.app.latest_snapshot
        items = collect_active_session_items()

        win = tk.Toplevel(self.root)
        self._reboot_win = win
        win.title(tr(lang, "reboot_dialog_title"))
        win.configure(bg=BG_DARK)
        win.minsize(600, 480)
        win.resizable(True, True)
        win.attributes("-topmost", True)
        _apply_dark_titlebar(win)

        pad = tk.Frame(win, bg=BG_DARK, padx=18, pady=14)
        pad.pack(fill="both", expand=True)

        tk.Label(
            pad,
            text=f"{tr(lang, 'uptime')}: {snap.uptime_str}  |  {tr(lang, 'sleeps')}: {snap.sleep_count}, {tr(lang, 'hibernates')}: {snap.hibernate_count}",
            bg=BG_DARK,
            fg=FG_MAIN,
            font=("Segoe UI Semibold", 11),
        ).pack(anchor="w")
        tk.Label(pad, text=tr(lang, "reboot_dialog_sub"), bg=BG_DARK, fg=FG_MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 8))

        # Select All / None
        top_btns = tk.Frame(pad, bg=BG_DARK)
        top_btns.pack(fill="x", pady=(0, 8))

        vars_list: list[tk.BooleanVar] = []

        def set_all(val: bool):
            for v in vars_list:
                v.set(val)

        _make_btn(top_btns, tr(lang, "btn_select_all"), lambda: set_all(True)).pack(side="left", padx=(0, 6))
        _make_btn(top_btns, tr(lang, "btn_select_none"), lambda: set_all(False)).pack(side="left")

        # Scrollable checklist
        list_frame = tk.Frame(pad, bg=BG_CARD, highlightbackground=BORDER, highlightthickness=1)
        list_frame.pack(fill="both", expand=True, pady=(0, 10))

        canvas = tk.Canvas(list_frame, bg=BG_CARD, highlightthickness=0, height=230)
        sb = ttk.Scrollbar(list_frame, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG_CARD)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        sb.pack(side="right", fill="y")

        def _on_wheel(event):
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind("<MouseWheel>", _on_wheel)
        inner.bind("<MouseWheel>", _on_wheel)

        if not items:
            tk.Label(inner, text=tr(lang, "reboot_no_items"), bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=8, padx=6)
        else:
            for it in items:
                v = tk.BooleanVar(value=bool(it.get("checked", True)))
                vars_list.append(v)
                cb = tk.Checkbutton(
                    inner,
                    text=it["display"],
                    variable=v,
                    bg=BG_CARD,
                    fg=FG_MAIN,
                    selectcolor=BG_INPUT,
                    activebackground=BG_CARD,
                    activeforeground=FG_MAIN,
                    anchor="w",
                    font=("Consolas", 9),
                )
                cb.pack(fill="x", anchor="w", pady=1)
                cb.bind("<MouseWheel>", _on_wheel)

        var_graceful = tk.BooleanVar(value=True)
        var_clip = tk.BooleanVar(value=True)
        for text, var in (
            (tr(lang, "reboot_opt_graceful"), var_graceful),
            (tr(lang, "reboot_opt_clip"), var_clip),
        ):
            tk.Checkbutton(
                pad,
                text=text,
                variable=var,
                bg=BG_DARK,
                fg=FG_MAIN,
                selectcolor=BG_INPUT,
                activebackground=BG_DARK,
                activeforeground=FG_MAIN,
                font=("Segoe UI", 9),
            ).pack(anchor="w")

        actions = tk.Frame(pad, bg=BG_DARK)
        actions.pack(fill="x", pady=(12, 0))

        def do_smart():
            selected = [items[i] for i, v in enumerate(vars_list) if v.get()]
            win.destroy()
            self.app.perform_smart_reboot(selected, copy_last_cmd=var_clip.get(), graceful=var_graceful.get())

        def do_clean():
            win.destroy()
            self.app.perform_clean_reboot()

        _make_btn(actions, tr(lang, "reboot_btn_smart"), do_smart, bg=ACCENT_GREEN, fg="#FFFFFF").pack(side="left", padx=(0, 8))
        _make_btn(actions, tr(lang, "reboot_btn_clean"), do_clean, bg=ACCENT_ORANGE, fg="#FFFFFF").pack(side="left", padx=(0, 8))
        _make_btn(actions, tr(lang, "btn_cancel"), win.destroy, bg=BTN_GRAY).pack(side="right")

    # ------------------------------------------------------------------
    # 3. Settings Window
    # ------------------------------------------------------------------
    def show_settings_dialog(self) -> None:
        if self._settings_win and self._settings_win.winfo_exists():
            self._settings_win.lift()
            self._settings_win.focus_force()
            return

        lang = self.app.lang()
        cfg = self.app.cfg.data
        fcfg = cfg.get("fatigue", {})

        win = tk.Toplevel(self.root)
        self._settings_win = win
        win.title(tr(lang, "settings_title"))
        win.configure(bg=BG_DARK)
        win.minsize(490, 0)
        win.resizable(False, False)
        _apply_dark_titlebar(win)

        pad = tk.Frame(win, bg=BG_DARK, padx=18, pady=14)
        pad.pack(fill="both", expand=True)

        def section(title: str):
            tk.Label(pad, text=title, bg=BG_DARK, fg=ACCENT_BLUE, font=("Segoe UI Semibold", 10)).pack(anchor="w", pady=(8, 4))

        def num_row(label: str, init_val: Any) -> tk.StringVar:
            r = tk.Frame(pad, bg=BG_DARK)
            r.pack(fill="x", pady=2)
            tk.Label(r, text=label, bg=BG_DARK, fg=FG_MAIN, font=("Segoe UI", 9)).pack(side="left")
            var = tk.StringVar(value=str(init_val))
            tk.Entry(r, textvariable=var, width=10, bg=BG_INPUT, fg=FG_MAIN, insertbackground=FG_MAIN, relief="flat").pack(side="right")
            return var

        section(tr(lang, "sec_thresholds"))
        v_warn_h = num_row(tr(lang, "lbl_warn_h"), cfg.get("warnHours", 48))
        v_alert_h = num_row(tr(lang, "lbl_alert_h"), cfg.get("alertHours", 72))
        v_crit_h = num_row(tr(lang, "lbl_crit_h"), cfg.get("criticalHours", 120))
        v_sleep = num_row(tr(lang, "lbl_warn_sleep"), fcfg.get("warnSleepCount", 12))
        v_hib = num_row(tr(lang, "lbl_warn_hib"), fcfg.get("warnHibernateCount", 3))
        v_np = num_row(tr(lang, "lbl_np_pool"), fcfg.get("warnNonPagedPoolMB", 1800))
        v_dwm = num_row(tr(lang, "lbl_dwm_ram"), fcfg.get("warnDwmRamMB", 1200))

        section(tr(lang, "sec_quiet"))
        v_quiet_en = tk.BooleanVar(value=bool(cfg.get("quietHoursEnabled", False)))
        tk.Checkbutton(pad, text=tr(lang, "lbl_quiet_en"), variable=v_quiet_en, bg=BG_DARK, fg=FG_MAIN, selectcolor=BG_INPUT, activebackground=BG_DARK, activeforeground=FG_MAIN).pack(anchor="w")
        qr = tk.Frame(pad, bg=BG_DARK)
        qr.pack(fill="x", pady=2)
        tk.Label(qr, text=tr(lang, "lbl_quiet_from"), bg=BG_DARK, fg=FG_MUTED).pack(side="left")
        v_qstart = tk.StringVar(value=str(cfg.get("quietHoursStart", "23:00")))
        tk.Entry(qr, textvariable=v_qstart, width=7, bg=BG_INPUT, fg=FG_MAIN, insertbackground=FG_MAIN, relief="flat").pack(side="left", padx=(6, 16))
        tk.Label(qr, text=tr(lang, "lbl_quiet_to"), bg=BG_DARK, fg=FG_MUTED).pack(side="left")
        v_qend = tk.StringVar(value=str(cfg.get("quietHoursEnd", "08:00")))
        tk.Entry(qr, textvariable=v_qend, width=7, bg=BG_INPUT, fg=FG_MAIN, insertbackground=FG_MAIN, relief="flat").pack(side="left", padx=6)

        v_fs = tk.BooleanVar(value=bool(cfg.get("suppressInFullscreen", True)))
        tk.Checkbutton(pad, text=tr(lang, "lbl_fullscreen"), variable=v_fs, bg=BG_DARK, fg=FG_MAIN, selectcolor=BG_INPUT, activebackground=BG_DARK, activeforeground=FG_MAIN).pack(anchor="w", pady=(2, 0))

        section(tr(lang, "sec_icon"))
        r_lang = tk.Frame(pad, bg=BG_DARK)
        r_lang.pack(fill="x", pady=2)
        tk.Label(r_lang, text=tr(lang, "lbl_lang"), bg=BG_DARK, fg=FG_MAIN).pack(side="left")
        v_lang = tk.StringVar(value=str(cfg.get("language", "auto")))
        ttk.Combobox(r_lang, textvariable=v_lang, values=["auto", "en", "uk"], state="readonly", width=10).pack(side="right")

        r_style = tk.Frame(pad, bg=BG_DARK)
        r_style.pack(fill="x", pady=2)
        tk.Label(r_style, text=tr(lang, "lbl_icon_style"), bg=BG_DARK, fg=FG_MAIN).pack(side="left")
        v_style = tk.StringVar(value=str(cfg.get("iconStyle", "halo")))
        ttk.Combobox(r_style, textvariable=v_style, values=["halo", "ring", "days"], state="readonly", width=10).pack(side="right")

        r_off = tk.Frame(pad, bg=BG_DARK)
        r_off.pack(fill="x", pady=2)
        tk.Label(r_off, text=tr(lang, "lbl_icon_offset"), bg=BG_DARK, fg=FG_MAIN).pack(side="left")
        v_off = tk.IntVar(value=int(cfg.get("iconOffsetY", -2)))
        tk.Scale(r_off, from_=-6, to=6, orient="horizontal", variable=v_off, bg=BG_DARK, fg=FG_MAIN, troughcolor=BG_INPUT, highlightthickness=0, length=140).pack(side="right")

        section(tr(lang, "sec_system"))
        wd_lbl = tk.Label(pad, text="", bg=BG_DARK, fg=FG_MUTED, font=("Segoe UI", 9))
        wd_lbl.pack(anchor="w")

        def refresh_wd_status():
            inst = is_watchdog_installed()
            wd_lbl.configure(
                text=tr(lang, "wd_status_on" if inst else "wd_status_off"),
                fg=LEVEL_HEX["OK"] if inst else FG_MUTED,
            )

        refresh_wd_status()
        wd_btns = tk.Frame(pad, bg=BG_DARK)
        wd_btns.pack(fill="x", pady=(4, 8))
        _make_btn(wd_btns, tr(lang, "btn_install_wd"), lambda: (install_watchdog_tasks(), refresh_wd_status()), bg=BTN_GRAY).pack(side="left", padx=(0, 6))
        _make_btn(wd_btns, tr(lang, "btn_uninstall_wd"), lambda: (uninstall_watchdog_tasks(), refresh_wd_status()), bg=BTN_GRAY).pack(side="left")

        def save_all():
            try:
                warn_h = int(v_warn_h.get())
                alert_h = int(v_alert_h.get())
                crit_h = int(v_crit_h.get())
                s_cnt = int(v_sleep.get())
                h_cnt = int(v_hib.get())
                np_mb = int(v_np.get())
                dwm_mb = int(v_dwm.get())
            except ValueError:
                messagebox.showerror(tr(lang, "err_title"), tr(lang, "err_thresholds"), parent=win)
                return

            if min(warn_h, alert_h, crit_h, s_cnt, h_cnt, np_mb, dwm_mb) <= 0 or not (warn_h < alert_h < crit_h):
                messagebox.showerror(tr(lang, "err_title"), tr(lang, "err_thresholds"), parent=win)
                return

            qs = v_qstart.get().strip()
            qe = v_qend.get().strip()
            if v_quiet_en.get() and (not _valid_hhmm(qs) or not _valid_hhmm(qe)):
                messagebox.showerror(tr(lang, "err_title"), tr(lang, "err_time_format"), parent=win)
                return

            cfg["warnHours"] = warn_h
            cfg["alertHours"] = alert_h
            cfg["criticalHours"] = crit_h
            fcfg["warnSleepCount"] = s_cnt
            fcfg["warnHibernateCount"] = h_cnt
            fcfg["warnNonPagedPoolMB"] = np_mb
            fcfg["warnDwmRamMB"] = dwm_mb
            cfg["fatigue"] = fcfg
            cfg["quietHoursEnabled"] = v_quiet_en.get()
            cfg["quietHoursStart"] = qs
            cfg["quietHoursEnd"] = qe
            cfg["suppressInFullscreen"] = v_fs.get()
            cfg["language"] = v_lang.get()
            cfg["iconStyle"] = v_style.get()
            cfg["iconOffsetY"] = int(v_off.get())
            self.app.cfg.save(cfg)
            self.app.refresh_now(force_health=True)
            win.destroy()

        footer = tk.Frame(pad, bg=BG_DARK)
        footer.pack(fill="x", pady=(8, 0))
        _make_btn(footer, tr(lang, "btn_save"), save_all, bg=ACCENT_GREEN, fg="#FFFFFF").pack(side="right")
        _make_btn(footer, tr(lang, "btn_cancel"), win.destroy, bg=BTN_GRAY).pack(side="right", padx=(0, 8))

    # ------------------------------------------------------------------
    # 4. Schedule Reboot Dialog
    # ------------------------------------------------------------------
    def show_schedule_dialog(self) -> None:
        if self._sched_win and self._sched_win.winfo_exists():
            self._sched_win.lift()
            self._sched_win.focus_force()
            return

        lang = self.app.lang()
        win = tk.Toplevel(self.root)
        self._sched_win = win
        win.title(tr(lang, "sched_title"))
        win.configure(bg=BG_DARK)
        win.minsize(440, 0)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        _apply_dark_titlebar(win)

        pad = tk.Frame(win, bg=BG_DARK, padx=18, pady=14)
        pad.pack(fill="both", expand=True)

        v_mode = tk.StringVar(value="delay")
        v_mins = tk.StringVar(value="30")
        v_time = tk.StringVar(value="03:00")

        running_procs = sorted({
            (p.info.get("name") or "")
            for p in psutil.process_iter(["name"])
            if p.info.get("name")
        }, key=str.lower)
        v_proc = tk.StringVar(value=running_procs[0] if running_procs else "ffmpeg.exe")

        r1 = tk.Frame(pad, bg=BG_DARK)
        r1.pack(fill="x", pady=4)
        tk.Radiobutton(r1, text=tr(lang, "sched_mode_delay"), variable=v_mode, value="delay", bg=BG_DARK, fg=FG_MAIN, selectcolor=BG_INPUT, activebackground=BG_DARK, activeforeground=FG_MAIN).pack(side="left")
        tk.Entry(r1, textvariable=v_mins, width=10, bg=BG_INPUT, fg=FG_MAIN, insertbackground=FG_MAIN, relief="flat").pack(side="right")

        r2 = tk.Frame(pad, bg=BG_DARK)
        r2.pack(fill="x", pady=4)
        tk.Radiobutton(r2, text=tr(lang, "sched_mode_time"), variable=v_mode, value="time", bg=BG_DARK, fg=FG_MAIN, selectcolor=BG_INPUT, activebackground=BG_DARK, activeforeground=FG_MAIN).pack(side="left")
        tk.Entry(r2, textvariable=v_time, width=10, bg=BG_INPUT, fg=FG_MAIN, insertbackground=FG_MAIN, relief="flat").pack(side="right")

        r3 = tk.Frame(pad, bg=BG_DARK)
        r3.pack(fill="x", pady=4)
        tk.Radiobutton(r3, text=tr(lang, "sched_mode_proc"), variable=v_mode, value="process", bg=BG_DARK, fg=FG_MAIN, selectcolor=BG_INPUT, activebackground=BG_DARK, activeforeground=FG_MAIN).pack(side="left")
        ttk.Combobox(r3, textvariable=v_proc, values=running_procs, width=18).pack(side="right")

        v_smart = tk.BooleanVar(value=True)
        tk.Checkbutton(pad, text=tr(lang, "sched_smart_chk"), variable=v_smart, bg=BG_DARK, fg=FG_MAIN, selectcolor=BG_INPUT, activebackground=BG_DARK, activeforeground=FG_MAIN).pack(anchor="w", pady=(10, 8))

        active = self.app.scheduler.active
        tk.Label(
            pad,
            text=tr(lang, "sched_active", desc=active.description) if active else tr(lang, "sched_none"),
            bg=BG_DARK,
            fg=ACCENT_ORANGE if active else FG_MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(0, 12))

        def start_sched():
            m = v_mode.get()
            if m == "delay":
                try:
                    mins = int(v_mins.get())
                except ValueError:
                    messagebox.showerror(tr(lang, "err_title"), tr(lang, "err_delay"), parent=win)
                    return
                if mins < 1:
                    messagebox.showerror(tr(lang, "err_title"), tr(lang, "err_delay"), parent=win)
                    return
                self.app.scheduler.schedule_delay(mins, smart=v_smart.get())
            elif m == "time":
                tval = v_time.get().strip()
                if not _valid_hhmm(tval):
                    messagebox.showerror(tr(lang, "err_title"), tr(lang, "err_time_format"), parent=win)
                    return
                self.app.scheduler.schedule_at_time(tval, smart=v_smart.get())
            else:
                pname = v_proc.get().strip()
                if not pname:
                    messagebox.showerror(tr(lang, "err_title"), tr(lang, "err_proc_empty"), parent=win)
                    return
                check_name = pname if pname.lower().endswith(".exe") else f"{pname}.exe"
                is_alive = any((p.info.get("name") or "").lower() == check_name.lower() for p in psutil.process_iter(["name"]))
                if not is_alive:
                    messagebox.showerror(tr(lang, "err_title"), tr(lang, "err_proc_not_running", proc=check_name), parent=win)
                    return
                self.app.scheduler.schedule_on_process_exit(pname, smart=v_smart.get())
            win.destroy()

        btns = tk.Frame(pad, bg=BG_DARK)
        btns.pack(fill="x", pady=(6, 0))
        _make_btn(btns, tr(lang, "sched_btn_start"), start_sched, bg=ACCENT_GREEN, fg="#FFFFFF").pack(side="left", padx=(0, 6))
        if active:
            _make_btn(btns, tr(lang, "sched_btn_stop"), lambda: (self.app.scheduler.cancel(), win.destroy()), bg=ACCENT_RED, fg="#FFFFFF").pack(side="left")
        _make_btn(btns, tr(lang, "btn_cancel"), win.destroy, bg=BTN_GRAY).pack(side="right")

    # ------------------------------------------------------------------
    # 5. Scheduled Reboot 60s Countdown Warning (with prominent CANCEL)
    # ------------------------------------------------------------------
    def show_countdown_warning(self, sched: RebootSchedule, seconds: int = 60) -> None:
        if self._countdown_win and self._countdown_win.winfo_exists():
            self._countdown_win.lift()
            return

        lang = self.app.lang()
        win = tk.Toplevel(self.root)
        self._countdown_win = win
        win.title(tr(lang, "countdown_title"))
        win.configure(bg=BG_DARK)
        win.minsize(450, 0)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        _apply_dark_titlebar(win)

        pad = tk.Frame(win, bg=BG_DARK, padx=20, pady=18)
        pad.pack(fill="both", expand=True)

        mode_str = tr(lang, "reboot_btn_smart") if sched.smart_reboot else tr(lang, "reboot_btn_clean")
        state = {"sec": seconds, "cancelled": False}

        tk.Label(pad, text=tr(lang, "countdown_title"), bg=BG_DARK, fg=ACCENT_ORANGE, font=("Segoe UI Bold", 13)).pack(anchor="w")
        msg_lbl = tk.Label(
            pad,
            text=tr(lang, "countdown_msg", sec=seconds, mode=mode_str),
            bg=BG_DARK,
            fg=FG_MAIN,
            font=("Segoe UI", 10),
            justify="left",
        )
        msg_lbl.pack(anchor="w", pady=(10, 18))

        def do_cancel():
            state["cancelled"] = True
            win.destroy()

        def do_delay():
            state["cancelled"] = True
            win.destroy()
            self.app.scheduler.schedule_delay(15, smart=sched.smart_reboot)

        def do_now():
            state["cancelled"] = True
            win.destroy()
            if sched.smart_reboot:
                items = collect_active_session_items()
                self.app.perform_smart_reboot(items, copy_last_cmd=True, graceful=True)
            else:
                self.app.perform_clean_reboot()

        btns = tk.Frame(pad, bg=BG_DARK)
        btns.pack(fill="x")
        _make_btn(btns, tr(lang, "countdown_cancel"), do_cancel, bg=ACCENT_RED, fg="#FFFFFF", font=("Segoe UI Bold", 10)).pack(side="left", padx=(0, 8))
        _make_btn(btns, tr(lang, "countdown_delay"), do_delay, bg=BTN_GRAY).pack(side="left", padx=(0, 8))
        _make_btn(btns, tr(lang, "countdown_now"), do_now, bg=ACCENT_ORANGE, fg="#FFFFFF").pack(side="right")

        win.protocol("WM_DELETE_WINDOW", do_cancel)

        def tick():
            if state["cancelled"] or not win.winfo_exists():
                return
            state["sec"] -= 1
            if state["sec"] <= 0:
                do_now()
                return
            msg_lbl.configure(text=tr(lang, "countdown_msg", sec=state["sec"], mode=mode_str))
            win.after(1000, tick)

        win.after(1000, tick)
        win.focus_force()
