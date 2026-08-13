import ctypes
import glob
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox
from tkinter.scrolledtext import ScrolledText

BG = "#1e1e1e"
PANEL = "#252526"
FG = "#e8e8e8"
MUTED = "#9d9d9d"
ACCENT = "#0f62fe"
GREEN = "#4ec94e"
YELLOW = "#ffcc00"
RED = "#ff5555"
BLUE = "#4fc1ff"

TASK_NAME = "PC_Cleaner_Startup"
SILENT_ITEMS = ["temp", "sys", "thumb", "upd", "prefetch", "recent", "crash", "bin", "dns"]
ITEMS_ORDER = ["temp", "sys", "bin", "web", "thumb", "upd", "prefetch", "recent", "crash", "dns", "old"]
PROTECTED_FILES = {
    "login data",
    "cookies",
    "history",
    "bookmarks",
    "web data",
    "sessions",
    "last session",
    "current session",
    "favorites",
}

ITEM_LABELS = {
    "temp": "Temporary files (TEMP)",
    "sys": "System TEMP (Windows\\Temp)",
    "bin": "Recycle Bin",
    "web": "Browser cache (Chrome / Edge / Firefox)",
    "thumb": "Thumbnail cache",
    "upd": "Windows Update cache",
    "prefetch": "Prefetch",
    "recent": "Recent files list",
    "crash": "Crash dumps / WER reports",
    "dns": "DNS cache (flush)",
    "old": "Old Windows (C:\\Windows.old)",
}

SHERB_NOCONFIRMATION = 0x0001
SHERB_NOPROGRESSUI = 0x0002
SHERB_NOSOUND = 0x0004


class ShQueryRbinInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulonglong),
        ("i64Size", ctypes.c_longlong),
        ("i64NumItems", ctypes.c_longlong),
    ]


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    try:
        script = None if getattr(sys, "frozen", False) else os.path.abspath(__file__)
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, script, None, 1
        )
        return result > 32
    except Exception:
        return False


def set_dark_titlebar(window):
    try:
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(value), ctypes.sizeof(value)
        )
    except Exception:
        pass


def set_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def fmt_size(num):
    if num < 1024:
        return f"{num:.0f} B"
    value = float(num)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024 or unit == "TB":
            return f"{value:.2f} {unit}"
    return f"{num:.0f} B"


def log_file_path():
    base = os.path.dirname(
        os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)
    )
    return os.path.join(base, "pc_cleaner_log.txt")


def write_log(text):
    try:
        with open(log_file_path(), "a", encoding="utf-8") as fh:
            fh.write(text + "\n\n")
    except OSError:
        pass


def get_user_temp():
    return os.environ.get("TEMP") or os.path.join(
        os.environ.get("USERPROFILE", ""), "AppData", "Local", "Temp"
    )


def get_system_temp():
    return os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "Temp")


def get_thumb_dir():
    return os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Explorer"
    )


def get_browser_cache_dirs():
    found = []
    local = os.environ.get("LOCALAPPDATA", "")
    for vendor in ("Google\\Chrome\\User Data", "Microsoft\\Edge\\User Data"):
        root = os.path.join(local, vendor)
        for pattern in ("*", "Profile*"):
            for sub in (
                glob.glob(os.path.join(root, pattern, "Cache"))
                + glob.glob(os.path.join(root, pattern, "Code Cache"))
                + glob.glob(os.path.join(root, pattern, "GPUCache"))
            ):
                if os.path.isdir(sub):
                    found.append(sub)
    appdata = os.environ.get("APPDATA", "")
    for profile in glob.glob(os.path.join(appdata, "Mozilla", "Firefox", "Profiles", "*")):
        cache = os.path.join(profile, "cache2")
        if os.path.isdir(cache):
            found.append(cache)
    return sorted(set(found))


def paths_for(key):
    if key == "temp":
        return [get_user_temp()]
    if key == "sys":
        return [get_system_temp()]
    if key == "upd":
        return [
            os.path.join(
                os.environ.get("SystemRoot", "C:\\Windows"),
                "SoftwareDistribution",
                "Download",
            )
        ]
    if key == "prefetch":
        return [os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "Prefetch")]
    if key == "recent":
        return [
            os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Recent")
        ]
    if key == "crash":
        return [
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "CrashDumps"),
            os.path.join(
                os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "WER"
            ),
        ]
    if key == "web":
        return get_browser_cache_dirs()
    if key == "old":
        return [os.path.join(os.environ.get("SystemDrive", "C:") + "\\", "Windows.old")]
    return []


def scan_path(path):
    total = 0
    count = 0
    for _root, _dirs, files in os.walk(path, onerror=lambda _e: None):
        for name in files:
            fp = os.path.join(_root, name)
            try:
                total += os.path.getsize(fp)
                count += 1
            except OSError:
                pass
    return total, count


def scan_thumb():
    total, count = 0, 0
    for fp in glob.glob(os.path.join(get_thumb_dir(), "thumbcache_*")):
        try:
            total += os.path.getsize(fp)
            count += 1
        except OSError:
            pass
    return total, count


def scan_item(key):
    if key == "bin":
        return get_recycle_info()
    if key == "thumb":
        return scan_thumb()
    if key == "dns":
        return 0, 0
    total_bytes, total_files = 0, 0
    for path in paths_for(key):
        if os.path.isdir(path):
            b, c = scan_path(path)
            total_bytes += b
            total_files += c
    return total_bytes, total_files


def get_recycle_info():
    try:
        info = ShQueryRbinInfo()
        info.cbSize = ctypes.sizeof(info)
        ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
        return int(info.i64Size), int(info.i64NumItems)
    except Exception:
        return 0, 0


def empty_recycle_bin():
    try:
        result = ctypes.windll.shell32.SHEmptyRecycleBinW(
            None,
            None,
            SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND,
        )
        return result == 0
    except Exception:
        return False


def flush_dns():
    try:
        result = subprocess.run(
            ["ipconfig", "/flushdns"], capture_output=True, timeout=30
        )
        return result.returncode == 0
    except Exception:
        return False


def delete_thumb(report):
    total, count = 0, 0
    for fp in glob.glob(os.path.join(get_thumb_dir(), "thumbcache_*")):
        try:
            total += os.path.getsize(fp)
            os.remove(fp)
            count += 1
        except OSError as err:
            report("skip", f"Busy, skipped: {os.path.basename(fp)}")
    return total, count


def delete_contents(path, report, max_skips=15):
    removed_bytes = 0
    removed_files = 0
    skipped = 0
    for root, dirs, files in os.walk(path, topdown=False, onerror=lambda _e: None):
        for name in files:
            if name.lower() in PROTECTED_FILES:
                continue
            fp = os.path.join(root, name)
            try:
                size = os.path.getsize(fp)
                os.remove(fp)
                removed_bytes += size
                removed_files += 1
            except OSError:
                skipped += 1
                if skipped <= max_skips:
                    report("skip", f"Not deleted (busy): {fp}")
        for name in dirs:
            try:
                os.rmdir(os.path.join(root, name))
            except OSError:
                pass
    if skipped > max_skips:
        report("skip", f"  … total {skipped} files skipped (in use or no permission).")
    return removed_bytes, removed_files


def delete_windows_old(report):
    target = os.path.join(os.environ.get("SystemDrive", "C:") + "\\", "Windows.old")
    if not os.path.isdir(target):
        return 0, 0
    size, count = scan_path(target)
    report("info", "  → Taking ownership (takeown)…")
    subprocess.run(
        ["takeown", "/F", target, "/R", "/D", "Y"],
        capture_output=True,
        timeout=1800,
    )
    report("info", "  → Granting permissions (icacls)…")
    subprocess.run(
        ["icacls", target, "/grant", "*S-1-5-32-544:F", "/T", "/C", "/Q"],
        capture_output=True,
        timeout=1800,
    )
    report("info", "  → Deleting (this takes a few minutes)…")
    subprocess.run(
        ["rd", "/S", "/Q", target],
        capture_output=True,
        timeout=3600,
    )
    if not os.path.isdir(target):
        return size, count
    report("warn", "  → Windows.old not fully deleted — try Disk Cleanup.")
    return 0, 0


def clean_item(key, report):
    if key == "bin":
        before_size, before_count = get_recycle_info()
        if empty_recycle_bin():
            return before_size, before_count
        return 0, 0
    if key == "thumb":
        return delete_thumb(report)
    if key == "old":
        return delete_windows_old(report)
    if key == "dns":
        return int(flush_dns()), 0
    total_bytes, total_files = 0, 0
    for path in paths_for(key):
        if os.path.isdir(path):
            b, f = delete_contents(path, report)
            total_bytes += b
            total_files += f
    return total_bytes, total_files


def disk_free():
    try:
        _total, _used, free = shutil.disk_usage(
            os.environ.get("SystemDrive", "C:") + "\\"
        )
        return free
    except Exception:
        return None


def browsers_running():
    running = []
    for name in ("chrome.exe", "msedge.exe", "firefox.exe"):
        try:
            out = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {name}"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if name.lower() in out.stdout.lower():
                running.append(name.replace(".exe", "").title())
        except Exception:
            pass
    return running


def build_clean_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --silent'
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    return f'"{pyw}" "{os.path.abspath(__file__)}" --silent'


def install_startup_task():
    try:
        command = f"schtasks /Create /TN {TASK_NAME} /TR \"{build_clean_command()}\" /SC ONLOGON /RL HIGHEST /IT /F"
        result = subprocess.run(command, shell=True, capture_output=True, text=True)
        return result.returncode == 0
    except Exception:
        return False


def remove_startup_task():
    try:
        command = f"schtasks /Delete /TN {TASK_NAME} /F"
        result = subprocess.run(command, shell=True, capture_output=True, text=True)
        return result.returncode == 0
    except Exception:
        return False


def task_exists():
    try:
        command = f"schtasks /Query /TN {TASK_NAME}"
        result = subprocess.run(command, shell=True, capture_output=True)
        return result.returncode == 0
    except Exception:
        return False


def run_silent():
    lines = []

    def report(_tag, text):
        lines.append(text)

    lines.append(
        f"PC Cleaner — automatic cleanup ({time.strftime('%d.%m.%Y %H:%M')})"
    )
    if not is_admin():
        lines.append("Warning: not running as administrator.")
    total_bytes, total_files = 0, 0
    for key in SILENT_ITEMS:
        lines.append(f"[CLEANING] {ITEM_LABELS[key]} …")
        if key == "dns":
            lines.append(
                "  → DNS cache flushed." if flush_dns() else "  → DNS: admin rights missing."
            )
            continue
        b, f = clean_item(key, report)
        total_bytes += b
        total_files += f
        lines.append(f"  → Cleaned: {fmt_size(b)}, {f} files")
    lines.append(
        f"=== TOTAL: {fmt_size(total_bytes)} of junk, {total_files} files ==="
    )
    write_log("\n".join(lines))


class PcCleanerApp:
    def __init__(self, root):
        self.root = root
        self.log_queue = queue.Queue()
        self.busy = False

        self.var_temp = tk.BooleanVar(value=True)
        self.var_sys = tk.BooleanVar(value=True)
        self.var_bin = tk.BooleanVar(value=True)
        self.var_web = tk.BooleanVar(value=False)
        self.var_thumb = tk.BooleanVar(value=True)
        self.var_upd = tk.BooleanVar(value=False)
        self.var_prefetch = tk.BooleanVar(value=False)
        self.var_recent = tk.BooleanVar(value=False)
        self.var_crash = tk.BooleanVar(value=False)
        self.var_dns = tk.BooleanVar(value=False)
        self.var_old = tk.BooleanVar(value=False)

        self._build_ui()
        self.refresh_admin_status()
        set_dark_titlebar(root)
        self.poll_queue()

    def _make_check(self, parent, text, var):
        return tk.Checkbutton(
            parent,
            text=text,
            variable=var,
            bg=PANEL,
            fg=FG,
            activebackground=PANEL,
            activeforeground=FG,
            selectcolor="#3a3a3a",
            font=("Segoe UI", 10),
            anchor="w",
            justify="left",
            wraplength=280,
        )

    def _build_ui(self):
        root = self.root
        root.configure(bg=BG)
        root.title("PC Cleaner")
        root.geometry("700x800")
        root.minsize(620, 720)

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=18, pady=(16, 4))
        tk.Label(
            header,
            text="PC Cleaner",
            font=("Segoe UI", 22, "bold"),
            bg=BG,
            fg=FG,
        ).pack(anchor="w")
        tk.Label(
            header,
            text="One click — less junk on your disk",
            font=("Segoe UI", 10),
            bg=BG,
            fg=MUTED,
        ).pack(anchor="w")

        admin_bar = tk.Frame(root, bg=BG)
        admin_bar.pack(fill="x", padx=18, pady=(8, 0))
        self.admin_label = tk.Label(
            admin_bar,
            text="",
            font=("Segoe UI", 10, "bold"),
            bg=BG,
            anchor="w",
            justify="left",
        )
        self.admin_label.pack(side="left", fill="x", expand=True)
        self.btn_admin = tk.Button(
            admin_bar,
            text="Run as administrator",
            command=self._relaunch,
            font=("Segoe UI", 9, "bold"),
            bg="#8a5a00",
            fg="#ffffff",
            activebackground="#a96e00",
            activeforeground="#ffffff",
            relief="flat",
            cursor="hand2",
        )

        options = tk.Frame(root, bg=PANEL)
        options.pack(fill="x", padx=18, pady=10)
        tk.Label(
            options,
            text="What should I clean?",
            font=("Segoe UI", 11, "bold"),
            bg=PANEL,
            fg=FG,
        ).pack(anchor="w", padx=14, pady=(12, 4))

        grid = tk.Frame(options, bg=PANEL)
        grid.pack(fill="x", padx=8, pady=(0, 4))
        grid.columnconfigure(0, weight=1, uniform="col")
        grid.columnconfigure(1, weight=1, uniform="col")

        checks = {
            "temp": (0, 0, self.var_temp),
            "sys": (1, 0, self.var_sys),
            "bin": (2, 0, self.var_bin),
            "web": (3, 0, self.var_web),
            "thumb": (4, 0, self.var_thumb),
            "upd": (0, 1, self.var_upd),
            "prefetch": (1, 1, self.var_prefetch),
            "recent": (2, 1, self.var_recent),
            "crash": (3, 1, self.var_crash),
            "dns": (4, 1, self.var_dns),
            "old": (5, 0, self.var_old),
        }
        for key, (row, col, var) in checks.items():
            self._make_check(grid, ITEM_LABELS[key], var).grid(
                row=row, column=col, sticky="w", padx=6, pady=2
            )

        tk.Label(
            options,
            text="(Browser cache is cleared without touching saved passwords or history)",
            font=("Segoe UI", 9),
            bg=PANEL,
            fg=MUTED,
            anchor="w",
        ).pack(fill="x", padx=38, pady=(0, 10))

        self.info_label = tk.Label(
            root,
            text="Run a scan to see how much junk is on your disk.",
            font=("Segoe UI", 10),
            bg=BG,
            fg=MUTED,
            anchor="w",
            justify="left",
            wraplength=660,
        )
        self.info_label.pack(fill="x", padx=18, pady=(2, 8))

        buttons = tk.Frame(root, bg=BG)
        buttons.pack(fill="x", padx=18, pady=(0, 8))
        self.btn_scan = tk.Button(
            buttons,
            text="Scan",
            command=self.start_scan,
            font=("Segoe UI", 10, "bold"),
            bg="#333333",
            fg=FG,
            activebackground="#444444",
            activeforeground=FG,
            relief="flat",
            padx=16,
            pady=8,
            cursor="hand2",
        )
        self.btn_scan.pack(side="left")
        self.btn_tips = tk.Button(
            buttons,
            text="Tips",
            command=self.show_tips,
            font=("Segoe UI", 10),
            bg="#333333",
            fg=FG,
            activebackground="#444444",
            activeforeground=FG,
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        )
        self.btn_tips.pack(side="left", padx=8)
        self.btn_log = tk.Button(
            buttons,
            text="Open log",
            command=self.open_log,
            font=("Segoe UI", 10),
            bg="#333333",
            fg=FG,
            activebackground="#444444",
            activeforeground=FG,
            relief="flat",
            padx=12,
            pady=8,
            cursor="hand2",
        )
        self.btn_log.pack(side="left")
        self.btn_clean = tk.Button(
            buttons,
            text="Clean now",
            command=self.start_clean,
            font=("Segoe UI", 12, "bold"),
            bg=ACCENT,
            fg="#ffffff",
            activebackground="#0050d8",
            activeforeground="#ffffff",
            relief="flat",
            padx=22,
            pady=8,
            cursor="hand2",
        )
        self.btn_clean.pack(side="right")

        tools = tk.Frame(root, bg=BG)
        tools.pack(fill="x", padx=18, pady=(0, 8))
        self.btn_sched = tk.Button(
            tools,
            text="",
            command=self.toggle_schedule,
            font=("Segoe UI", 9, "bold"),
            bg="#1f3d5c",
            fg="#ffffff",
            activebackground="#2a4f77",
            activeforeground="#ffffff",
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2",
        )
        self.btn_sched.pack(side="left")
        self.update_sched_button()

        log_frame = tk.Frame(root, bg=BG)
        log_frame.pack(fill="both", expand=True, padx=18, pady=(0, 6))
        self.log = ScrolledText(
            log_frame,
            bg="#111111",
            fg="#cccccc",
            insertbackground=FG,
            font=("Consolas", 9),
            relief="flat",
            state="disabled",
            wrap="word",
        )
        self.log.pack(fill="both", expand=True)
        self.log.tag_config("phase", foreground=BLUE)
        self.log.tag_config("ok", foreground=GREEN)
        self.log.tag_config("warn", foreground=YELLOW)
        self.log.tag_config("error", foreground=RED)
        self.log.tag_config("info", foreground="#cccccc")
        self.log.tag_config("skip", foreground=MUTED)

        tk.Label(
            root,
            text="Note: in-use files and protected data (passwords, history) are skipped — the app never crashes.",
            font=("Segoe UI", 9),
            bg=BG,
            fg=MUTED,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 12))

    def refresh_admin_status(self):
        if is_admin():
            self.admin_label.config(
                text="Status: Administrator — full access to all locations",
                fg=GREEN,
            )
            self.btn_admin.pack_forget()
        else:
            self.admin_label.config(
                text="Status: standard user — some system locations won't be available",
                fg=YELLOW,
            )
            self.btn_admin.pack(side="right")

    def _relaunch(self):
        if relaunch_as_admin():
            self.root.after(500, self.root.destroy)
        else:
            messagebox.showerror(
                "PC Cleaner",
                "Administrator confirmation failed.",
                parent=self.root,
            )

    def add_log(self, text, tag="info"):
        self.log.config(state="normal")
        self.log.insert("end", text + "\n", tag)
        self.log.see("end")
        self.log.config(state="disabled")

    def post(self, tag, text, _err=None):
        self.log_queue.put((tag, text))

    def poll_queue(self):
        try:
            while True:
                tag, text = self.log_queue.get_nowait()
                self.add_log(text, tag)
        except queue.Empty:
            pass
        self.root.after(100, self.poll_queue)

    def _set_busy(self, busy):
        state = "disabled" if busy else "normal"
        self.btn_scan.config(state=state)
        self.btn_clean.config(state=state)

    def _selected_items(self):
        vars_map = {
            "temp": self.var_temp,
            "sys": self.var_sys,
            "bin": self.var_bin,
            "web": self.var_web,
            "thumb": self.var_thumb,
            "upd": self.var_upd,
            "prefetch": self.var_prefetch,
            "recent": self.var_recent,
            "crash": self.var_crash,
            "dns": self.var_dns,
            "old": self.var_old,
        }
        return [k for k in ITEMS_ORDER if vars_map[k].get()]

    def start_scan(self):
        if self.busy:
            return
        self._set_busy(True)
        self.info_label.config(text="Scanning…", fg=MUTED)
        threading.Thread(target=self.scan_worker, daemon=True).start()

    def scan_worker(self):
        try:
            total_bytes = 0
            total_files = 0
            for key in self._selected_items():
                self.post("phase", f"[SCAN] {ITEM_LABELS[key]} …")
                size, count = scan_item(key)
                total_bytes += size
                total_files += count
                self.post("ok", f"  → {fmt_size(size)} / {count} files")
            free = disk_free()
            tail = f" — free disk space: {fmt_size(free)}" if free is not None else ""
            summary = (
                f"Found total: {fmt_size(total_bytes)} of junk, "
                f"{total_files} files.{tail}"
            )
            self.post("info", summary)
            self.root.after(
                0, lambda: self.info_label.config(text=summary, fg=GREEN)
            )
        except Exception as err:
            self.post("error", f"Error during scan: {err}")
        finally:
            self.root.after(0, lambda: self._set_busy(False))

    def start_clean(self):
        if self.busy:
            return
        selected = self._selected_items()
        if not selected:
            messagebox.showwarning(
                "PC Cleaner",
                "Select at least one item to clean.",
                parent=self.root,
            )
            return
        if not is_admin() and any(k in selected for k in ("sys", "upd", "prefetch", "old")):
            if not messagebox.askyesno(
                "PC Cleaner",
                "You are not running as administrator, so system locations "
                "(Windows\\Temp, Windows Update, Prefetch, Windows.old) "
                "won't be fully cleaned.\n\n"
                "Continue anyway?",
                parent=self.root,
            ):
                return
        if "old" in selected:
            if not messagebox.askyesno(
                "PC Cleaner",
                "WARNING: Deleting C:\\Windows.old permanently removes the "
                "ability to roll back to a previous Windows version.\n"
                "It usually frees 10–30 GB, but deletion takes a few minutes.\n\n"
                "Continue?",
                parent=self.root,
            ):
                return
        if "web" in selected:
            running = browsers_running()
            if running:
                if not messagebox.askyesno(
                    "PC Cleaner",
                    "A browser is open: " + ", ".join(running) + ".\n"
                    "The cache may not be fully cleared.\n\n"
                    "Close the browsers and retry, or continue anyway?",
                    parent=self.root,
                ):
                    return
        self._set_busy(True)
        self.info_label.config(text="Cleaning…", fg=MUTED)
        threading.Thread(
            target=self.clean_worker, args=(selected,), daemon=True
        ).start()

    def clean_worker(self, selected):
        total_bytes = 0
        total_files = 0
        free_before = disk_free()
        try:
            self.post("info", f"Starting cleanup — {time.strftime('%H:%M:%S')}")
            for key in selected:
                self.post("phase", f"[CLEANING] {ITEM_LABELS[key]} …")
                if key == "dns":
                    self.post(
                        "ok",
                        "  → DNS cache flushed."
                        if flush_dns()
                        else "  → DNS: admin rights missing.",
                    )
                    continue
                b, f = clean_item(key, self.post)
                total_bytes += b
                total_files += f
                self.post("ok", f"  → Cleaned: {fmt_size(b)}, {f} files")
            free_after = disk_free()
            summary = (
                f"Cleaned total {fmt_size(total_bytes)} of junk, "
                f"removed {total_files} files."
            )
            if free_before is not None and free_after is not None and free_after > free_before:
                summary += f" Freed {fmt_size(free_after - free_before)}."
            elif free_after is not None:
                summary += f" Free disk space: {fmt_size(free_after)}."
            self.post("info", "")
            self.post("ok", "=== SUMMARY ===")
            self.post("ok", summary)
            self.root.after(
                0, lambda: self.info_label.config(text=summary, fg=GREEN)
            )
        except Exception as err:
            self.post("error", f"Error during cleanup: {err}")
        finally:
            self.root.after(0, lambda: self._set_busy(False))
            self.root.after(0, self.save_clean_log)

    def save_clean_log(self):
        try:
            content = self.log.get("1.0", "end-1c")
        except Exception:
            return
        if content.strip():
            write_log(
                f"--- Cleanup {time.strftime('%d.%m.%Y %H:%M')} ---\n{content}"
            )

    def open_log(self):
        path = log_file_path()
        if os.path.exists(path):
            os.startfile(path)
        else:
            messagebox.showinfo("PC Cleaner", "No log file yet.", parent=self.root)

    def update_sched_button(self):
        if task_exists():
            self.btn_sched.config(text="Remove automatic cleanup at startup")
        else:
            self.btn_sched.config(text="Schedule automatic cleanup at startup")

    def toggle_schedule(self):
        if task_exists():
            if remove_startup_task():
                messagebox.showinfo(
                    "PC Cleaner",
                    "Automatic cleanup is disabled.",
                    parent=self.root,
                )
                self.update_sched_button()
            else:
                messagebox.showerror(
                    "PC Cleaner",
                    "Could not remove the scheduled task.",
                    parent=self.root,
                )
            return
        if not is_admin():
            ok = messagebox.askyesno(
                "PC Cleaner",
                "Admin rights are required to schedule.\n"
                "The app will restart as administrator — continue?",
                parent=self.root,
            )
            if not ok:
                return
            if relaunch_as_admin():
                self.root.after(500, self.root.destroy)
            else:
                messagebox.showerror(
                    "PC Cleaner",
                    "Administrator confirmation failed.",
                    parent=self.root,
                )
            return
        if install_startup_task():
            messagebox.showinfo(
                "PC Cleaner",
                "Automatic cleanup is scheduled — it runs at every Windows logon.",
                parent=self.root,
            )
            self.update_sched_button()
        else:
            messagebox.showerror(
                "PC Cleaner",
                "Could not schedule the task.",
                parent=self.root,
            )

    def show_tips(self):
        tips = (
            "Tips for speeding up a 'clogged' computer:\n\n"
            "1. Close browsers and games before cleaning — more files will be freed.\n"
            "2. Run the app AS ADMINISTRATOR (right-click → Run as administrator).\n"
            "3. Task Manager → Startup apps: disable programs you don't need at startup.\n"
            "4. Uninstall unused programs: Settings → Apps → Installed apps.\n"
            "5. Keep Windows updated: Settings → Windows Update.\n"
            "6. Clean once a week — TEMP and cache fill up fast again.\n"
            "7. If the disk is over 90% full, move large files to another disk.\n"
            "8. Turn on automatic cleanup at startup with the button below.\n"
            "9. Restart your computer occasionally — it clears system processes and memory."
        )
        messagebox.showinfo("PC Cleaner — Tips", tips, parent=self.root)


def main():
    if "--silent" in sys.argv:
        run_silent()
        return
    set_dpi_awareness()
    root = tk.Tk()
    PcCleanerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
