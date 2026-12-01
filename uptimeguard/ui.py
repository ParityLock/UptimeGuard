"""Multi-theme Windows 10/11 Tkinter UI: Tray Flyout, Smart Reboot, Settings, Scheduler, and Countdown."""

from __future__ import annotations

import math
import queue
import re
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk
from typing import Any, Callable

import psutil
import win32api

from . import APP_NAME, APP_VERSION
from .i18n import format_duration, tr
from .notifications import send_toast
from .scheduler import RebootSchedule
from .session import collect_active_session_items
from .telemetry import SystemSnapshot
from .themes import ThemePalette, apply_aero_glass_frame_chrome, apply_window_chrome, metric_gradient_color, resolve_theme
from .watchdog import install_watchdog_tasks, is_watchdog_installed, uninstall_watchdog_tasks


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


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    s = color.strip().lstrip("#")
    if len(s) != 6:
        return (128, 128, 128)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, r)):02X}{max(0, min(255, g)):02X}{max(0, min(255, b)):02X}"


def _blend(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return _rgb_to_hex(
        int(round(r1 + (r2 - r1) * t)),
        int(round(g1 + (g2 - g1) * t)),
        int(round(b1 + (b2 - b1) * t)),
    )


def _rounded_rect_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    r = max(0.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    return [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]


def _configure_ttk_style(root: tk.Tk, p: ThemePalette) -> None:
    try:
        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure(
            "UG.TCombobox",
            fieldbackground=p.bg_input,
            background=p.btn_bg,
            foreground=p.fg,
            arrowcolor=p.fg,
            bordercolor=p.border,
            lightcolor=p.border_subtle,
            darkcolor=p.border,
            selectbackground=p.accent_primary,
            selectforeground=p.fg_on_accent,
            padding=4,
        )
        style.map(
            "UG.TCombobox",
            fieldbackground=[("readonly", p.bg_input), ("disabled", p.bg_card)],
            foreground=[("readonly", p.fg), ("disabled", p.fg_disabled)],
            background=[("active", p.btn_hover)],
            bordercolor=[("focus", p.border_focus)],
        )
        style.configure(
            "UG.Vertical.TScrollbar",
            background=p.btn_bg,
            troughcolor=p.bg_card,
            arrowcolor=p.fg_muted,
            bordercolor=p.bg_card,
            lightcolor=p.btn_bg,
            darkcolor=p.btn_bg,
        )
        style.map(
            "UG.Vertical.TScrollbar",
            background=[("active", p.btn_hover)],
        )
        root.option_add("*TCombobox*Listbox.background", p.bg_card)
        root.option_add("*TCombobox*Listbox.foreground", p.fg)
        root.option_add("*TCombobox*Listbox.selectBackground", p.accent_primary)
        root.option_add("*TCombobox*Listbox.selectForeground", p.fg_on_accent)
    except Exception:
        pass


class _AeroGlossButton(tk.Canvas):
    """Canvas-backed Windows 7 / Vista Frutiger Aero glass button (silvery-white secondary & jewel primary)."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None],
        base_color: str,
        hover_color: str,
        active_color: str,
        fg: str,
        border_color: str,
        font: tuple[str, int],
        height: int = 32,
        min_width: int = 0,
        is_secondary: bool = False,
    ) -> None:
        parent_bg = str(parent.cget("bg"))
        measured = 96
        try:
            measured = tkfont.Font(font=font).measure(text) + 28
        except Exception:
            measured = max(84, len(text) * 8 + 24)
        init_w = max(min_width, measured)

        super().__init__(
            parent,
            width=init_w,
            height=height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._text = text
        self._command = command
        self._base_color = base_color
        self._hover_color = hover_color
        self._active_color = active_color
        self._fg = fg
        self._border_color = border_color
        self._font = font
        self._is_secondary = is_secondary
        self._state = "normal"  # normal | hover | active

        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._redraw()

    def _on_enter(self, _e: Any) -> None:
        self._state = "hover"
        self._redraw()

    def _on_leave(self, _e: Any) -> None:
        self._state = "normal"
        self._redraw()

    def _on_press(self, _e: Any) -> None:
        self._state = "active"
        self._redraw()

    def _on_release(self, e: Any) -> None:
        w = max(1, self.winfo_width())
        h = max(1, self.winfo_height())
        inside = 0 <= e.x <= w and 0 <= e.y <= h
        self._state = "hover" if inside else "normal"
        self._redraw()
        if inside and self._command:
            self._command()

    def _redraw(self) -> None:
        self.delete("all")
        w = max(self.winfo_width(), int(self["width"]))
        h = max(self.winfo_height(), int(self["height"]))
        if w < 6 or h < 6:
            return

        mid_y = max(3, int(h * 0.48))
        dy = 1 if self._state == "active" else 0

        if self._is_secondary:
            # Authentic Windows 7 silvery-white Aero button with sky-blue hover glow
            if self._state == "active":
                top_start, top_end = "#D8EEFC", "#B9DFF8"
                bot_start, bot_end = "#9ACFF3", "#BCE2FA"
                outer_border = "#2C628B"
                inner_outline = "#D2ECFC"
                top_shine = "#E6F5FF"
                body_fill = "#B8DEF7"
            elif self._state == "hover":
                top_start, top_end = "#F0FAFF", "#D2EEFD"
                bot_start, bot_end = "#B3E0FA", "#D5F1FF"
                outer_border = "#3C7FB1"
                inner_outline = "#E8F8FF"
                top_shine = "#FFFFFF"
                body_fill = "#CBEAFD"
            else:
                top_start, top_end = "#FFFFFF", "#F2F6FA"
                bot_start, bot_end = "#DCE6F0", "#E8F1FA"
                outer_border = "#8D9FB3"
                inner_outline = "#FFFFFF"
                top_shine = "#FFFFFF"
                body_fill = "#E5EEF6"

            pts_outer = _rounded_rect_points(1, 1, w - 2, h - 2, 6)
            self.create_polygon(pts_outer, smooth=True, fill=body_fill, outline=outer_border, width=1)

            for y in range(2, h - 2):
                inset = 4 if (y <= 3 or y >= h - 4) else (3 if (y == 4 or y == h - 5) else 2)
                if y < mid_y:
                    t = (y - 2) / max(1, mid_y - 2)
                    col = _blend(top_start, top_end, t)
                else:
                    t = (y - mid_y) / max(1, (h - 3) - mid_y)
                    col = _blend(bot_start, bot_end, t)
                self.create_line(inset, y, w - inset, y, fill=col)

            # 1px inner light highlight frame + crisp outer border
            pts_inner = _rounded_rect_points(2, 2, w - 3, h - 3, 5)
            self.create_polygon(pts_inner, smooth=True, fill="", outline=inner_outline, width=1)
            self.create_line(5, 2, w - 5, 2, fill=top_shine)
            self.create_polygon(pts_outer, smooth=True, fill="", outline=outer_border, width=1)

            # Crisp dark slate text (subtle white bottom emboss for Win7 polish)
            if self._state != "active":
                self.create_text(w // 2, h // 2 + 1, text=self._text, fill="#FFFFFF", font=self._font)
            self.create_text(w // 2, h // 2 + dy, text=self._text, fill=self._fg, font=self._font)
            return

        # Primary jewel-toned Aero glass button (Vista/Win7 vivid specular top half + luminous inner glow)
        if self._state == "active":
            base = self._active_color
            top_white = 0.50
            mid_white = 0.20
            glow_mix = 0.22
            inner_glow_mix = 0.52
        elif self._state == "hover":
            base = self._hover_color
            top_white = 0.85
            mid_white = 0.44
            glow_mix = 0.48
            inner_glow_mix = 0.82
        else:
            base = self._base_color
            top_white = 0.78
            mid_white = 0.36
            glow_mix = 0.36
            inner_glow_mix = 0.72

        outer_border = _blend(base, "#081C2A", 0.42)
        inner_outline = _blend(base, "#FFFFFF", inner_glow_mix)
        glow_target = _blend(base, "#FFFFFF", 0.68)

        pts_outer = _rounded_rect_points(1, 1, w - 2, h - 2, 6)
        self.create_polygon(pts_outer, smooth=True, fill=base, outline=outer_border, width=1)

        # Horizontal glossy gradient strips: strong specular white top 48% + rich jewel lower 52% with bottom glow
        for y in range(2, h - 2):
            inset = 4 if (y <= 3 or y >= h - 4) else (3 if (y == 4 or y == h - 5) else 2)
            if y < mid_y:
                t = (y - 2) / max(1, mid_y - 2)
                mix = top_white + (mid_white - top_white) * t
                col = _blend(base, "#FFFFFF", mix)
            else:
                t = (y - mid_y) / max(1, (h - 3) - mid_y)
                if t < 0.35:
                    col = _blend(base, "#041826", 0.12 * (1.0 - t / 0.35))
                else:
                    glow_t = (t - 0.35) / 0.65
                    col = _blend(base, glow_target, glow_mix * glow_t)
            self.create_line(inset, y, w - inset, y, fill=col)

        # Soft bright 1px inner-glow border + pure white top specular edge + crisp outer rim
        pts_inner = _rounded_rect_points(2, 2, w - 3, h - 3, 5)
        self.create_polygon(pts_inner, smooth=True, fill="", outline=inner_outline, width=1)
        self.create_line(5, 2, w - 5, 2, fill="#FFFFFF")
        self.create_polygon(pts_outer, smooth=True, fill="", outline=outer_border, width=1)

        # Subtle dark jewel text shadow + crisp white foreground label
        shadow_col = _blend(base, "#041420", 0.62)
        self.create_text(w // 2, h // 2 + 1 + dy, text=self._text, fill=shadow_col, font=self._font)
        self.create_text(w // 2, h // 2 + dy, text=self._text, fill=self._fg, font=self._font)


class _AeroBubbleWidget(tk.Canvas):
    """Interactive glossy sky-blue bubble Easter Egg (5 rapid clicks <= 1.2s apart unlocks Frutiger Aero)."""

    REQUIRED_CLICKS = 5
    MAX_INTERVAL_SEC = 1.2

    def __init__(self, parent: tk.Misc, bg: str, on_unlock: Callable[[], None]) -> None:
        super().__init__(
            parent,
            width=22,
            height=22,
            bg=bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._on_unlock = on_unlock
        self._clicks = 0
        self._last_click_ts = 0.0
        self._popped = False
        self._hovered = False
        self._anim_after: str | None = None

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self._draw_bubble(1.0, 1.0)

    def _cancel_anim(self) -> None:
        if self._anim_after is not None:
            try:
                self.after_cancel(self._anim_after)
            except Exception:
                pass
            self._anim_after = None

    def _on_enter(self, _e: Any) -> None:
        if not self._popped:
            self._hovered = True
            self._draw_bubble(1.06, 1.06)

    def _on_leave(self, _e: Any) -> None:
        if not self._popped:
            self._hovered = False
            self._draw_bubble(1.0, 1.0)

    def _draw_bubble(self, sx: float, sy: float) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        cx, cy = 11.0, 11.0
        rx = 8.2 * sx
        ry = 8.2 * sy

        # Outer translucent sky-blue bubble sphere
        self.create_oval(
            cx - rx, cy - ry, cx + rx, cy + ry,
            fill="#56C8FA",
            outline="#1589C9",
            width=1,
        )
        # Inner aqua glow
        self.create_oval(
            cx - rx * 0.78, cy - ry * 0.75, cx + rx * 0.80, cy + ry * 0.82,
            fill="#8DE3FF",
            outline="",
        )
        # Lower luminous cyan reflection
        self.create_oval(
            cx - rx * 0.56, cy + ry * 0.05, cx + rx * 0.58, cy + ry * 0.76,
            fill="#C7F5FF",
            outline="",
        )
        # Top-left glossy white specular shine
        self.create_oval(
            cx - rx * 0.62, cy - ry * 0.66, cx - rx * 0.02, cy - ry * 0.14,
            fill="#FFFFFF",
            outline="",
        )
        # Tiny bottom-right sparkle dot
        self.create_oval(
            cx + rx * 0.26, cy + ry * 0.24, cx + rx * 0.50, cy + ry * 0.48,
            fill="#F0FDFF",
            outline="",
        )

    def _play_squish(self, idx: int = 0) -> None:
        frames = [
            (1.24, 0.76),
            (0.84, 1.18),
            (1.10, 0.92),
            (1.06 if self._hovered else 1.0, 1.06 if self._hovered else 1.0),
        ]
        if self._popped or not self.winfo_exists() or idx >= len(frames):
            self._anim_after = None
            return
        sx, sy = frames[idx]
        self._draw_bubble(sx, sy)
        self._anim_after = self.after(42, lambda: self._play_squish(idx + 1))

    def _play_pop(self, step: int = 0) -> None:
        if not self.winfo_exists():
            return
        self.delete("all")
        total_steps = 5
        if step >= total_steps:
            self._anim_after = None
            callback = self._on_unlock
            try:
                self.destroy()
            except Exception:
                pass
            callback()
            return

        cx, cy = 11.0, 11.0
        ring_r = 5.5 + step * 1.4
        ring_col = _blend("#29B6F6", "#E0F7FF", step / total_steps)
        self.create_oval(
            cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r,
            outline=ring_col,
            width=max(1, 2 - (step // 2)),
        )
        drop_r = max(1.0, 2.2 - step * 0.35)
        dist = 4.5 + step * 1.6
        for i in range(6):
            ang = math.radians(i * 60 + 18)
            dx = cx + math.cos(ang) * dist
            dy = cy + math.sin(ang) * dist
            col = "#FFFFFF" if i % 2 == 0 else "#7CE0FF"
            self.create_oval(dx - drop_r, dy - drop_r, dx + drop_r, dy + drop_r, fill=col, outline="")

        self._anim_after = self.after(45, lambda: self._play_pop(step + 1))

    def _on_click(self, _e: Any = None) -> None:
        if self._popped:
            return
        now = time.monotonic()
        if self._clicks > 0 and (now - self._last_click_ts) <= self.MAX_INTERVAL_SEC:
            self._clicks += 1
        else:
            self._clicks = 1
        self._last_click_ts = now

        self._cancel_anim()
        if self._clicks >= self.REQUIRED_CLICKS:
            self._popped = True
            self._play_pop(0)
        else:
            self._play_squish(0)


def _variant_colors(p: ThemePalette, variant: str) -> tuple[str, str, str, str]:
    if variant == "green":
        return (p.accent_green, p.accent_green_hover, _blend(p.accent_green, "#000000", 0.14), p.fg_on_accent)
    if variant == "orange":
        return (p.accent_orange, p.accent_orange_hover, _blend(p.accent_orange, "#000000", 0.14), p.fg_on_accent)
    if variant == "red":
        return (p.accent_red, p.accent_red_hover, _blend(p.accent_red, "#000000", 0.14), p.fg_on_accent)
    if variant in ("blue", "primary"):
        return (p.accent_primary, p.accent_primary_hover, _blend(p.accent_primary, "#000000", 0.14), p.fg_on_accent)
    return (p.btn_bg, p.btn_hover, p.btn_active, p.btn_fg)


def _make_btn(
    parent: tk.Misc,
    text: str,
    cmd: Callable[[], None],
    palette: ThemePalette,
    variant: str = "default",
    width: int | None = None,
    font: tuple[str, int] | None = None,
    padx: int = 12,
    pady: int = 6,
) -> tk.Widget:
    bg, hover_bg, active_bg, fg = _variant_colors(palette, variant)
    use_font = font or palette.font_btn

    if palette.is_aero:
        min_w = (width * 8 + 16) if width else 0
        return _AeroGlossButton(
            parent,
            text=text,
            command=cmd,
            base_color=bg,
            hover_color=hover_bg,
            active_color=active_bg,
            fg=fg,
            border_color=palette.gloss_border,
            font=use_font,
            height=30 if pady <= 6 else 34,
            min_width=min_w,
            is_secondary=(variant == "default"),
        )

    btn = tk.Button(
        parent,
        text=text,
        command=cmd,
        bg=bg,
        fg=fg,
        activebackground=active_bg,
        activeforeground=fg,
        relief="flat",
        bd=0,
        padx=padx,
        pady=pady,
        cursor="hand2",
        font=use_font,
        highlightthickness=0 if palette.is_legacy else 1,
        highlightbackground=palette.border if variant == "default" else bg,
    )
    if width:
        btn.configure(width=width)

    def _enter(_e: Any) -> None:
        if str(btn.cget("state")) != "disabled":
            btn.configure(bg=hover_bg)

    def _leave(_e: Any) -> None:
        if str(btn.cget("state")) != "disabled":
            btn.configure(bg=bg)

    btn.bind("<Enter>", _enter)
    btn.bind("<Leave>", _leave)
    return btn


def _make_card(
    parent: tk.Misc,
    palette: ThemePalette,
    pad_x: int | None = None,
    pad_y: int | None = None,
) -> tuple[tk.Frame, tk.Frame]:
    px = palette.card_pad_x if pad_x is None else pad_x
    py = palette.card_pad_y if pad_y is None else pad_y

    if palette.is_legacy:
        outer = tk.Frame(parent, bg=palette.bg_card)
        inner = tk.Frame(outer, bg=palette.bg_card, padx=px, pady=py)
        inner.pack(fill="both", expand=True)
        return (outer, inner)

    outer = tk.Frame(
        parent,
        bg=palette.bg_card,
        highlightbackground=palette.gloss_border if palette.is_aero else palette.border,
        highlightthickness=max(1, palette.card_border_width),
    )
    inner = tk.Frame(outer, bg=palette.bg_card, padx=px, pady=py)
    inner.pack(fill="both", expand=True)
    return (outer, inner)


def _make_aero_banner(parent: tk.Misc, palette: ThemePalette) -> None:
    if not palette.is_aero:
        return
    # Delicate 2px icy-white inner top glass highlight
    bar = tk.Canvas(parent, height=2, bg=palette.bg, highlightthickness=0, bd=0)
    bar.pack(fill="x")

    def _draw(_e: Any = None) -> None:
        bar.delete("all")
        w = max(bar.winfo_width(), 320)
        bar.create_rectangle(0, 0, w, 1, fill="#FFFFFF", outline="")
        bar.create_rectangle(0, 1, w, 2, fill="#C5E3F8", outline="")

    bar.bind("<Configure>", _draw)
    _draw()


def _make_aero_dialog_shell(parent: tk.Misc, palette: ThemePalette) -> tk.Misc:
    """Wrap titled dialogs in a crisp sky-blue Aero outer border around an opaque mainframe."""
    if not palette.is_aero:
        return parent
    outer = tk.Frame(
        parent,
        bg="#C5E3F8",
        highlightbackground="#8EC2E8",
        highlightthickness=1,
        padx=4,
        pady=4,
    )
    outer.pack(fill="both", expand=True)
    inner = tk.Frame(
        outer,
        bg=palette.bg,
        highlightbackground="#8EC2E8",
        highlightthickness=1,
    )
    inner.pack(fill="both", expand=True)
    _make_aero_banner(inner, palette)
    return inner


def _make_pill_badge(
    parent: tk.Misc,
    text: str,
    bg_color: str,
    fg_color: str,
    palette: ThemePalette,
    parent_bg: str | None = None,
) -> tk.Widget:
    if palette.is_legacy:
        return tk.Label(
            parent,
            text=text,
            bg=bg_color,
            fg=fg_color,
            font=palette.font_badge,
            padx=8,
            pady=2,
        )

    pbg = parent_bg or str(parent.cget("bg"))
    try:
        tw = tkfont.Font(font=palette.font_badge).measure(text)
    except Exception:
        tw = len(text) * 7
    w = max(44, tw + 18)
    h = 22
    cv = tk.Canvas(parent, width=w, height=h, bg=pbg, highlightthickness=0, bd=0)
    pts = _rounded_rect_points(1, 1, w - 2, h - 2, h / 2.0)
    outline_col = _blend(bg_color, "#0A2030", 0.30) if palette.is_aero else bg_color
    cv.create_polygon(pts, smooth=True, fill=bg_color, outline=outline_col, width=1)
    if palette.is_aero:
        sheen = _blend(bg_color, "#FFFFFF", 0.70)
        cv.create_line(7, 3, w - 7, 3, fill=sheen, width=2)
    cv.create_text(w // 2, h // 2, text=text, fill=fg_color, font=palette.font_badge)
    return cv


def _make_entry(parent: tk.Misc, var: tk.StringVar, palette: ThemePalette, width: int = 10) -> tk.Entry:
    return tk.Entry(
        parent,
        textvariable=var,
        width=width,
        bg=palette.bg_input,
        fg=palette.fg,
        insertbackground=palette.fg,
        relief="flat",
        font=palette.font_body,
        highlightthickness=0 if palette.is_legacy else 1,
        highlightbackground=palette.border,
        highlightcolor=palette.border_focus,
    )


def _make_checkbutton(
    parent: tk.Misc,
    text: str,
    variable: tk.BooleanVar,
    palette: ThemePalette,
    command: Callable[[], None] | None = None,
    bg: str | None = None,
    font: tuple[str, int] | None = None,
) -> tk.Checkbutton:
    use_bg = bg or str(parent.cget("bg"))
    kwargs: dict[str, Any] = {
        "text": text,
        "variable": variable,
        "bg": use_bg,
        "fg": palette.fg,
        "selectcolor": palette.check_select,
        "activebackground": use_bg,
        "activeforeground": palette.fg,
        "disabledforeground": palette.fg_disabled,
        "font": font or palette.font_body,
        "cursor": "hand2",
        "bd": 0,
        "highlightthickness": 0,
    }
    if command is not None:
        kwargs["command"] = command
    return tk.Checkbutton(parent, **kwargs)


class UIManager:
    """Owns the Tkinter event loop on the main thread; all UI calls are marshaled via post()."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.root = tk.Tk()
        self.root.withdraw()
        self._queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._flyout: tk.Toplevel | None = None
        self._flyout_glass: tk.Toplevel | None = None
        self._settings_win: tk.Toplevel | None = None
        self._reboot_win: tk.Toplevel | None = None
        self._sched_win: tk.Toplevel | None = None
        self._countdown_win: tk.Toplevel | None = None
        self._running = True

    def _destroy_flyout_glass(self) -> None:
        g = self._flyout_glass
        self._flyout_glass = None
        if g is not None:
            try:
                if g.winfo_exists():
                    g.destroy()
            except Exception:
                pass

    def _palette(self, cfg_override: dict[str, Any] | None = None) -> ThemePalette:
        data = cfg_override if cfg_override is not None else getattr(self.app.cfg, "data", {})
        return resolve_theme(data)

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
        for w in (
            self._flyout,
            self._flyout_glass,
            self._settings_win,
            self._reboot_win,
            self._sched_win,
            self._countdown_win,
        ):
            try:
                if w and w.winfo_exists():
                    w.destroy()
            except Exception:
                pass
        self._flyout = None
        self._flyout_glass = None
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
            self._destroy_flyout_glass()
            return
        self._destroy_flyout_glass()

        p = self._palette()
        _configure_ttk_style(self.root, p)
        snap: SystemSnapshot = self.app.latest_snapshot
        lang = self.app.lang()
        lvl_color = p.level_color(snap.effective_level)

        glass_win: tk.Toplevel | None = None
        if p.is_aero:
            # Paired translucent outer glass frame (~8px sky-blue rim at 52% alpha)
            glass_win = tk.Toplevel(self.root)
            self._flyout_glass = glass_win
            glass_win.overrideredirect(True)
            glass_win.attributes("-topmost", True)
            glass_win.configure(bg="#7CC0F2")

            glass_cv = tk.Canvas(glass_win, bg="#7CC0F2", highlightthickness=0, bd=0)
            glass_cv.pack(fill="both", expand=True)

            def _draw_glass_frame(_e: Any = None) -> None:
                if not glass_cv.winfo_exists():
                    return
                glass_cv.delete("all")
                gw = max(glass_cv.winfo_width(), 400)
                gh = max(glass_cv.winfo_height(), 384)
                glass_cv.create_rectangle(0, 0, gw, gh, fill="#7CC0F2", outline="")
                glass_cv.create_rectangle(0, 0, gw, max(12, gh // 3), fill="#95CEF7", outline="")
                # Subtle diagonal Aero glass reflection streaks visible along the 8px glass rim
                glass_cv.create_polygon(
                    int(gw * 0.08), gh,
                    int(gw * 0.30), 0,
                    int(gw * 0.44), 0,
                    int(gw * 0.22), gh,
                    fill="#B8E2FC",
                    outline="",
                )
                glass_cv.create_polygon(
                    int(gw * 0.50), gh,
                    int(gw * 0.72), 0,
                    int(gw * 0.79), 0,
                    int(gw * 0.57), gh,
                    fill="#D8F1FF",
                    outline="",
                )
                # 1px white inner sheen + crisp sky-blue outer glass rim
                glass_cv.create_rectangle(1, 1, gw - 2, gh - 2, outline="#FFFFFF", width=1)
                glass_cv.create_rectangle(0, 0, gw - 1, gh - 1, outline="#4E92C6", width=1)

            glass_cv.bind("<Configure>", _draw_glass_frame)

        win = tk.Toplevel(self.root)
        self._flyout = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=p.border)

        shell = tk.Frame(win, bg=p.bg)
        shell.pack(fill="both", expand=True, padx=1, pady=1)

        if p.is_aero:
            # Crisp Win7 sky-blue Aero header band with subtle diagonal glass streaks
            aero_hdr_bg = "#D8ECFA"
            aero_hdr = tk.Canvas(shell, height=40, bg=aero_hdr_bg, highlightthickness=0, bd=0)
            aero_hdr.pack(fill="x")

            def _draw_aero_hdr(_e: Any = None) -> None:
                aero_hdr.delete("all")
                cw = max(aero_hdr.winfo_width(), 380)
                ch = max(aero_hdr.winfo_height(), 40)
                for y in range(1, ch - 1):
                    t = (y - 1) / max(1, ch - 3)
                    col = _blend("#E1F1FC", "#D1E8F8", t)
                    aero_hdr.create_line(0, y, cw, y, fill=col)
                # Subtle diagonal white Aero glass reflection streaks
                aero_hdr.create_polygon(
                    int(cw * 0.16), ch - 1,
                    int(cw * 0.28), 1,
                    int(cw * 0.40), 1,
                    int(cw * 0.28), ch - 1,
                    fill="#F2FAFF",
                    outline="",
                )
                aero_hdr.create_polygon(
                    int(cw * 0.44), ch - 1,
                    int(cw * 0.56), 1,
                    int(cw * 0.61), 1,
                    int(cw * 0.49), ch - 1,
                    fill="#FFFFFF",
                    outline="",
                )
                # 1px white inner top highlight & soft sky-blue bottom hairline
                aero_hdr.create_line(0, 0, cw, 0, fill="#FFFFFF")
                aero_hdr.create_line(0, ch - 1, cw, ch - 1, fill=p.border_subtle)
                aero_hdr.create_text(
                    16,
                    ch // 2,
                    text=f"{APP_NAME} v{APP_VERSION}",
                    anchor="w",
                    fill=p.fg_muted,
                    font=p.font_body,
                )

            aero_hdr.bind("<Configure>", _draw_aero_hdr)
            _draw_aero_hdr()

            hdr_right = tk.Frame(aero_hdr, bg=aero_hdr_bg)
            close_btn = tk.Button(
                hdr_right,
                text="×",
                command=win.destroy,
                bg=aero_hdr_bg,
                fg=p.fg_muted,
                activebackground=p.close_hover_bg,
                activeforeground=p.close_hover_fg,
                relief="flat",
                bd=0,
                cursor="hand2",
                font=(p.font_bold, 11),
                padx=6,
                pady=0,
            )
            close_btn.bind("<Enter>", lambda _e: close_btn.configure(bg=p.close_hover_bg, fg=p.close_hover_fg))
            close_btn.bind("<Leave>", lambda _e: close_btn.configure(bg=aero_hdr_bg, fg=p.fg_muted))
            close_btn.pack(side="right", padx=(6, 0))

            pill = _make_pill_badge(
                hdr_right,
                tr(lang, f"level_{snap.effective_level}"),
                lvl_color,
                p.pill_fg,
                p,
                parent_bg=aero_hdr_bg,
            )
            pill.pack(side="right")
            hdr_right.place(relx=1.0, rely=0.5, x=-12, anchor="e")

            card = tk.Frame(shell, bg=p.bg, padx=16, pady=12)
            card.pack(fill="both", expand=True)
        else:
            card = tk.Frame(shell, bg=p.bg, padx=16, pady=14)
            card.pack(fill="both", expand=True)

            # Header with status pill and hover close button
            hdr = tk.Frame(card, bg=p.bg)
            hdr.pack(fill="x")
            tk.Label(hdr, text=f"{APP_NAME} v{APP_VERSION}", bg=p.bg, fg=p.fg_muted, font=p.font_body).pack(side="left")

            close_btn = tk.Button(
                hdr,
                text="×",
                command=win.destroy,
                bg=p.bg,
                fg=p.fg_muted,
                activebackground=p.close_hover_bg,
                activeforeground=p.close_hover_fg,
                relief="flat",
                bd=0,
                cursor="hand2",
                font=(p.font_bold, 11),
                padx=6,
                pady=0,
            )
            close_btn.bind("<Enter>", lambda _e: close_btn.configure(bg=p.close_hover_bg, fg=p.close_hover_fg))
            close_btn.bind("<Leave>", lambda _e: close_btn.configure(bg=p.bg, fg=p.fg_muted))
            close_btn.pack(side="right", padx=(6, 0))

            pill = _make_pill_badge(
                hdr,
                tr(lang, f"level_{snap.effective_level}"),
                lvl_color,
                p.pill_fg,
                p,
                parent_bg=p.bg,
            )
            pill.pack(side="right")

        # Big Uptime readout
        tk.Label(card, text=snap.uptime_str, bg=p.bg, fg=p.fg, font=p.font_title).pack(anchor="w", pady=(0 if p.is_aero else 8, 0))
        tk.Label(
            card,
            text=f"{tr(lang, 'last_boot')}: {snap.last_boot.strftime('%d.%m.%Y %H:%M')}",
            bg=p.bg,
            fg=p.fg_muted,
            font=p.font_body,
        ).pack(anchor="w", pady=(0, 12))

        # Elevated stats card
        box_outer, box = _make_card(card, p, pad_x=12, pad_y=10)
        box_outer.pack(fill="x", pady=(0, 10))

        def row(lbl: str, val: str, val_color: str | None = None, divider: bool = False) -> None:
            if divider and not p.is_legacy:
                tk.Frame(box, bg=p.border_subtle, height=1).pack(fill="x", pady=4)
            r = tk.Frame(box, bg=p.bg_card)
            r.pack(fill="x", pady=2)
            tk.Label(r, text=lbl, bg=p.bg_card, fg=p.fg_muted, font=p.font_body).pack(side="left", padx=(0, 14))
            tk.Label(r, text=val, bg=p.bg_card, fg=val_color or p.fg, font=p.font_body_bold).pack(side="right")

        row(tr(lang, "sleeps"), f"{snap.sleep_count}  |  {tr(lang, 'hibernates')}: {snap.hibernate_count}")
        fat_clr = p.fg if snap.fatigue_level == "OK" else p.level_color(snap.fatigue_level)
        fat_txt = snap.fatigue_summary[:34] + ("..." if len(snap.fatigue_summary) > 34 else "")
        row(tr(lang, "fatigue"), fat_txt, fat_clr, divider=True)

        # Smooth green -> yellow -> red gradient for each Kernel / UI metric
        if not p.is_legacy:
            tk.Frame(box, bg=p.border_subtle, height=1).pack(fill="x", pady=4)
        kr = tk.Frame(box, bg=p.bg_card)
        kr.pack(fill="x", pady=2)
        tk.Label(kr, text=tr(lang, "kernel_metrics"), bg=p.bg_card, fg=p.fg_muted, font=p.font_body).pack(side="left", padx=(0, 10))

        fcfg = self.app.cfg.data.get("fatigue", {})
        w_np = float(fcfg.get("warnNonPagedPoolMB", 1800))
        w_dwm = float(fcfg.get("warnDwmRamMB", 1200))
        w_hnd = float(fcfg.get("warnExplorerHandles", 20000))

        c_np = metric_gradient_color(snap.nonpaged_mb, w_np * 0.55, w_np, w_np * 1.65, is_dark=p.is_dark)
        c_dwm = metric_gradient_color(snap.dwm_mb, w_dwm * 0.55, w_dwm, w_dwm * 1.75, is_dark=p.is_dark)
        c_hnd = metric_gradient_color(snap.explorer_handles, w_hnd * 0.58, w_hnd, w_hnd * 1.75, is_dark=p.is_dark)

        km_vals = tk.Frame(kr, bg=p.bg_card)
        km_vals.pack(side="right")
        tk.Label(km_vals, text=f"NP {snap.nonpaged_mb}MB", bg=p.bg_card, fg=c_np, font=p.font_body_bold).pack(side="left")
        tk.Label(km_vals, text=" | ", bg=p.bg_card, fg=p.fg_muted, font=p.font_body).pack(side="left")
        tk.Label(km_vals, text=f"DWM {snap.dwm_mb}MB", bg=p.bg_card, fg=c_dwm, font=p.font_body_bold).pack(side="left")
        tk.Label(km_vals, text=" | ", bg=p.bg_card, fg=p.fg_muted, font=p.font_body).pack(side="left")
        tk.Label(km_vals, text=f"Hnd {snap.explorer_handles}", bg=p.bg_card, fg=c_hnd, font=p.font_body_bold).pack(side="left")

        longest_h = self.app.stats.longest_streak_hours()
        avg_h = self.app.stats.average_uptime_hours()
        row(tr(lang, "streak_record"), format_duration(longest_h * 3600, lang), divider=True)
        row(tr(lang, "avg_uptime"), format_duration(avg_h * 3600, lang))

        # Active schedule indicator
        sched = self.app.scheduler.active
        sched_text = tr(lang, "sched_active", desc=sched.description) if sched else tr(lang, "sched_none")
        tk.Label(
            card,
            text=sched_text,
            bg=p.bg,
            fg=p.accent_orange if sched else p.fg_muted,
            font=p.font_body_bold if sched else p.font_body,
        ).pack(anchor="w", pady=(0, 10))

        # Action buttons grid
        btn_row1 = tk.Frame(card, bg=p.bg)
        btn_row1.pack(fill="x", pady=(0, 6))
        _make_btn(
            btn_row1,
            tr(lang, "btn_smart_reboot"),
            lambda: (win.destroy(), self.show_reboot_dialog()),
            p,
            variant="green",
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))
        _make_btn(
            btn_row1,
            tr(lang, "btn_schedule"),
            lambda: (win.destroy(), self.show_schedule_dialog()),
            p,
        ).pack(side="right", fill="x", expand=True, padx=(4, 0))

        btn_row2 = tk.Frame(card, bg=p.bg)
        btn_row2.pack(fill="x")

        msg_slot = tk.Frame(btn_row2, bg=p.bg)
        msg_slot.pack(side="left", fill="x", expand=True, padx=(0, 4))

        def _render_msg_toggle() -> None:
            for child in msg_slot.winfo_children():
                child.destroy()
            enabled = bool(self.app.cfg.data.get("notificationsEnabled", True))
            lbl = tr(lang, "btn_messages_on" if enabled else "btn_messages_off")
            _make_btn(
                msg_slot,
                lbl,
                lambda: (self.app.toggle_notifications(), _render_msg_toggle()),
                p,
            ).pack(fill="x", expand=True)

        _render_msg_toggle()

        _make_btn(
            btn_row2,
            tr(lang, "btn_settings"),
            lambda: (win.destroy(), self.show_settings_dialog()),
            p,
        ).pack(side="right", fill="x", expand=True, padx=(4, 0))

        # Dynamic DPI-safe placement inside primary monitor work area
        win.update_idletasks()
        apply_window_chrome(win, p)
        w = max(384, win.winfo_reqwidth())
        h = max(368, win.winfo_reqheight() + 4)
        _, _, work_r, work_b = _get_work_area(self.root)
        margin = 16 if p.is_aero else 12
        x = max(margin, work_r - w - margin)
        y = max(margin, work_b - h - margin)

        if glass_win is not None:
            glass_win.geometry(f"{w + 16}x{h + 16}+{x - 8}+{y - 8}")
            glass_win.update_idletasks()
            apply_aero_glass_frame_chrome(glass_win, border_hex="#4E92C6", alpha=0.52)

        win.geometry(f"{w}x{h}+{x}+{y}")
        win.update_idletasks()

        if glass_win is not None:
            win.lift(glass_win)

            def _keep_win_on_top(_e: Any = None) -> None:
                if win.winfo_exists():
                    win.lift()
                    win.focus_force()

            glass_win.bind("<Button-1>", _keep_win_on_top)
            glass_win.bind("<FocusIn>", _keep_win_on_top)

        def _on_flyout_destroy(e: Any) -> None:
            if e.widget is win:
                if self._flyout is win:
                    self._flyout = None
                if glass_win is not None:
                    try:
                        if glass_win.winfo_exists():
                            glass_win.destroy()
                    except Exception:
                        pass
                    if self._flyout_glass is glass_win:
                        self._flyout_glass = None

        win.bind("<Destroy>", _on_flyout_destroy)
        win.bind("<Escape>", lambda _e: win.destroy())

        def _check_focus_out() -> None:
            if not win.winfo_exists():
                return
            focused = win.focus_get()
            if focused is None:
                win.destroy()
                return
            try:
                top = focused.winfo_toplevel()
            except Exception:
                top = None
            if top not in (win, glass_win):
                win.destroy()

        win.bind("<FocusOut>", lambda _e: win.after(120, _check_focus_out))
        win.focus_force()

    # ------------------------------------------------------------------
    # 2. Smart Reboot Dialog
    # ------------------------------------------------------------------
    def show_reboot_dialog(self) -> None:
        if self._reboot_win and self._reboot_win.winfo_exists():
            self._reboot_win.lift()
            self._reboot_win.focus_force()
            return

        p = self._palette()
        _configure_ttk_style(self.root, p)
        lang = self.app.lang()
        snap = self.app.latest_snapshot
        items = collect_active_session_items()

        win = tk.Toplevel(self.root)
        self._reboot_win = win
        win.title(tr(lang, "reboot_dialog_title"))
        win.configure(bg=p.bg)
        win.minsize(610, 490)
        win.resizable(True, True)
        win.attributes("-topmost", True)
        apply_window_chrome(win, p)

        shell_parent = _make_aero_dialog_shell(win, p)
        pad = tk.Frame(shell_parent, bg=p.bg, padx=18, pady=14)
        pad.pack(fill="both", expand=True)

        tk.Label(
            pad,
            text=f"{tr(lang, 'uptime')}: {snap.uptime_str}  |  {tr(lang, 'sleeps')}: {snap.sleep_count}, {tr(lang, 'hibernates')}: {snap.hibernate_count}",
            bg=p.bg,
            fg=p.fg,
            font=p.font_heading,
        ).pack(anchor="w")
        tk.Label(pad, text=tr(lang, "reboot_dialog_sub"), bg=p.bg, fg=p.fg_muted, font=p.font_body).pack(anchor="w", pady=(2, 10))

        # Select All / None
        top_btns = tk.Frame(pad, bg=p.bg)
        top_btns.pack(fill="x", pady=(0, 8))

        vars_list: list[tk.BooleanVar] = []

        def set_all(val: bool) -> None:
            for v in vars_list:
                v.set(val)

        _make_btn(top_btns, tr(lang, "btn_select_all"), lambda: set_all(True), p).pack(side="left", padx=(0, 6))
        _make_btn(top_btns, tr(lang, "btn_select_none"), lambda: set_all(False), p).pack(side="left")

        # Scrollable checklist
        list_frame = tk.Frame(
            pad,
            bg=p.bg_card,
            highlightbackground=p.gloss_border if p.is_aero else p.border,
            highlightthickness=1,
        )
        list_frame.pack(fill="both", expand=True, pady=(0, 10))

        canvas = tk.Canvas(list_frame, bg=p.bg_card, highlightthickness=0, height=230)
        sb = ttk.Scrollbar(list_frame, orient="vertical", command=canvas.yview, style="UG.Vertical.TScrollbar")
        inner = tk.Frame(canvas, bg=p.bg_card)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        sb.pack(side="right", fill="y")

        def _on_wheel(event: Any) -> None:
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind("<MouseWheel>", _on_wheel)
        inner.bind("<MouseWheel>", _on_wheel)

        if not items:
            tk.Label(inner, text=tr(lang, "reboot_no_items"), bg=p.bg_card, fg=p.fg_muted, font=p.font_body).pack(anchor="w", pady=8, padx=6)
        else:
            for it in items:
                v = tk.BooleanVar(value=bool(it.get("checked", True)))
                vars_list.append(v)
                cb = _make_checkbutton(
                    inner,
                    text=it["display"],
                    variable=v,
                    palette=p,
                    bg=p.bg_card,
                    font=("Consolas", 9),
                )
                cb.configure(anchor="w")
                cb.pack(fill="x", anchor="w", pady=1)
                cb.bind("<MouseWheel>", _on_wheel)

        var_graceful = tk.BooleanVar(value=True)
        var_clip = tk.BooleanVar(value=True)
        for text, var in (
            (tr(lang, "reboot_opt_graceful"), var_graceful),
            (tr(lang, "reboot_opt_clip"), var_clip),
        ):
            _make_checkbutton(pad, text=text, variable=var, palette=p, bg=p.bg).pack(anchor="w", pady=1)

        actions = tk.Frame(pad, bg=p.bg)
        actions.pack(fill="x", pady=(12, 0))

        def do_smart() -> None:
            selected = [items[i] for i, v in enumerate(vars_list) if v.get()]
            win.destroy()
            self.app.perform_smart_reboot(selected, copy_last_cmd=var_clip.get(), graceful=var_graceful.get())

        def do_clean() -> None:
            win.destroy()
            self.app.perform_clean_reboot()

        _make_btn(actions, tr(lang, "reboot_btn_smart"), do_smart, p, variant="green").pack(side="left", padx=(0, 8))
        _make_btn(actions, tr(lang, "reboot_btn_clean"), do_clean, p, variant="orange").pack(side="left", padx=(0, 8))
        _make_btn(actions, tr(lang, "btn_cancel"), win.destroy, p).pack(side="right")

    # ------------------------------------------------------------------
    # 3. Settings Window (with Themes section & Frutiger Aero Easter Egg)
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
        win.minsize(565, 0)
        win.resizable(False, False)

        # Persistent form state across live theme previews
        v_warn_h = tk.StringVar(value=str(cfg.get("warnHours", 48)))
        v_alert_h = tk.StringVar(value=str(cfg.get("alertHours", 72)))
        v_crit_h = tk.StringVar(value=str(cfg.get("criticalHours", 120)))
        v_sleep = tk.StringVar(value=str(fcfg.get("warnSleepCount", 12)))
        v_hib = tk.StringVar(value=str(fcfg.get("warnHibernateCount", 3)))
        v_np = tk.StringVar(value=str(fcfg.get("warnNonPagedPoolMB", 1800)))
        v_dwm = tk.StringVar(value=str(fcfg.get("warnDwmRamMB", 1200)))

        v_quiet_en = tk.BooleanVar(value=bool(cfg.get("quietHoursEnabled", False)))
        v_qstart = tk.StringVar(value=str(cfg.get("quietHoursStart", "23:00")))
        v_qend = tk.StringVar(value=str(cfg.get("quietHoursEnd", "08:00")))
        v_fs = tk.BooleanVar(value=bool(cfg.get("suppressInFullscreen", True)))

        v_lang = tk.StringVar(value=str(cfg.get("language", "auto")))
        v_style = tk.StringVar(value=str(cfg.get("iconStyle", "halo")))
        v_off = tk.IntVar(value=int(cfg.get("iconOffsetY", -2)))

        v_legacy = tk.BooleanVar(value=bool(cfg.get("themeLegacy", False)))
        v_light = tk.BooleanVar(value=bool(cfg.get("themeLight", False)))
        v_dark = tk.BooleanVar(value=bool(cfg.get("themeDark", True)))
        if not v_light.get() and not v_dark.get():
            v_dark.set(True)
        elif v_light.get() and v_dark.get():
            v_dark.set(False)
        unlocked_state = {"unlocked": bool(cfg.get("frutigerAeroUnlocked", False))}
        v_aero = tk.BooleanVar(value=bool(cfg.get("themeFrutigerAero", False)) and unlocked_state["unlocked"])

        container_holder: dict[str, tk.Frame | None] = {"root_frame": None}

        def _draft_theme_cfg() -> dict[str, Any]:
            return {
                "themeLegacy": v_legacy.get(),
                "themeLight": v_light.get(),
                "themeDark": v_dark.get(),
                "themeFrutigerAero": v_aero.get(),
                "frutigerAeroUnlocked": unlocked_state["unlocked"],
            }

        def save_all() -> None:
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
            cfg["themeLegacy"] = bool(v_legacy.get())
            cfg["themeLight"] = bool(v_light.get())
            cfg["themeDark"] = bool(v_dark.get())
            cfg["frutigerAeroUnlocked"] = bool(unlocked_state["unlocked"])
            cfg["themeFrutigerAero"] = bool(v_aero.get()) if unlocked_state["unlocked"] else False

            self.app.cfg.save(cfg)
            self.app.refresh_now(force_health=True)
            if self._flyout and self._flyout.winfo_exists():
                try:
                    self._flyout.destroy()
                    self._flyout = None
                except Exception:
                    pass
            self._destroy_flyout_glass()
            win.destroy()

        def rebuild_contents() -> None:
            if not win.winfo_exists():
                return
            p = self._palette(_draft_theme_cfg())
            _configure_ttk_style(self.root, p)
            win.configure(bg=p.bg)

            old = container_holder["root_frame"]
            if old is not None:
                try:
                    old.destroy()
                except Exception:
                    pass

            root_frame = tk.Frame(win, bg=p.bg)
            root_frame.pack(fill="both", expand=True)
            container_holder["root_frame"] = root_frame

            shell_parent = _make_aero_dialog_shell(root_frame, p)
            pad = tk.Frame(shell_parent, bg=p.bg, padx=16, pady=12)
            pad.pack(fill="both", expand=True)

            def section_header(parent: tk.Misc, title: str, bg: str) -> tk.Frame:
                hdr = tk.Frame(parent, bg=bg)
                hdr.pack(fill="x", pady=(0, 6))
                tk.Label(hdr, text=title, bg=bg, fg=p.accent_blue, font=p.font_section).pack(side="left")
                return hdr

            # --- Card 1: Thresholds (compact 2-column grid) ---
            c_thr_out, c_thr = _make_card(pad, p, pad_x=12, pad_y=10)
            c_thr_out.pack(fill="x", pady=(0, 8))
            section_header(c_thr, tr(lang, "sec_thresholds"), p.bg_card)

            grid_thr = tk.Frame(c_thr, bg=p.bg_card)
            grid_thr.pack(fill="x")
            grid_thr.columnconfigure(0, weight=1)
            grid_thr.columnconfigure(1, weight=1)

            thr_fields = [
                (tr(lang, "lbl_warn_h"), v_warn_h),
                (tr(lang, "lbl_warn_sleep"), v_sleep),
                (tr(lang, "lbl_alert_h"), v_alert_h),
                (tr(lang, "lbl_warn_hib"), v_hib),
                (tr(lang, "lbl_crit_h"), v_crit_h),
                (tr(lang, "lbl_np_pool"), v_np),
                (tr(lang, "lbl_dwm_ram"), v_dwm),
            ]
            for idx, (lbl_txt, var) in enumerate(thr_fields):
                r_idx = idx // 2
                c_idx = idx % 2
                cell = tk.Frame(grid_thr, bg=p.bg_card)
                cell.grid(row=r_idx, column=c_idx, sticky="ew", padx=(0 if c_idx == 0 else 10, 0), pady=2)
                tk.Label(cell, text=lbl_txt, bg=p.bg_card, fg=p.fg, font=p.font_body).pack(side="left")
                _make_entry(cell, var, p, width=7).pack(side="right", padx=(6, 0))

            # --- Card 2: Quiet Hours ---
            c_qh_out, c_qh = _make_card(pad, p, pad_x=12, pad_y=9)
            c_qh_out.pack(fill="x", pady=(0, 8))
            section_header(c_qh, tr(lang, "sec_quiet"), p.bg_card)

            qr = tk.Frame(c_qh, bg=p.bg_card)
            qr.pack(fill="x", pady=(0, 2))
            _make_checkbutton(qr, tr(lang, "lbl_quiet_en"), v_quiet_en, p, bg=p.bg_card).pack(side="left")
            _make_entry(qr, v_qend, p, width=6).pack(side="right", padx=(4, 0))
            tk.Label(qr, text=tr(lang, "lbl_quiet_to"), bg=p.bg_card, fg=p.fg_muted, font=p.font_body).pack(side="right", padx=(8, 0))
            _make_entry(qr, v_qstart, p, width=6).pack(side="right", padx=(4, 0))
            tk.Label(qr, text=tr(lang, "lbl_quiet_from"), bg=p.bg_card, fg=p.fg_muted, font=p.font_body).pack(side="right")

            _make_checkbutton(c_qh, tr(lang, "lbl_fullscreen"), v_fs, p, bg=p.bg_card).pack(anchor="w", pady=(2, 0))

            # --- Card 3: Icon & Language ---
            c_ic_out, c_ic = _make_card(pad, p, pad_x=12, pad_y=9)
            c_ic_out.pack(fill="x", pady=(0, 8))
            section_header(c_ic, tr(lang, "sec_icon"), p.bg_card)

            r_ic1 = tk.Frame(c_ic, bg=p.bg_card)
            r_ic1.pack(fill="x", pady=2)
            tk.Label(r_ic1, text=tr(lang, "lbl_lang"), bg=p.bg_card, fg=p.fg, font=p.font_body).pack(side="left")
            ttk.Combobox(
                r_ic1,
                textvariable=v_lang,
                values=["auto", "en", "uk"],
                state="readonly",
                width=9,
                style="UG.TCombobox",
            ).pack(side="left", padx=(8, 16))
            ttk.Combobox(
                r_ic1,
                textvariable=v_style,
                values=["halo", "ring", "days"],
                state="readonly",
                width=9,
                style="UG.TCombobox",
            ).pack(side="right")
            tk.Label(r_ic1, text=tr(lang, "lbl_icon_style"), bg=p.bg_card, fg=p.fg, font=p.font_body).pack(side="right", padx=(0, 8))

            r_off = tk.Frame(c_ic, bg=p.bg_card)
            r_off.pack(fill="x", pady=(4, 0))
            tk.Label(r_off, text=tr(lang, "lbl_icon_offset"), bg=p.bg_card, fg=p.fg, font=p.font_body).pack(side="left")
            tk.Scale(
                r_off,
                from_=-6,
                to=6,
                orient="horizontal",
                variable=v_off,
                bg=p.bg_card,
                fg=p.fg,
                activebackground=p.accent_primary,
                troughcolor=p.bg_input,
                highlightthickness=0,
                length=140,
                font=p.font_small,
            ).pack(side="right")

            # --- Card 4: Themes (+ Frutiger Aero Bubble Easter Egg) ---
            c_th_out, c_th = _make_card(pad, p, pad_x=12, pad_y=9)
            c_th_out.pack(fill="x", pady=(0, 8))

            th_hdr = tk.Frame(c_th, bg=p.bg_card)
            th_hdr.pack(fill="x", pady=(0, 6))

            th_checks_row = tk.Frame(c_th, bg=p.bg_card)
            th_checks_row.pack(fill="x")

            cb_refs: dict[str, tk.Checkbutton | None] = {
                "legacy": None,
                "light": None,
                "dark": None,
                "aero": None,
            }

            def sync_theme_check_states() -> None:
                aero_on = bool(unlocked_state["unlocked"] and v_aero.get())
                st = "disabled" if aero_on else "normal"
                for key in ("legacy", "light", "dark"):
                    cb = cb_refs.get(key)
                    if cb is not None and cb.winfo_exists():
                        cb.configure(state=st)

            def on_toggle_light() -> None:
                if v_light.get():
                    v_dark.set(False)
                else:
                    v_dark.set(True)
                rebuild_contents()

            def on_toggle_dark() -> None:
                if v_dark.get():
                    v_light.set(False)
                else:
                    v_light.set(True)
                rebuild_contents()

            def on_toggle_legacy() -> None:
                rebuild_contents()

            def on_toggle_aero() -> None:
                sync_theme_check_states()
                rebuild_contents()

            cb_legacy = _make_checkbutton(th_checks_row, tr(lang, "theme_legacy"), v_legacy, p, command=on_toggle_legacy, bg=p.bg_card)
            cb_legacy.pack(side="left", padx=(0, 14))
            cb_light = _make_checkbutton(th_checks_row, tr(lang, "theme_light"), v_light, p, command=on_toggle_light, bg=p.bg_card)
            cb_light.pack(side="left", padx=(0, 14))
            cb_dark = _make_checkbutton(th_checks_row, tr(lang, "theme_dark"), v_dark, p, command=on_toggle_dark, bg=p.bg_card)
            cb_dark.pack(side="left", padx=(0, 14))
            cb_refs["legacy"] = cb_legacy
            cb_refs["light"] = cb_light
            cb_refs["dark"] = cb_dark

            def reveal_aero_checkbox() -> None:
                if cb_refs["aero"] is not None and cb_refs["aero"].winfo_exists():
                    return
                if not th_checks_row.winfo_exists():
                    return
                cb_a = _make_checkbutton(
                    th_checks_row,
                    tr(lang, "theme_aero"),
                    v_aero,
                    p,
                    command=on_toggle_aero,
                    bg=p.bg_card,
                    font=p.font_body_bold,
                )
                cb_a.pack(side="left")
                cb_refs["aero"] = cb_a
                sync_theme_check_states()

            def on_bubble_unlocked() -> None:
                unlocked_state["unlocked"] = True
                cfg["frutigerAeroUnlocked"] = True
                try:
                    self.app.cfg.save(cfg)
                except Exception:
                    pass
                try:
                    send_toast(
                        tr(lang, "aero_unlocked_toast_title"),
                        tr(lang, "aero_unlocked_toast_body"),
                        urgent=False,
                        fallback_tray=getattr(self.app, "tray", None),
                    )
                except Exception:
                    pass
                reveal_aero_checkbox()

            if not unlocked_state["unlocked"]:
                bubble = _AeroBubbleWidget(th_hdr, bg=p.bg_card, on_unlock=on_bubble_unlocked)
                bubble.pack(side="left", padx=(0, 6))
                # Expose reference on window for tests/inspection
                win._aero_bubble = bubble  # type: ignore[attr-defined]
            else:
                win._aero_bubble = None  # type: ignore[attr-defined]
                reveal_aero_checkbox()

            tk.Label(th_hdr, text=tr(lang, "sec_themes"), bg=p.bg_card, fg=p.accent_blue, font=p.font_section).pack(side="left")
            sync_theme_check_states()

            # --- Card 5: System (Watchdog) ---
            c_sys_out, c_sys = _make_card(pad, p, pad_x=12, pad_y=9)
            c_sys_out.pack(fill="x", pady=(0, 10))
            section_header(c_sys, tr(lang, "sec_system"), p.bg_card)

            wd_lbl = tk.Label(c_sys, text="", bg=p.bg_card, fg=p.fg_muted, font=p.font_body)
            wd_lbl.pack(anchor="w")

            def refresh_wd_status() -> None:
                inst = is_watchdog_installed()
                wd_lbl.configure(
                    text=tr(lang, "wd_status_on" if inst else "wd_status_off"),
                    fg=p.level_ok if inst else p.fg_muted,
                )

            refresh_wd_status()
            wd_btns = tk.Frame(c_sys, bg=p.bg_card)
            wd_btns.pack(fill="x", pady=(6, 0))
            _make_btn(wd_btns, tr(lang, "btn_install_wd"), lambda: (install_watchdog_tasks(), refresh_wd_status()), p).pack(side="left", padx=(0, 6))
            _make_btn(wd_btns, tr(lang, "btn_uninstall_wd"), lambda: (uninstall_watchdog_tasks(), refresh_wd_status()), p).pack(side="left")

            # --- Footer ---
            footer = tk.Frame(pad, bg=p.bg)
            footer.pack(fill="x")
            _make_btn(footer, tr(lang, "btn_save"), save_all, p, variant="green").pack(side="right")
            _make_btn(footer, tr(lang, "btn_cancel"), win.destroy, p).pack(side="right", padx=(0, 8))

            win.update_idletasks()
            apply_window_chrome(win, p)

        rebuild_contents()

    # ------------------------------------------------------------------
    # 4. Schedule Reboot Dialog
    # ------------------------------------------------------------------
    def show_schedule_dialog(self) -> None:
        if self._sched_win and self._sched_win.winfo_exists():
            self._sched_win.lift()
            self._sched_win.focus_force()
            return

        p = self._palette()
        _configure_ttk_style(self.root, p)
        lang = self.app.lang()
        win = tk.Toplevel(self.root)
        self._sched_win = win
        win.title(tr(lang, "sched_title"))
        win.configure(bg=p.bg)
        win.minsize(450, 0)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        apply_window_chrome(win, p)

        shell_parent = _make_aero_dialog_shell(win, p)
        pad = tk.Frame(shell_parent, bg=p.bg, padx=18, pady=14)
        pad.pack(fill="both", expand=True)

        v_mode = tk.StringVar(value="delay")
        v_mins = tk.StringVar(value="30")
        v_time = tk.StringVar(value="03:00")

        running_procs = sorted({
            (proc.info.get("name") or "")
            for proc in psutil.process_iter(["name"])
            if proc.info.get("name")
        }, key=str.lower)
        v_proc = tk.StringVar(value=running_procs[0] if running_procs else "ffmpeg.exe")

        c_out, c_in = _make_card(pad, p, pad_x=14, pad_y=12)
        c_out.pack(fill="x", pady=(0, 10))

        def make_radio(parent: tk.Misc, text: str, val: str) -> tk.Radiobutton:
            return tk.Radiobutton(
                parent,
                text=text,
                variable=v_mode,
                value=val,
                bg=p.bg_card,
                fg=p.fg,
                selectcolor=p.check_select,
                activebackground=p.bg_card,
                activeforeground=p.fg,
                font=p.font_body,
                cursor="hand2",
                bd=0,
                highlightthickness=0,
            )

        r1 = tk.Frame(c_in, bg=p.bg_card)
        r1.pack(fill="x", pady=4)
        make_radio(r1, tr(lang, "sched_mode_delay"), "delay").pack(side="left")
        _make_entry(r1, v_mins, p, width=10).pack(side="right")

        r2 = tk.Frame(c_in, bg=p.bg_card)
        r2.pack(fill="x", pady=4)
        make_radio(r2, tr(lang, "sched_mode_time"), "time").pack(side="left")
        _make_entry(r2, v_time, p, width=10).pack(side="right")

        r3 = tk.Frame(c_in, bg=p.bg_card)
        r3.pack(fill="x", pady=4)
        make_radio(r3, tr(lang, "sched_mode_proc"), "process").pack(side="left")
        ttk.Combobox(r3, textvariable=v_proc, values=running_procs, width=18, style="UG.TCombobox").pack(side="right")

        v_smart = tk.BooleanVar(value=True)
        _make_checkbutton(pad, tr(lang, "sched_smart_chk"), v_smart, p, bg=p.bg).pack(anchor="w", pady=(2, 8))

        active = self.app.scheduler.active
        tk.Label(
            pad,
            text=tr(lang, "sched_active", desc=active.description) if active else tr(lang, "sched_none"),
            bg=p.bg,
            fg=p.accent_orange if active else p.fg_muted,
            font=p.font_body_bold if active else p.font_body,
        ).pack(anchor="w", pady=(0, 12))

        def start_sched() -> None:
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
                is_alive = any((proc.info.get("name") or "").lower() == check_name.lower() for proc in psutil.process_iter(["name"]))
                if not is_alive:
                    messagebox.showerror(tr(lang, "err_title"), tr(lang, "err_proc_not_running", proc=check_name), parent=win)
                    return
                self.app.scheduler.schedule_on_process_exit(pname, smart=v_smart.get())
            win.destroy()

        btns = tk.Frame(pad, bg=p.bg)
        btns.pack(fill="x", pady=(4, 0))
        _make_btn(btns, tr(lang, "sched_btn_start"), start_sched, p, variant="green").pack(side="left", padx=(0, 6))
        if active:
            _make_btn(btns, tr(lang, "sched_btn_stop"), lambda: (self.app.scheduler.cancel(), win.destroy()), p, variant="red").pack(side="left")
        _make_btn(btns, tr(lang, "btn_cancel"), win.destroy, p).pack(side="right")

    # ------------------------------------------------------------------
    # 5. Scheduled Reboot 60s Countdown Warning (with prominent CANCEL)
    # ------------------------------------------------------------------
    def show_countdown_warning(self, sched: RebootSchedule, seconds: int = 60) -> None:
        if self._countdown_win and self._countdown_win.winfo_exists():
            self._countdown_win.lift()
            return

        p = self._palette()
        _configure_ttk_style(self.root, p)
        lang = self.app.lang()
        win = tk.Toplevel(self.root)
        self._countdown_win = win
        win.title(tr(lang, "countdown_title"))
        win.configure(bg=p.bg)
        win.minsize(460, 0)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        apply_window_chrome(win, p)

        shell_parent = _make_aero_dialog_shell(win, p)
        pad = tk.Frame(shell_parent, bg=p.bg, padx=20, pady=18)
        pad.pack(fill="both", expand=True)

        mode_str = tr(lang, "reboot_btn_smart") if sched.smart_reboot else tr(lang, "reboot_btn_clean")
        state = {"sec": seconds, "cancelled": False}

        c_out, c_in = _make_card(pad, p, pad_x=16, pad_y=14)
        c_out.pack(fill="x", pady=(0, 14))

        tk.Label(c_in, text=tr(lang, "countdown_title"), bg=p.bg_card, fg=p.accent_orange, font=(p.font_bold, 13)).pack(anchor="w")
        msg_lbl = tk.Label(
            c_in,
            text=tr(lang, "countdown_msg", sec=seconds, mode=mode_str),
            bg=p.bg_card,
            fg=p.fg,
            font=(p.font_family, 10),
            justify="left",
        )
        msg_lbl.pack(anchor="w", pady=(8, 0))

        def do_cancel() -> None:
            state["cancelled"] = True
            win.destroy()

        def do_delay() -> None:
            state["cancelled"] = True
            win.destroy()
            self.app.scheduler.schedule_delay(15, smart=sched.smart_reboot)

        def do_now() -> None:
            state["cancelled"] = True
            win.destroy()
            if sched.smart_reboot:
                items = collect_active_session_items()
                self.app.perform_smart_reboot(items, copy_last_cmd=True, graceful=True)
            else:
                self.app.perform_clean_reboot()

        btns = tk.Frame(pad, bg=p.bg)
        btns.pack(fill="x")
        _make_btn(btns, tr(lang, "countdown_cancel"), do_cancel, p, variant="red", font=(p.font_bold, 10)).pack(side="left", padx=(0, 8))
        _make_btn(btns, tr(lang, "countdown_delay"), do_delay, p).pack(side="left", padx=(0, 8))
        _make_btn(btns, tr(lang, "countdown_now"), do_now, p, variant="orange").pack(side="right")

        win.protocol("WM_DELETE_WINDOW", do_cancel)

        def tick() -> None:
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
