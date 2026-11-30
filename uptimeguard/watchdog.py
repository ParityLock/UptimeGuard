"""Single-instance mutex, IPC wake signal, Win32 WM_POWERBROADCAST listener, and zero-SSD-wear Task Scheduler guard."""

from __future__ import annotations

import gc
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import win32api
import win32con
import win32event
import win32gui
import winerror

from . import MUTEX_NAME, WAKE_WINDOW_TITLE
from .config import get_data_dir

WM_UPTIMEGUARD_WAKE = win32con.WM_USER + 42
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_APMRESUMESUSPEND = 0x0007

TASK_LOGON = "UptimeGuard_Logon"
TASK_GUARD = "UptimeGuard_Guard"


class SingleInstance:
    def __init__(self) -> None:
        self.handle = win32event.CreateMutex(None, False, MUTEX_NAME)
        self.already_running = win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS

    def notify_existing(self) -> bool:
        """Send wake message to existing instance so it opens dashboard/toast."""
        hwnd = win32gui.FindWindow(None, WAKE_WINDOW_TITLE)
        if hwnd:
            try:
                win32gui.PostMessage(hwnd, WM_UPTIMEGUARD_WAKE, 0, 0)
                return True
            except Exception:
                pass
        return False

    def release(self) -> None:
        if self.handle:
            try:
                win32api.CloseHandle(self.handle)
            except Exception:
                pass
            self.handle = None


class Win32EventListener:
    """Hidden Win32 window listening to WM_POWERBROADCAST (Resume) & IPC Wake with zero polling."""

    def __init__(self, on_resume: Callable[[], None], on_wake: Callable[[], None]) -> None:
        self.on_resume = on_resume
        self.on_wake = on_wake
        self.hwnd: int | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True, name="Win32EventListener")
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self) -> None:
        if self.hwnd:
            try:
                win32gui.PostMessage(self.hwnd, win32con.WM_CLOSE, 0, 0)
            except Exception:
                pass

    def _run(self) -> None:
        wc = win32gui.WNDCLASS()
        wc.lpszClassName = "UptimeGuardHiddenClass"
        wc.hInstance = win32api.GetModuleHandle(None)

        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == win32con.WM_POWERBROADCAST:
                if wparam in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
                    threading.Timer(5.0, self.on_resume).start()
                return True
            if msg == WM_UPTIMEGUARD_WAKE:
                self.on_wake()
                return 0
            if msg == win32con.WM_DESTROY:
                win32gui.PostQuitMessage(0)
                return 0
            return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

        wc.lpfnWndProc = wnd_proc
        try:
            class_atom = win32gui.RegisterClass(wc)
        except Exception:
            class_atom = wc.lpszClassName

        self.hwnd = win32gui.CreateWindow(
            class_atom,
            WAKE_WINDOW_TITLE,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            wc.hInstance,
            None,
        )
        self._ready.set()
        win32gui.PumpMessages()


def _launch_command() -> tuple[str, str, str]:
    """Return (executable, arguments, working_dir) for Scheduled Tasks."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return (str(exe), "", str(exe.parent))
    py = Path(sys.executable).resolve()
    pyw = py.with_name("pythonw.exe")
    exe = pyw if pyw.exists() else py
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return (str(exe), f'"{main_py}"', str(main_py.parent))


def write_guard_vbs() -> Path:
    """Create a tiny zero-SSD-wear VBS guard script that checks if UptimeGuard is alive before launching."""
    exe, args, _ = _launch_command()
    guard_path = get_data_dir() / "guard.vbs"

    def vbs_esc(s: str) -> str:
        return s.replace('"', '""')

    if getattr(sys, "frozen", False):
        exe_name = Path(exe).name.replace("'", "''")
        wmi_query = f"SELECT ProcessId FROM Win32_Process WHERE Name='{exe_name}'"
        run_cmd = f'"""{vbs_esc(exe)}"""'
    else:
        main_py_esc = str(Path(__file__).resolve().parent.parent / "main.py").replace("\\", "\\\\").replace("'", "''")
        wmi_query = f"SELECT ProcessId FROM Win32_Process WHERE CommandLine LIKE '%{main_py_esc}%'"
        run_cmd = f'"""{vbs_esc(exe)}"" {vbs_esc(args)}"'

    vbs_content = (
        "On Error Resume Next\r\n"
        'Set wmi = GetObject("winmgmts:\\\\.\\root\\cimv2")\r\n'
        f'Set procs = wmi.ExecQuery("{wmi_query}")\r\n'
        "If Err.Number = 0 And procs.Count = 0 Then\r\n"
        '    Set sh = CreateObject("WScript.Shell")\r\n'
        f"    sh.Run {run_cmd}, 0, False\r\n"
        "End If\r\n"
    )
    guard_path.write_text(vbs_content, encoding="utf-8")
    return guard_path


def _com_check_installed() -> bool:
    import win32com.client

    sched = win32com.client.Dispatch("Schedule.Service")
    sched.Connect()
    root = sched.GetFolder("\\")
    try:
        root.GetTask(TASK_GUARD)
        return True
    except Exception:
        return False


def is_watchdog_installed() -> bool:
    try:
        import pythoncom

        pythoncom.CoInitialize()
        try:
            return _com_check_installed()
        finally:
            gc.collect()
            pythoncom.CoUninitialize()
    except Exception:
        return False


def _com_install_tasks(exe: str, args: str, workdir: str, guard_vbs: Path) -> None:
    import win32com.client

    user_id = win32api.GetUserName()
    sched = win32com.client.Dispatch("Schedule.Service")
    sched.Connect()
    root = sched.GetFolder("\\")

    # 1. Logon Task (TriggerType 9 = LogonTrigger for current user, no admin needed)
    td_logon = sched.NewTask(0)
    td_logon.RegistrationInfo.Description = "Start UptimeGuard at user logon"
    td_logon.Principal.UserId = user_id
    td_logon.Principal.LogonType = 3  # TASK_LOGON_INTERACTIVE_TOKEN
    td_logon.Principal.RunLevel = 0   # TASK_RUNLEVEL_LUA
    td_logon.Settings.Enabled = True
    td_logon.Settings.DisallowStartIfOnBatteries = False
    td_logon.Settings.StopIfGoingOnBatteries = False
    td_logon.Settings.StartWhenAvailable = True
    td_logon.Settings.MultipleInstances = 2  # TASK_INSTANCES_IGNORE_NEW
    td_logon.Settings.ExecutionTimeLimit = "PT0S"

    trig_logon = td_logon.Triggers.Create(9)
    trig_logon.UserId = user_id
    trig_logon.Enabled = True

    act_logon = td_logon.Actions.Create(0)
    act_logon.Path = exe
    act_logon.Arguments = args
    act_logon.WorkingDirectory = workdir

    root.RegisterTaskDefinition(TASK_LOGON, td_logon, 6, None, None, 3)

    # 2. Periodic 5-minute silent VBS Guard (zero console flash, zero SSD unpack wear)
    td_guard = sched.NewTask(0)
    td_guard.RegistrationInfo.Description = "Check every 5 min and revive UptimeGuard if stopped"
    td_guard.Principal.UserId = user_id
    td_guard.Principal.LogonType = 3
    td_guard.Principal.RunLevel = 0
    td_guard.Settings.Enabled = True
    td_guard.Settings.DisallowStartIfOnBatteries = False
    td_guard.Settings.StopIfGoingOnBatteries = False
    td_guard.Settings.StartWhenAvailable = True
    td_guard.Settings.MultipleInstances = 2
    td_guard.Settings.ExecutionTimeLimit = "PT1M"

    trig_guard = td_guard.Triggers.Create(1)
    trig_guard.StartBoundary = (datetime.now() + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%S")
    trig_guard.Repetition.Interval = "PT5M"
    trig_guard.Repetition.StopAtDurationEnd = False
    trig_guard.Enabled = True

    act_guard = td_guard.Actions.Create(0)
    act_guard.Path = "wscript.exe"
    act_guard.Arguments = f'//B //Nologo "{guard_vbs}"'

    root.RegisterTaskDefinition(TASK_GUARD, td_guard, 6, None, None, 3)


def install_watchdog_tasks() -> tuple[bool, str]:
    """Register Logon + 5-min silent VBS Guard via native Task Scheduler COM API (no admin required)."""
    exe, args, workdir = _launch_command()
    try:
        import pythoncom

        guard_vbs = write_guard_vbs()
        pythoncom.CoInitialize()
        try:
            _com_install_tasks(exe, args, workdir, guard_vbs)
            return True, "Installed"
        finally:
            gc.collect()
            pythoncom.CoUninitialize()
    except Exception as e:
        return False, str(e)


def _com_uninstall_tasks() -> None:
    import win32com.client

    sched = win32com.client.Dispatch("Schedule.Service")
    sched.Connect()
    root = sched.GetFolder("\\")
    for tn in (TASK_LOGON, TASK_GUARD):
        try:
            root.DeleteTask(tn, 0)
        except Exception:
            pass


def uninstall_watchdog_tasks() -> tuple[bool, str]:
    try:
        import pythoncom

        pythoncom.CoInitialize()
        try:
            _com_uninstall_tasks()
        finally:
            gc.collect()
            pythoncom.CoUninitialize()
        guard_vbs = get_data_dir() / "guard.vbs"
        if guard_vbs.exists():
            try:
                guard_vbs.unlink()
            except Exception:
                pass
        return True, "Removed"
    except Exception as e:
        return False, str(e)
