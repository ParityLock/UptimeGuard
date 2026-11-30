# UptimeGuard

Lightweight Windows tray utility & watchdog that tracks **real OS uptime** (immune to Windows Fast Startup), counts **Sleep / Hibernate** cycles, detects **system fatigue ("sleepiness")** directly from Windows Event Log and kernel metrics, and offers **Smart Session Save & Restore** before rebooting.

Built in clean, readable Python so anyone can inspect, tweak, or run it from source — and packaged as a single standalone `UptimeGuard.exe` for one-click use.

## Features

- **Real Uptime Tracking:** Uses `GetTickCount64` (catches Windows Fast Startup when normal "Shut down" doesn't actually reset the kernel).
- **Event-Driven Sleep & Fatigue Detector (Zero Polling Spam):**
  - Hooks native Win32 `WM_POWERBROADCAST` (`Resume`) to scan immediately after wake-up, plus a lightweight check every 10 minutes.
  - Counts **Modern Standby / Sleep** (`Event ID 506` & `42/S3`) and **Hibernate** (`Event ID 42/S4`) since last real boot.
  - Detects early "sleepiness" signs before hitting hard hour limits:
    - Accumulated sleep/hibernate cycles
    - Display driver resets (`Display` Event ID `4101`)
    - `dwm.exe` / `explorer.exe` crashes (`Application Error` ID `1000`)
    - `Kernel-PnP` driver errors (`Event ID 219`)
    - Windows Update pending reboot flags (`RebootPending` / `RebootRequired`)
    - High `NonPagedPool` (via `psapi.GetPerformanceInfo`), `dwm.exe` RAM, or `explorer.exe` handle leaks
- **Instant Escalation Alerts + Quiet Mode:**
  - Immediate Windows Toast notification when system status escalates (`FRESH` -> `SLEEPY` -> `REBOOT SOON` -> `CRITICAL`).
  - Quiet Hours & automatic suppression during fullscreen games (`SHQueryUserNotificationState`).
- **Dark Windows 11 Tray Flyout Dashboard:** Left-click the tray icon for a dark flyout card showing uptime, sleeps, fatigue state, kernel metrics, and streak records (`stats.json`).
- **Smart Session Save & Restore:**
  - Dark GUI checklist before rebooting: pick which browsers, open Explorer folders, PowerShell/Terminal windows (with recent `PSReadLine` commands copied to clipboard), and GUI apps to reopen after a clean `shutdown /g` restart.
- **Reboot Scheduler with 60s Cancel Warning:** Schedule a Smart or Clean reboot after N minutes, at `HH:MM`, or after a specific process exits — always preceded by a prominent 60-second countdown dialog with **Cancel** and **+15 min** buttons.
- **Self-Healing Watchdog:** One-click Task Scheduler Autostart + 5-minute Guard right from Settings (no admin required).
- **Customizable Tray Icon & Localization:** 3 crisp anti-aliased icon styles (`halo`, `ring`, `days`), vertical offset slider, and automatic **EN / UA** localization.

## Quick Start

### Option 1: Standalone `.exe` (No Python required)
1. Download `UptimeGuard.exe` from [Releases](../../releases).
2. Double-click `UptimeGuard.exe` — it appears in your system tray.
3. Left-click the tray icon -> **Settings** -> **Install Autostart + Watchdog**.

### Option 2: Run from Source (Python 3.10+)
```bash
git clone https://github.com/ParityLock/UptimeGuard.git
cd UptimeGuard
pip install -r requirements.txt
python main.py --debug
```

### CLI Flags
```bash
python main.py --status      # Print live uptime, sleep counts, and kernel telemetry
python main.py --debug       # Run with live console logging
python main.py --install     # Register Task Scheduler autostart & 5-min guard
python main.py --uninstall   # Remove Task Scheduler tasks
```

## Build Standalone `.exe` Locally
```bash
pip install pyinstaller
python build.py
```
The single-file executable will be created at `dist/UptimeGuard.exe`.

## License
MIT License — see [LICENSE](LICENSE).
