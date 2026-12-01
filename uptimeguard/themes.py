"""Theme palettes, theme resolution, and Win32 DWM / Frutiger Aero glass chrome helpers."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from typing import Any

# Win32 DWM attributes
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY = 19
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36
DWMWA_SYSTEMBACKDROP_TYPE = 38

DWMWA_COLOR_DEFAULT = 0xFFFFFFFF

DWMWCP_DEFAULT = 0
DWMWCP_DONOTROUND = 1
DWMWCP_ROUND = 2
DWMWCP_ROUNDSMALL = 3

DWMSBT_AUTO = 0
DWMSBT_NONE = 1
DWMSBT_MAINWINDOW = 2
DWMSBT_TRANSIENTWINDOW = 3
DWMSBT_TABBEDWINDOW = 4

# Win32 SetWindowCompositionAttribute constants
WCA_ACCENT_POLICY = 19
ACCENT_DISABLED = 0
ACCENT_ENABLE_GRADIENT = 1
ACCENT_ENABLE_TRANSPARENTGRADIENT = 2
ACCENT_ENABLE_BLURBEHIND = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4


class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint32),
        ("AnimationId", ctypes.c_int),
    ]


class _WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


@dataclass(frozen=True)
class ThemePalette:
    """Complete visual palette and typography definition for UptimeGuard windows."""

    name: str
    is_dark: bool
    is_legacy: bool
    is_aero: bool

    # Surfaces & borders
    bg: str
    bg_card: str
    bg_card_alt: str
    bg_input: str
    border: str
    border_subtle: str
    border_focus: str

    # Foregrounds
    fg: str
    fg_muted: str
    fg_disabled: str
    fg_on_accent: str
    pill_fg: str

    # Buttons & hover states
    btn_bg: str
    btn_hover: str
    btn_active: str
    btn_fg: str
    close_hover_bg: str
    close_hover_fg: str

    # Semantic accents + hover states
    accent_primary: str
    accent_primary_hover: str
    accent_green: str
    accent_green_hover: str
    accent_orange: str
    accent_orange_hover: str
    accent_red: str
    accent_red_hover: str
    accent_blue: str
    accent_blue_hover: str

    # Status level colors
    level_ok: str
    level_warn: str
    level_alert: str
    level_critical: str

    # Controls
    check_select: str

    # Typography (integer sizes only - Tkinter rejects float font sizes)
    font_family: str = "Segoe UI"
    font_semibold: str = "Segoe UI Semibold"
    font_bold: str = "Segoe UI Bold"
    font_title: tuple[str, int] = ("Segoe UI Semibold", 22)
    font_heading: tuple[str, int] = ("Segoe UI Semibold", 11)
    font_section: tuple[str, int] = ("Segoe UI Semibold", 10)
    font_body: tuple[str, int] = ("Segoe UI", 9)
    font_body_bold: tuple[str, int] = ("Segoe UI Semibold", 9)
    font_small: tuple[str, int] = ("Segoe UI", 8)
    font_badge: tuple[str, int] = ("Segoe UI Bold", 8)
    font_btn: tuple[str, int] = ("Segoe UI Semibold", 9)

    # Geometry & polish
    border_radius: int = 10
    card_border_width: int = 1
    card_pad_x: int = 14
    card_pad_y: int = 12

    # Frutiger Aero gloss & Windows glass tint (0xAABBGGRR)
    gloss_top: str = "#E6F9FF"
    gloss_bottom: str = "#38B6F0"
    gloss_border: str = "#8EE0FF"
    glass_tint_abgr: int = 0xB8FFE2A8
    window_alpha: float = 1.0

    @property
    def level_hex(self) -> dict[str, str]:
        return {
            "OK": self.level_ok,
            "WARN": self.level_warn,
            "ALERT": self.level_alert,
            "CRITICAL": self.level_critical,
        }

    def level_color(self, level: str) -> str:
        return self.level_hex.get(level, self.level_ok)


POLISHED_DARK = ThemePalette(
    name="polished_dark",
    is_dark=True,
    is_legacy=False,
    is_aero=False,
    bg="#111318",
    bg_card="#1A1D24",
    bg_card_alt="#21252F",
    bg_input="#232834",
    border="#2A2F3A",
    border_subtle="#232833",
    border_focus="#3B82F6",
    fg="#F3F5F9",
    fg_muted="#949CAE",
    fg_disabled="#555C6E",
    fg_on_accent="#FFFFFF",
    pill_fg="#0B0D12",
    btn_bg="#262B36",
    btn_hover="#323949",
    btn_active="#3C4457",
    btn_fg="#F3F5F9",
    close_hover_bg="#C42B1C",
    close_hover_fg="#FFFFFF",
    accent_primary="#3B82F6",
    accent_primary_hover="#5494FF",
    accent_green="#16A34A",
    accent_green_hover="#22B858",
    accent_orange="#EA580C",
    accent_orange_hover="#F97316",
    accent_red="#DC2626",
    accent_red_hover="#EF4444",
    accent_blue="#3B82F6",
    accent_blue_hover="#5494FF",
    level_ok="#22C55E",
    level_warn="#EAB308",
    level_alert="#F97316",
    level_critical="#EF4444",
    check_select="#232834",
    border_radius=10,
    card_border_width=1,
    card_pad_x=14,
    card_pad_y=12,
    gloss_top="#2A303E",
    gloss_bottom="#1A1D24",
    gloss_border="#3A4254",
    glass_tint_abgr=0x00000000,
    window_alpha=1.0,
)

POLISHED_LIGHT = ThemePalette(
    name="polished_light",
    is_dark=False,
    is_legacy=False,
    is_aero=False,
    bg="#F3F5F9",
    bg_card="#FFFFFF",
    bg_card_alt="#EBF0F7",
    bg_input="#FFFFFF",
    border="#D6DCE6",
    border_subtle="#E4E9F2",
    border_focus="#2563EB",
    fg="#111827",
    fg_muted="#5B6474",
    fg_disabled="#9CA3AF",
    fg_on_accent="#FFFFFF",
    pill_fg="#FFFFFF",
    btn_bg="#E4E9F2",
    btn_hover="#D5DDEA",
    btn_active="#C4CFE0",
    btn_fg="#111827",
    close_hover_bg="#DC2626",
    close_hover_fg="#FFFFFF",
    accent_primary="#2563EB",
    accent_primary_hover="#1D4ED8",
    accent_green="#15803D",
    accent_green_hover="#16A34A",
    accent_orange="#D95D14",
    accent_orange_hover="#EA580C",
    accent_red="#DC2626",
    accent_red_hover="#B91C1C",
    accent_blue="#2563EB",
    accent_blue_hover="#1D4ED8",
    level_ok="#16A34A",
    level_warn="#CA8A04",
    level_alert="#EA580C",
    level_critical="#DC2626",
    check_select="#FFFFFF",
    border_radius=10,
    card_border_width=1,
    card_pad_x=14,
    card_pad_y=12,
    gloss_top="#FFFFFF",
    gloss_bottom="#EBF0F7",
    gloss_border="#CBD5E1",
    glass_tint_abgr=0x00000000,
    window_alpha=1.0,
)

LEGACY_DARK = ThemePalette(
    name="legacy_dark",
    is_dark=True,
    is_legacy=True,
    is_aero=False,
    bg="#18181C",
    bg_card="#222228",
    bg_card_alt="#26262E",
    bg_input="#2B2B33",
    border="#34343E",
    border_subtle="#2E2E38",
    border_focus="#3B82F6",
    fg="#F0F0F5",
    fg_muted="#A0A0B2",
    fg_disabled="#646476",
    fg_on_accent="#FFFFFF",
    pill_fg="#111115",
    btn_bg="#353540",
    btn_hover="#424250",
    btn_active="#4D4D5E",
    btn_fg="#F0F0F5",
    close_hover_bg="#424250",
    close_hover_fg="#FFFFFF",
    accent_primary="#3B82F6",
    accent_primary_hover="#5494FF",
    accent_green="#229654",
    accent_green_hover="#29AD62",
    accent_orange="#D96B27",
    accent_orange_hover="#E87B35",
    accent_red="#DC2626",
    accent_red_hover="#EF4444",
    accent_blue="#3B82F6",
    accent_blue_hover="#5494FF",
    level_ok="#22C55E",
    level_warn="#EAB308",
    level_alert="#F97316",
    level_critical="#DC2626",
    check_select="#2B2B33",
    border_radius=0,
    card_border_width=0,
    card_pad_x=12,
    card_pad_y=10,
    gloss_top="#2B2B33",
    gloss_bottom="#222228",
    gloss_border="#34343E",
    glass_tint_abgr=0x00000000,
    window_alpha=1.0,
)

LEGACY_LIGHT = ThemePalette(
    name="legacy_light",
    is_dark=False,
    is_legacy=True,
    is_aero=False,
    bg="#ECEEF2",
    bg_card="#F8F9FB",
    bg_card_alt="#E3E6EC",
    bg_input="#FFFFFF",
    border="#C5CAD4",
    border_subtle="#D4D8E0",
    border_focus="#2563EB",
    fg="#1A1C22",
    fg_muted="#555A66",
    fg_disabled="#9499A6",
    fg_on_accent="#FFFFFF",
    pill_fg="#FFFFFF",
    btn_bg="#D8DCE4",
    btn_hover="#C9CFD9",
    btn_active="#BAC2CE",
    btn_fg="#1A1C22",
    close_hover_bg="#C9CFD9",
    close_hover_fg="#1A1C22",
    accent_primary="#2563EB",
    accent_primary_hover="#1D4ED8",
    accent_green="#1D8A4B",
    accent_green_hover="#229E56",
    accent_orange="#CF6220",
    accent_orange_hover="#DF6F2B",
    accent_red="#DC2626",
    accent_red_hover="#B91C1C",
    accent_blue="#2563EB",
    accent_blue_hover="#1D4ED8",
    level_ok="#16A34A",
    level_warn="#CA8A04",
    level_alert="#EA580C",
    level_critical="#DC2626",
    check_select="#FFFFFF",
    border_radius=0,
    card_border_width=0,
    card_pad_x=12,
    card_pad_y=10,
    gloss_top="#FFFFFF",
    gloss_bottom="#ECEEF2",
    gloss_border="#C5CAD4",
    glass_tint_abgr=0x00000000,
    window_alpha=1.0,
)

FRUTIGER_AERO = ThemePalette(
    name="frutiger_aero",
    is_dark=False,
    is_legacy=False,
    is_aero=True,
    bg="#D8ECFA",
    bg_card="#FFFFFF",
    bg_card_alt="#F7FBFF",
    bg_input="#FFFFFF",
    border="#6CA8D6",
    border_subtle="#C2DEF2",
    border_focus="#3C7FB1",
    fg="#152436",
    fg_muted="#4A627A",
    fg_disabled="#8EA2B6",
    fg_on_accent="#FFFFFF",
    pill_fg="#FFFFFF",
    btn_bg="#E5EEF6",
    btn_hover="#CBEAFD",
    btn_active="#B4DCF7",
    btn_fg="#152436",
    close_hover_bg="#E04343",
    close_hover_fg="#FFFFFF",
    accent_primary="#1B8CD8",
    accent_primary_hover="#2FA4F0",
    accent_green="#18A957",
    accent_green_hover="#22C066",
    accent_orange="#E87A1E",
    accent_orange_hover="#F68D34",
    accent_red="#D93632",
    accent_red_hover="#EB4945",
    accent_blue="#1B6EA8",
    accent_blue_hover="#2886C8",
    level_ok="#18A957",
    level_warn="#D99B06",
    level_alert="#E87A1E",
    level_critical="#D93632",
    check_select="#FFFFFF",
    border_radius=10,
    card_border_width=1,
    card_pad_x=14,
    card_pad_y=12,
    gloss_top="#FFFFFF",
    gloss_bottom="#D2E8F8",
    gloss_border="#9BC3E2",
    # Windows 7 Aero sky-blue glass tint (0xAABBGGRR)
    glass_tint_abgr=0xB8FAECD8,
    window_alpha=1.0,
)

PALETTES: dict[str, ThemePalette] = {
    POLISHED_DARK.name: POLISHED_DARK,
    POLISHED_LIGHT.name: POLISHED_LIGHT,
    LEGACY_DARK.name: LEGACY_DARK,
    LEGACY_LIGHT.name: LEGACY_LIGHT,
    FRUTIGER_AERO.name: FRUTIGER_AERO,
}


def resolve_theme(cfg: dict[str, Any] | None) -> ThemePalette:
    """Resolve the active ThemePalette from a config dictionary."""
    data = cfg or {}
    if data.get("frutigerAeroUnlocked") and data.get("themeFrutigerAero"):
        return FRUTIGER_AERO
    if data.get("themeLegacy") and data.get("themeLight"):
        return LEGACY_LIGHT
    if data.get("themeLegacy"):
        return LEGACY_DARK
    if data.get("themeLight"):
        return POLISHED_LIGHT
    return POLISHED_DARK


def hex_to_colorref(hex_color: str) -> int:
    """Convert '#RRGGBB' hex color string to Win32 COLORREF (0x00BBGGRR)."""
    s = hex_color.strip().lstrip("#")
    if len(s) != 6:
        return 0xFFFFFFFF  # DWMWA_COLOR_DEFAULT
    r = int(s[0:2], 16)
    g = int(s[2:4], 16)
    b = int(s[4:6], 16)
    return (b << 16) | (g << 8) | r


def _get_hwnd(win: Any) -> int:
    """Return top-level Win32 HWND for a Tk/Toplevel window (including overrideredirect)."""
    win.update_idletasks()
    wid = int(win.winfo_id())
    try:
        parent = int(ctypes.windll.user32.GetParent(wid))
        return parent if parent else wid
    except Exception:
        return wid


def _set_dwm_attr(hwnd: int, attr: int, value: int) -> bool:
    try:
        dwmapi = ctypes.windll.dwmapi
        c_val = ctypes.c_int(value)
        hr = dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(attr),
            ctypes.byref(c_val),
            ctypes.sizeof(c_val),
        )
        return hr == 0
    except Exception:
        return False


def _set_window_accent(hwnd: int, state: int, flags: int = 0, gradient_abgr: int = 0) -> bool:
    """Invoke user32!SetWindowCompositionAttribute for Aero/Acrylic blur-behind."""
    try:
        user32 = ctypes.windll.user32
        fn = user32.SetWindowCompositionAttribute
        fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WINDOWCOMPOSITIONATTRIBDATA)]
        fn.restype = ctypes.c_int

        policy = _ACCENT_POLICY()
        policy.AccentState = state
        policy.AccentFlags = flags
        policy.GradientColor = gradient_abgr
        policy.AnimationId = 0

        data = _WINDOWCOMPOSITIONATTRIBDATA()
        data.Attribute = WCA_ACCENT_POLICY
        data.Data = ctypes.cast(ctypes.byref(policy), ctypes.c_void_p)
        data.SizeOfData = ctypes.sizeof(policy)

        return bool(fn(ctypes.c_void_p(hwnd), ctypes.byref(data)))
    except Exception:
        return False


def apply_window_chrome(win: Any, palette: ThemePalette) -> None:
    """Apply Win32 DWM titlebar, rounded corners, border color, and Aero glass effects."""
    if sys.platform != "win32":
        return

    try:
        hwnd = _get_hwnd(win)
    except Exception:
        return

    # 1. Dark / Light titlebar (Win10 2004+ / Win11, with legacy Win10 1903 fallback)
    dark_flag = 1 if palette.is_dark else 0
    if not _set_dwm_attr(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, dark_flag):
        _set_dwm_attr(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY, dark_flag)

    # 2. Rounded corners (Win11: DWMWCP_ROUND=2 for Polished/Aero, DWMWCP_DEFAULT=0 for Legacy)
    corner_pref = DWMWCP_DEFAULT if palette.is_legacy else DWMWCP_ROUND
    _set_dwm_attr(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, corner_pref)

    # 3. Crisp DWM border color (Win11)
    try:
        colorref = hex_to_colorref(palette.border)
        _set_dwm_attr(hwnd, DWMWA_BORDER_COLOR, colorref)
    except Exception:
        pass

    # 4. Frutiger Aero glass chrome (100% opaque mainframe so background text never bleeds through)
    _set_window_accent(hwnd, state=ACCENT_DISABLED, flags=0, gradient_abgr=0)
    if palette.is_aero:
        _set_dwm_attr(hwnd, DWMWA_CAPTION_COLOR, hex_to_colorref("#BFE0F7"))
        _set_dwm_attr(hwnd, DWMWA_TEXT_COLOR, hex_to_colorref(palette.fg))
        _set_dwm_attr(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_TRANSIENTWINDOW)
        try:
            win.attributes("-alpha", float(palette.window_alpha))
        except Exception:
            pass
    else:
        _set_dwm_attr(hwnd, DWMWA_CAPTION_COLOR, DWMWA_COLOR_DEFAULT)
        _set_dwm_attr(hwnd, DWMWA_TEXT_COLOR, DWMWA_COLOR_DEFAULT)
        _set_dwm_attr(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_AUTO)
        try:
            win.attributes("-alpha", 1.0)
        except Exception:
            pass


def apply_aero_glass_frame_chrome(win: Any, border_hex: str = "#4E92C6", alpha: float = 0.52) -> None:
    """Apply rounded Win11 corners and ~50% translucency to a paired Aero outer glass frame window."""
    if sys.platform != "win32":
        return
    try:
        hwnd = _get_hwnd(win)
        _set_dwm_attr(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
        _set_dwm_attr(hwnd, DWMWA_BORDER_COLOR, hex_to_colorref(border_hex))
    except Exception:
        pass
    try:
        win.attributes("-alpha", float(alpha))
    except Exception:
        pass


def _lerp_hex(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, float(t)))
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    r = int(round(r1 + (r2 - r1) * t))
    g = int(round(g1 + (g2 - g1) * t))
    b = int(round(b1 + (b2 - b1) * t))
    return f"#{r:02X}{g:02X}{b:02X}"


def metric_gradient_color(
    value: float,
    green_at: float,
    warn_at: float,
    crit_at: float,
    is_dark: bool = True,
) -> str:
    """Return a smooth RGB gradient hex color (green -> yellow/amber -> red) for a kernel/UI metric."""
    if is_dark:
        c_green = "#22C55E"
        c_yellow = "#EAB308"
        c_red = "#EF4444"
    else:
        # High-contrast jewel tones for crisp readability on white / Aero cards
        c_green = "#15803D"
        c_yellow = "#B45309"
        c_red = "#DC2626"

    val = float(value)
    if val <= green_at:
        return c_green
    if val >= crit_at:
        return c_red
    if val < warn_at:
        span = max(1e-6, warn_at - green_at)
        return _lerp_hex(c_green, c_yellow, (val - green_at) / span)
    span = max(1e-6, crit_at - warn_at)
    return _lerp_hex(c_yellow, c_red, (val - warn_at) / span)
