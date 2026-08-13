# PC Cleaner (Windows)

A small Windows utility that finds and removes junk from your disk with
one click — while always protecting your passwords, history and any files
that are currently in use.

- **Scan** first to see how much junk is on your disk
- Pick what to clean, then hit **Clean now**
- Optional **automatic cleanup at startup** (Windows Task Scheduler)
- `--silent` mode for scheduled runs (writes a log, no window)

## What it cleans

| Item | Description |
| --- | --- |
| Temporary files | User `%TEMP%` folder |
| System TEMP | `C:\Windows\Temp` |
| Recycle Bin | Empties the recycle bin |
| Browser cache | Chrome / Edge / Firefox cache folders |
| Thumbnail cache | Explorer `thumbcache_*` files |
| Windows Update cache | `SoftwareDistribution\Download` |
| Prefetch | `C:\Windows\Prefetch` |
| Recent files | `%APPDATA%\Microsoft\Windows\Recent` |
| Crash dumps / WER | `CrashDumps` and WER reports |
| DNS cache | `ipconfig /flushdns` |
| Old Windows | `C:\Windows.old` (admin + takeown/icacls) |

> **Safety first:** browser login data, cookies and history are always
> skipped. Files that are in use or locked are skipped too — the app never
> deletes what it cannot safely remove.

## Requirements

- Windows 10 / 11
- Python 3.9+ (only the standard library — tkinter is bundled with
  the official Windows Python installer)

## Run

```bat
python pc_cleaner.py
```

## Build a standalone .exe

```bat
pip install pyinstaller
pyinstaller PC_Cleaner.spec
```

The result is `dist\PC_Cleaner.exe` — copy it anywhere and run it.
The app requests administrator rights on launch (`uac_admin=True` in the spec).

> **Note:** because it is built with PyInstaller and runs without a
> digital signature, some antivirus products may show a false positive.
> This is expected for unsigned tools; the source is fully open here.

## Automatic cleanup at startup

Click **Schedule automatic cleanup at startup** (admin required). The app
registers a Task Scheduler task named `PC_Cleaner_Startup` that runs the
cleaner in silent mode at every Windows logon. The log is written to
`pc_cleaner_log.txt` next to the exe.
