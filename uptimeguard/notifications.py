"""Windows native Toast notifications via UTF-16LE WinRT PowerShell + HKCU AUMID registration + tray fallback."""

from __future__ import annotations

import base64
import html
import subprocess
import winreg
from pathlib import Path
from typing import Any

from . import APP_ID, APP_NAME
from .config import get_data_dir
from .icons import render_tray_icon

_aumid_registered = False


def _ensure_aumid_registered() -> Path | None:
    """Register HKCU AppUserModelID (no admin required) so Windows 10/11 reliably shows Toasts & icon."""
    global _aumid_registered
    icon_png = get_data_dir() / "toast_icon.png"
    try:
        if not icon_png.exists():
            render_tray_icon("OK", style="halo", offset_y=0).save(icon_png, format="PNG")
    except Exception:
        icon_png = None

    if not _aumid_registered:
        try:
            key_path = rf"Software\Classes\AppUserModelId\{APP_ID}"
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as k:
                winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
                if icon_png and icon_png.exists():
                    winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(icon_png))
            _aumid_registered = True
        except Exception:
            pass
    return icon_png


def send_toast(
    title: str,
    body: str,
    icon_path: Path | None = None,
    urgent: bool = False,
    fallback_tray: Any = None,
) -> bool:
    default_icon = _ensure_aumid_registered()
    use_icon = icon_path if (icon_path and icon_path.exists()) else default_icon

    esc_title = html.escape(str(title), quote=True)
    esc_body = html.escape(str(body), quote=True)
    duration = "long" if urgent else "short"
    audio_src = "ms-winsoundevent:Notification.Reminder" if urgent else "ms-winsoundevent:Notification.Default"

    img_xml = ""
    if use_icon and use_icon.exists():
        esc_icon = html.escape(str(use_icon), quote=True)
        img_xml = f'<image id="1" placement="appLogoOverride" src="{esc_icon}" />'

    ps_script = f"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xmlStr = @'
<toast duration="{duration}">
  <visual>
    <binding template="ToastGeneric">
      {img_xml}
      <text>{esc_title}</text>
      <text>{esc_body}</text>
    </binding>
  </visual>
  <audio src="{audio_src}" />
</toast>
'@
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($xmlStr)
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$toast.Tag = 'ug_alert'
$toast.Group = 'uptimeguard'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP_ID}').Show($toast)
""".strip()

    try:
        encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
        subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy", "Bypass",
                "-WindowStyle", "Hidden",
                "-EncodedCommand", encoded,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return True
    except Exception:
        if fallback_tray is not None:
            try:
                fallback_tray.notify(str(body), str(title))
                return True
            except Exception:
                pass
        return False
