<p align="center">
  <img src="assets/logo.png" alt="UptimeGuard Logo" width="128" height="128" />
</p>

<h1 align="center">UptimeGuard</h1>

<p align="center">
  <strong>Event-driven Windows uptime, sleep-fatigue watchdog &amp; smart session reboot utility.</strong>
</p>

<p align="center">
  <a href="https://github.com/ParityLock/UptimeGuard/actions/workflows/release.yml"><img src="https://img.shields.io/github/actions/workflow/status/ParityLock/UptimeGuard/release.yml?branch=main&label=Build&style=flat-square" alt="Build Status" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square" alt="MIT License" /></a>
  <a href="https://github.com/ParityLock/UptimeGuard/releases"><img src="https://img.shields.io/github/v/release/ParityLock/UptimeGuard?style=flat-square&color=22c55e" alt="Latest Release" /></a>
  <img src="https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20x64-0078d4?style=flat-square" alt="Windows 10/11" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square" alt="Python 3.10+" />
</p>

---

**UptimeGuard** is a lightweight, zero-bloat Windows tray utility that tracks **true kernel uptime** (immune to Windows Fast Startup), counts **Sleep / Hibernate** cycles, detects early **system fatigue ("sleepiness")** directly from the Windows Event Log and kernel memory pools, and lets you perform a **Smart Reboot** that automatically reopens your browsers, Explorer folders, PowerShell terminals, and desktop apps after a clean restart.

## Key Capabilities

| Module | What It Does |
| :--- | :--- |
| **True Kernel Uptime (`GetTickCount64`)** | Tracks actual time since the last real cold boot or restart, ignoring Windows Fast Startup fake shutdowns that preserve stale kernel state. |
| **Event-Driven Sleep &amp; Fatigue Detector** | Hooks native Win32 `WM_POWERBROADCAST` (`Resume`) to scan immediately after wake-up with zero polling spam. Reads Windows Event Log natively (`win32evtlog`) to count Modern Standby / S3 sleeps (`506`, `42/S3`) and hibernations (`42/S4`). |
| **Early System Degradation Telemetry** | Escalates status (`FRESH` -> `SLEEPY` -> `REBOOT SOON` -> `CRITICAL`) before hard hour limits if it detects accumulated sleep/hibernate cycles, GPU driver resets (`Display 4101`), `dwm.exe` / `explorer.exe` crashes (`Application Error 1000`), `Kernel-PnP` errors (`219`), Windows Update pending reboot flags, or high `NonPagedPool` (`psapi.GetPerformanceInfo`), `dwm.exe` RAM, and `explorer.exe` handle counts. |
| **Instant Escalation Toasts &amp; Focus Mode** | Sends native WinRT Windows Toast notifications (UTF-16LE encoded, custom `AppUserModelId`, tray fallback) the moment status escalates, while automatically suppressing alerts during **Quiet Hours** and fullscreen Direct3D games / Presentation Mode (`SHQueryUserNotificationState`). |
| **Dark Windows 11 Flyout &amp; Streak Stats** | Left-click the tray icon for a borderless dark flyout anchored to the monitor work area, displaying live uptime, sleep/hibernate counts, fatigue reasons, kernel metrics, and local streak records (`stats.json`). |
| **Smart Session Save &amp; Restore** | Dark GUI checklist before rebooting: choose which browsers (`shutdown /g` + `--restore-last-session`), open Explorer folders (`Shell.Application`), PowerShell/Windows Terminal windows (with recent `PSReadLine` commands copied to clipboard), and GUI apps to restore after a clean restart. |
| **Reboot Scheduler + 60s Cancel Guard** | Schedule a Smart or Clean reboot after *N* minutes, at a specific `HH:MM`, or once a chosen process exits — always preceded by a topmost **60-second countdown warning** with prominent **Cancel** and **Delay +15 min** buttons. |
| **Zero-SSD-Wear Self-Healing Watchdog** | One-click installation from Settings (no admin required) via native Task Scheduler COM API (`Schedule.Service`). Uses a tiny 6-line silent WMI `guard.vbs` check every 5 minutes so the `--onefile` binary is never unpacked when already running. |
| **Custom Tray Icons, Themes &amp; Localization** | 4x supersampled anti-aliased icons (`halo` 50% opacity glow, `ring`, or `days` badge) with adjustable vertical offset (`-6` to `+6` px), polished **Dark / Light / Legacy** theme combinations (plus a hidden Windows 7 glass Easter Egg), and built-in **English / Ukrainian** localization (`auto` / `en` / `uk`). |
| **Modern Themes &amp; Hidden Easter Egg** | Polished Dark and Light themes, combinable Legacy Light/Dark checkboxes, Windows 11 rounded corners, and a hidden Windows 7 glass Easter Egg waiting to be discovered. |

## Architecture

```mermaid
flowchart LR
    Wake["Win32 WM_POWERBROADCAST\n(Power Resume Event)"] --> App["UptimeGuard Controller\n(Single-Instance + IPC)"]
    Guard["Task Scheduler\n(5-min silent guard.vbs)"] -.->|"Revives if stopped\n(0 bytes SSD wear)"| App
    App --> Tel["Native Telemetry\nGetTickCount64 | win32evtlog\npsapi.dll | Registry"]
    Tel --> Engine["Uptime &amp; Fatigue Engine\nFRESH -> SLEEPY -> REBOOT SOON -> CRITICAL"]
    Engine --> Tray["Tray Icon &amp; Dark Flyout\n(Halo / Ring / Days)"]
    Engine --> Toast["WinRT Toast Notifier\n(Quiet Hours &amp; Gaming Aware)"]
    App --> Sched["Reboot Scheduler\n(Delay / Time / Process Exit\n+ 60s Cancel Countdown)"]
    App --> Sess["Smart Session Manager\n(shutdown /g + Explorer\n+ Browsers + PSReadLine)"]
```

Zero third-party kernel drivers or heavy runtimes: all Windows integrations use native `ctypes`, `winreg`, and `pywin32`, with `Pillow`, `pystray`, and `psutil` as the only external Python dependencies.

## Understanding Kernel / UI Metrics

In the Flyout dashboard, the **Kernel / UI** row (`NP` | `DWM` | `Hnd`) colors each number with a **smooth continuous gradient** (green -> yellow/amber -> red) as it approaches its warning and critical thresholds, so you can spot slow memory/handle leaks long before Windows starts stuttering:

| Metric | What It Measures | Healthy (Green) | Warning (Yellow) | Critical (Red) | Why It Matters |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`NP`** | **Non-Paged Pool** (`psapi.GetPerformanceInfo`) | `<= ~990 MB` | `1800 MB` (default) | `>= ~2970 MB` | RAM locked permanently by kernel drivers (Wi-Fi, GPU, audio, USB) that can never be paged to disk. A steady climb across sleep cycles usually indicates a leaking driver that only a real restart clears. |
| **`DWM`** | **Desktop Window Manager** (`dwm.exe` RAM) | `<= ~660 MB` | `1200 MB` (default) | `>= ~2100 MB` | Compositor memory for all Windows 10/11 windows, animations, and GPU surfaces. High values after many sleeps lead to UI stutter, laggy window dragging, and dropped frames. |
| **`Hnd`** | **Explorer Handles** (`explorer.exe` handle count) | `<= ~11,600` | `20,000` (default) | `>= ~35,000` | Kernel handles held by the Windows shell (taskbar, file windows, tray). Runaway growth causes sluggish file dialogs, broken focus, or taskbar glitches. |

All warning thresholds (`warnNonPagedPoolMB`, `warnDwmRamMB`, `warnExplorerHandles`) are customizable in **Settings** or `config.json`, and the gradient automatically rescales to your thresholds.

## Quick Start

### Option 1: Standalone `.exe` (Recommended, No Python Required)

1. Download **`UptimeGuard.exe`** from [Releases](https://github.com/ParityLock/UptimeGuard/releases).
2. Double-click `UptimeGuard.exe` — it starts quietly in your system tray (double-clicking again wakes the running instance and opens the Flyout).
3. Left-click the tray icon -> **Settings** -> **Install Autostart + Watchdog** (no administrator rights needed).

### Option 2: Run from Source (Python 3.10+)

```powershell
git clone https://github.com/ParityLock/UptimeGuard.git
cd UptimeGuard
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Launch with live console logs
python main.py --debug
```

### CLI Flags

```powershell
python main.py --status      # Print live uptime, sleep counts, fatigue state & kernel metrics
python main.py --debug       # Run tray app with live console logging
python main.py --install     # Register Task Scheduler autostart & 5-min silent guard
python main.py --uninstall   # Remove Task Scheduler tasks and guard.vbs
```

### Build Standalone `.exe` Locally

```powershell
pip install pyinstaller
python build.py
```

The single-file executable is generated at `dist/UptimeGuard.exe` (~20 MB).

### SmartScreen &amp; Verifying Releases

- **Windows SmartScreen:** `UptimeGuard.exe` is an unsigned open-source PyInstaller binary, so SmartScreen may show *"Windows protected your PC"* on first launch. Click **More info -> Run anyway**, or run directly from readable source via Option 2.
- **Transparent CI Builds:** Every release binary is built automatically on GitHub-hosted Windows runners via [`.github/workflows/release.yml`](.github/workflows/release.yml) after passing the full unit test suite.

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

## License

Released under the [MIT License](LICENSE).
