"""Smart Session Save & Restore: browsers, Explorer folders, PowerShell/Terminal, GUI apps."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import psutil
import win32gui
import win32process

from .telemetry import get_real_boot_time

IGNORE_PROCS = {
    "explorer.exe", "textinputhost.exe", "applicationframehost.exe",
    "systemsettings.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
    "searchhost.exe", "lockapp.exe", "video.ui.exe", "calculatorapp.exe",
    "taskmgr.exe", "nvidia overlay.exe", "uptimeguard.exe", "python.exe", "pythonw.exe",
}
BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "firefox.exe", "vivaldi.exe", "zen.exe"}
CHROMIUM_BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "vivaldi.exe"}
TERMINALS = {"windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe"}


def get_psreadline_last_commands(count: int = 5) -> list[str]:
    appdata = os.environ.get("APPDATA", "")
    hist = Path(appdata) / "Microsoft" / "Windows" / "PowerShell" / "PSReadLine" / "ConsoleHost_history.txt"
    if not hist.exists():
        return []
    try:
        lines = hist.read_text(encoding="utf-8", errors="ignore").splitlines()
        unique: list[str] = []
        for line in reversed(lines[-50:]):
            c = line.strip()
            if c and c not in unique:
                unique.append(c)
                if len(unique) >= count:
                    break
        return unique
    except Exception:
        return []


def _com_get_explorer_folders() -> list[str]:
    import win32com.client

    folders: list[str] = []
    shell = win32com.client.Dispatch("Shell.Application")
    for win in shell.Windows():
        try:
            full = str(getattr(win, "FullName", ""))
            if full.lower().endswith("explorer.exe"):
                path = str(win.Document.Folder.Self.Path)
                if path and os.path.isdir(path) and path not in folders:
                    folders.append(path)
        except Exception:
            continue
    return folders


def get_open_explorer_folders() -> list[str]:
    try:
        import gc
        import pythoncom

        pythoncom.CoInitialize()
        try:
            return _com_get_explorer_folders()
        finally:
            gc.collect()
            pythoncom.CoUninitialize()
    except Exception:
        return []


def _get_visible_windows_by_pid() -> dict[int, str]:
    result: dict[int, str] = {}

    def enum_cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd).strip()
            if title:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid and pid not in result:
                    result[pid] = title
        return True

    try:
        win32gui.EnumWindows(enum_cb, None)
    except Exception:
        pass
    return result


def collect_active_session_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen_exe: set[str] = set()
    win_titles = _get_visible_windows_by_pid()

    procs_info: list[tuple[int, str, str, str]] = []
    for p in psutil.process_iter(["pid", "name", "exe"]):
        try:
            pid = p.info["pid"]
            name = (p.info.get("name") or "").lower()
            exe = p.info.get("exe") or ""
            title = win_titles.get(pid, "")
            procs_info.append((pid, name, exe, title))
        except Exception:
            continue

    # 1. Browsers (even if minimized)
    for pid, name, exe, title in procs_info:
        if name in BROWSERS and exe:
            key = exe.lower()
            if key not in seen_exe:
                seen_exe.add(key)
                disp_title = title if title else "Active session"
                if len(disp_title) > 55:
                    disp_title = disp_title[:52] + "..."
                items.append({
                    "category": "Browser",
                    "name": name,
                    "display": f"[Browser] {name[:-4]} - {disp_title}",
                    "executable": exe,
                    "arguments": "--restore-last-session" if name in CHROMIUM_BROWSERS else "",
                    "checked": True,
                })

    # 2. Explorer folders
    for folder in get_open_explorer_folders():
        items.append({
            "category": "Folder",
            "name": os.path.basename(folder) or folder,
            "display": f"[Folder] {folder}",
            "executable": "explorer.exe",
            "target_path": folder,
            "checked": True,
        })

    # 3. Interactive Terminals
    term_seen = 0
    for pid, name, exe, title in procs_info:
        if name in TERMINALS and title and exe:
            term_seen += 1
            disp = title[:55] + ("..." if len(title) > 55 else "")
            items.append({
                "category": "Terminal",
                "name": name,
                "display": f"[Terminal] {disp}",
                "executable": exe,
                "checked": True,
            })

    # 4. Other GUI apps
    for pid, name, exe, title in procs_info:
        if not title or not exe:
            continue
        if name in IGNORE_PROCS or name in BROWSERS or name in TERMINALS:
            continue
        key = exe.lower()
        if key not in seen_exe:
            seen_exe.add(key)
            disp = title[:55] + ("..." if len(title) > 55 else "")
            items.append({
                "category": "App",
                "name": name,
                "display": f"[App] {name[:-4]} - {disp}",
                "executable": exe,
                "checked": True,
            })

    return items


def save_session_snapshot(
    snapshot_path: Path,
    flag_path: Path,
    selected_items: list[dict[str, Any]],
    copy_last_cmd: bool = True,
    use_graceful: bool = True,
) -> None:
    payload = {
        "savedAt": datetime.now().isoformat(),
        "useGracefulRestart": use_graceful,
        "copyLastCommand": copy_last_cmd,
        "lastPsCommands": get_psreadline_last_commands(5),
        "items": selected_items,
    }
    snapshot_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    flag_path.write_text(payload["savedAt"], encoding="utf-8")


def clear_pending_restore(flag_path: Path) -> None:
    try:
        if flag_path.exists():
            flag_path.unlink()
    except Exception:
        pass


def should_auto_restore(flag_path: Path) -> bool:
    if not flag_path.exists():
        return False
    try:
        saved_at = datetime.fromisoformat(flag_path.read_text(encoding="utf-8").strip())
        last_boot = get_real_boot_time()
        return last_boot > saved_at
    except Exception:
        return False


def execute_reboot(graceful: bool = True, delay_sec: int = 2) -> None:
    flag = "/g" if graceful else "/r"
    res = subprocess.run(
        ["shutdown.exe", flag, "/t", str(delay_sec), "/c", "UptimeGuard Smart Reboot"],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if res.returncode != 0 and graceful:
        subprocess.Popen(
            ["shutdown.exe", "/r", "/t", str(delay_sec), "/c", "UptimeGuard Reboot"],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )


def restore_session(snapshot_path: Path, flag_path: Path, force: bool = False) -> tuple[int, int, int]:
    """Restore saved apps, folders, terminals. Returns (apps, folders, terminals)."""
    if not snapshot_path.exists():
        clear_pending_restore(flag_path)
        return (0, 0, 0)

    if not force:
        # Let Windows shutdown /g reopen registered apps first to avoid duplicates
        time.sleep(8)

    try:
        snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    except Exception:
        clear_pending_restore(flag_path)
        return (0, 0, 0)

    running_names = {(p.info.get("name") or "").lower() for p in psutil.process_iter(["name"])}
    open_folders = set(f.lower() for f in get_open_explorer_folders())

    apps_cnt = 0
    folders_cnt = 0
    terms_cnt = 0
    last_cmds: list[str] = snap.get("lastPsCommands") or []
    copy_last = bool(snap.get("copyLastCommand", True))

    for item in snap.get("items", []):
        cat = item.get("category")
        exe = item.get("executable", "")
        name = (item.get("name") or "").lower()
        try:
            if cat == "Folder":
                target = item.get("target_path", "")
                if target and os.path.isdir(target) and target.lower() not in open_folders:
                    subprocess.Popen(["explorer.exe", target])
                    folders_cnt += 1
                    time.sleep(0.3)
            elif cat == "Browser":
                if name not in running_names and exe and os.path.exists(exe):
                    args = [exe]
                    if item.get("arguments"):
                        args.append(item["arguments"])
                    subprocess.Popen(args)
                    apps_cnt += 1
                    time.sleep(0.5)
            elif cat == "Terminal":
                lines = ["Write-Host '=== Session Restored by UptimeGuard ===' -ForegroundColor Cyan"]
                if last_cmds:
                    lines.append("Write-Host 'Recent PowerShell commands (also in Up-Arrow history):' -ForegroundColor Yellow")
                    for idx, cmd in enumerate(last_cmds, 1):
                        clean_cmd = cmd.replace("\r", " ").replace("\n", " ")
                        safe = clean_cmd.replace("'", "''")
                        lines.append(f"Write-Host '  [{idx}] {safe}' -ForegroundColor Gray")
                    if copy_last and terms_cnt == 0:
                        first_safe = last_cmds[0].replace("\r", " ").replace("\n", " ").replace("'", "''")
                        lines.append(f"Set-Clipboard -Value '{first_safe}'")
                        lines.append("Write-Host 'Latest command copied to clipboard (Ctrl+V).' -ForegroundColor Green")
                ps_script = "; ".join(lines)
                encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
                if name == "windowsterminal.exe" and exe and os.path.exists(exe):
                    subprocess.Popen([exe, "powershell.exe", "-NoExit", "-EncodedCommand", encoded])
                else:
                    subprocess.Popen(["powershell.exe", "-NoExit", "-EncodedCommand", encoded])
                terms_cnt += 1
                time.sleep(0.4)
            else:
                if name not in running_names and exe and os.path.exists(exe):
                    subprocess.Popen([exe])
                    apps_cnt += 1
                    time.sleep(0.4)
        except Exception:
            continue

    clear_pending_restore(flag_path)
    return (apps_cnt, folders_cnt, terms_cnt)
