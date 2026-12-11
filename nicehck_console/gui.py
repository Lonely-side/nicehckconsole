# -*- coding: utf-8 -*-
"""原道 OriG in 电脑控制台 - tkinter 图形界面。"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Dict, List, Optional, Tuple

from . import protocol as P
from .device import DeviceError, NicehckDevice
from .discovery import find_origin_devices, find_rfcomm_channel, list_paired_devices
from .settings import load_settings, save_settings
from .tray import TrayIcon
from . import autostart, elevation

APP_TITLE = "原道 OriG in · 电脑控制台"
FONT = "Microsoft YaHei UI"
MONO = "Consolas"

LIGHT = {
    "bg": "#f3f4f6",
    "card": "#ffffff",
    "card_alt": "#fafafa",
    "text": "#1f2328",
    "muted": "#6b7280",
    "border": "#e2e5e9",
    "accent": "#c0392b",
    "accent_dark": "#96281b",
    "green": "#1f9d55",
    "input_bg": "#ffffff",
    "log_bg": "#14171a",
    "log_fg": "#d7dce2",
    "hover": "#f0e6e4",
    "selected_bg": "#000000",
    "selected_fg": "#ffffff",
    "selected_border": "#000000",
    "notice_bg": "#fff4e5",
    "notice_fg": "#8a5a00",
    "trough": "#eceef1",
}

DARK = {
    "bg": "#14161a",
    "card": "#1f2329",
    "card_alt": "#262b32",
    "text": "#e8eaed",
    "muted": "#9aa0a6",
    "border": "#343a43",
    "accent": "#e05a4e",
    "accent_dark": "#c0392b",
    "green": "#34c77b",
    "input_bg": "#2a2f37",
    "log_bg": "#0d0f12",
    "log_fg": "#d7dce2",
    "hover": "#30363f",
    "selected_bg": "#000000",
    "selected_fg": "#ffffff",
    "selected_border": "#e05a4e",
    "notice_bg": "#3a2e1c",
    "notice_fg": "#f0c36d",
    "trough": "#2a2f37",
}

THEME_LABELS = {"system": "跟随系统", "light": "浅色", "dark": "深色"}
THEME_VALUES = {v: k for k, v in THEME_LABELS.items()}


def asset_dir() -> str:
    """源码运行与 PyInstaller 单文件/目录运行都能找到 assets。"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidate = os.path.join(base, "nicehck_console", "assets")
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(os.path.dirname(__file__), "assets")


def detect_system_dark() -> bool:
    """读取 Windows 个性化设置，判断当前是否为深色模式。"""
    try:
        import winreg
        key = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            try:
                value, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            except OSError:
                value, _ = winreg.QueryValueEx(k, "SystemUsesLightTheme")
            return int(value) == 0
    except Exception:
        return False


def resolve_dark(pref: str) -> bool:
    if pref == "dark":
        return True
    if pref == "light":
        return False
    return detect_system_dark()


class ScrollableFrame(ttk.Frame):
    """带竖直滚动条的容器，内容放进 .inner。"""

    def __init__(self, parent, palette):
        super().__init__(parent)
        self.palette = palette
        self.canvas = tk.Canvas(self, bg=palette["bg"], highlightthickness=0, borderwidth=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, padding=12)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vsb.pack(side="right", fill="y")
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def apply_palette(self, palette):
        self.palette = palette
        self.canvas.configure(bg=palette["bg"])

    def _on_inner(self, event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)

    def _bind_wheel(self, event=None):
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self, event=None):
        self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event):
        if self.canvas.winfo_exists():
            self.canvas.yview_scroll(int(-event.delta / 120), "units")


class OptionButton(tk.Button):
    """自绘选项按钮：选中时整块填黑，不使用单选圆点或叉号。"""

    def __init__(self, parent, palette, command, **kw):
        self.palette = palette
        self._selected = False
        options = dict(relief="flat", bd=0, highlightthickness=1, takefocus=0,
                       cursor="hand2", font=(FONT, 9))
        options.update(kw)
        super().__init__(parent, command=command, **options)
        self.set_selected(False)

    def set_selected(self, selected: bool):
        self._selected = bool(selected)
        p = self.palette
        if self._selected:
            bg, fg = p["selected_bg"], p["selected_fg"]
            active_bg, active_fg = p["selected_bg"], p["selected_fg"]
            border = p["selected_border"]
        else:
            bg, fg = p["card_alt"], p["text"]
            active_bg, active_fg = p["hover"], p["text"]
            border = p["border"]
        self.configure(bg=bg, fg=fg, activebackground=active_bg,
                       activeforeground=active_fg,
                       highlightbackground=border, highlightcolor=border)

    def apply_palette(self, palette):
        self.palette = palette
        self.set_selected(self._selected)


class ToggleOption(OptionButton):
    """开关型选项按钮：选中整块填黑，不使用勾选框或叉号。"""

    def __init__(self, parent, palette, variable, on_change=None, **kw):
        self.variable = variable
        self.on_change = on_change
        super().__init__(parent, palette, command=self._toggle, **kw)
        self.set_selected(bool(variable.get()))

    def _toggle(self):
        self.variable.set(not bool(self.variable.get()))
        self.set_selected(bool(self.variable.get()))
        if self.on_change is not None:
            self.on_change()

    def sync(self):
        self.set_selected(bool(self.variable.get()))


class CloseDialog(tk.Toplevel):
    """关闭窗口时的选择框：最小化到托盘 / 退出 / 取消，可记住选择。"""

    def __init__(self, parent, palette, offer_tray: bool = True):
        super().__init__(parent)
        self.palette = palette
        self.result = None
        self.remember = False
        self.title("关闭 NiceHCK Console")
        self.configure(bg=palette["bg"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        body = ttk.Frame(self, padding=20)
        body.pack(fill="both", expand=True)
        if offer_tray:
            text = "关闭窗口时要最小化到系统托盘，还是退出程序？"
        else:
            text = "系统托盘当前不可用，只能退出程序。"
        ttk.Label(body, text=text, style="TLabel", wraplength=360,
                  justify="left").pack(anchor="w", pady=(0, 14))

        if offer_tray:
            ttk.Button(body, text="最小化到系统托盘", style="Accent.TButton",
                       command=lambda: self._done("tray")).pack(fill="x", pady=(0, 8))
        ttk.Button(body, text="退出程序", command=lambda: self._done("exit")).pack(
            fill="x", pady=(0, 8))
        ttk.Button(body, text="取消", command=self._cancel).pack(fill="x")

        self.remember_var = tk.BooleanVar(value=False)
        remember = ToggleOption(body, palette, self.remember_var,
                                text="记住我的选择（下次不再询问）",
                                anchor="w", justify="left", padx=10, pady=4)
        remember.pack(fill="x", pady=(14, 0))

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda e: self._cancel())
        self.update_idletasks()
        self._center(parent)
        self.focus_force()
        self.wait_window(self)

    def _center(self, parent):
        try:
            pw, ph = parent.winfo_width(), parent.winfo_height()
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            w, h = self.winfo_width(), self.winfo_height()
            x = px + max(0, (pw - w) // 2)
            y = py + max(0, (ph - h) // 2)
            self.geometry("+%d+%d" % (x, y))
        except Exception:
            pass

    def _done(self, result: str):
        self.result = result
        self.remember = bool(self.remember_var.get())
        self.destroy()

    def _cancel(self):
        self.result = None
        self.remember = False
        self.destroy()


class App(tk.Tk):
    def __init__(self, auto_connect: bool = True, start_minimized: bool = False):
        super().__init__()
        self.auto_connect = auto_connect
        self.start_minimized = start_minimized
        self.admin = elevation.is_admin()
        self.settings = load_settings()
        close_action = str(self.settings.get("close_action", "ask"))
        self.close_action = close_action if close_action in ("ask", "tray", "exit") else "ask"
        self.theme_pref = self.settings.get("theme", "system")
        if self.theme_pref not in THEME_LABELS:
            self.theme_pref = "system"
        self.dark = resolve_dark(self.theme_pref)
        self.palette = DARK if self.dark else LIGHT

        self.title(APP_TITLE)
        self.minsize(1000, 680)
        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(1280, max(1000, sw - 80))
        h = min(860, max(680, sh - 110))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 20)
        self.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.configure(bg=self.palette["bg"])
        self.device: Optional[NicehckDevice] = None
        self._suspend = False
        self._verbose = tk.BooleanVar(value=False)
        self._finding = False
        self._find_after = None
        self._last_battery_read = 0.0
        self._tone_after = None
        self._queue: "queue.Queue" = queue.Queue()
        self._connect_token = 0
        self._connect_silent = False
        self._notice_var = tk.StringVar(value="")
        self._last_system_dark = detect_system_dark()
        self._toggle_buttons = []
        self.tray = None
        self._tray_ok = False
        self._tray_update_after = None
        self._pre_hide_state = "normal"
        self._close_buttons = {}
        self._quitting = False
        self._close_dialog_open = False

        self._vars: Dict[str, tk.Variable] = {}
        self._init_vars()
        self._style()
        self._build_ui()
        self._load_devices()
        self._autostart_mode = autostart.mode()
        self._vars["startup"].set(self._autostart_mode is not None)
        try:
            if self._autostart_mode == "run":
                autostart.set_run_key(True, bool(self._vars["minimize_tray"].get()))
        except Exception:
            pass
        self._sync_toggle_buttons()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Unmap>", self._on_unmap)
        try:
            tray_dir = os.path.join(asset_dir(), "tray")
            self.tray = TrayIcon(tray_dir)
            self._tray_ok = self.tray.start()
        except Exception as e:
            self._tray_ok = False
            self._log("托盘初始化失败：%s" % e)
        if not self._tray_ok:
            self._log("系统托盘不可用（可能以低权限运行），最小化到托盘功能会被禁用。")
            self._vars["minimize_tray"].set(False)
            self._sync_toggle_buttons()
        self._refresh_admin_ui()
        self._refresh_autostart_status()
        self.after(150, self._drain_tray_actions)
        self.after(300, self._update_tray)
        if self.start_minimized and self._tray_ok:
            self.after(650, self._hide_to_tray)
        self.after(50, self._drain_queue)
        self.after(500, self._tick)
        self.after(2500, self._poll_theme)
        self.after(200, lambda: self._set_titlebar_dark(self.dark))
        if self.auto_connect:
            self.after(550, self._startup_auto)

    # ------------------------------------------------------------------
    # 变量与样式
    # ------------------------------------------------------------------
    def _init_vars(self):
        v = self._vars
        v["address"] = tk.StringVar(value="")
        v["channel"] = tk.StringVar(value="12")
        v["device_choice"] = tk.StringVar(value="")
        v["status"] = tk.StringVar(value="未连接")
        v["theme"] = tk.StringVar(value=THEME_LABELS.get(self.theme_pref, "跟随系统"))
        v["protocol"] = tk.StringVar(value="—")
        v["firmware"] = tk.StringVar(value="—")
        v["device_id"] = tk.StringVar(value="—")
        v["serial"] = tk.StringVar(value="—")
        v["codec_now"] = tk.StringVar(value="—")
        v["eq_now"] = tk.StringVar(value="—")
        v["game_text"] = tk.StringVar(value="—")
        v["latency_text"] = tk.StringVar(value="—")
        v["dual_text"] = tk.StringVar(value="—")
        v["in_ear_text"] = tk.StringVar(value="—")
        v["wind_text"] = tk.StringVar(value="—")
        v["tone"] = tk.IntVar(value=0)
        v["tone_text"] = tk.StringVar(value="—")
        v["noise"] = tk.IntVar(value=0)
        v["codec"] = tk.StringVar(value="")
        v["eq_preset"] = tk.StringVar(value="")
        v["dual"] = tk.BooleanVar(value=False)
        v["latency"] = tk.BooleanVar(value=False)
        v["game"] = tk.BooleanVar(value=False)
        v["in_ear"] = tk.BooleanVar(value=False)
        v["wind"] = tk.BooleanVar(value=False)
        v["find"] = tk.BooleanVar(value=False)
        v["startup"] = tk.BooleanVar(value=False)
        v["minimize_tray"] = tk.BooleanVar(value=bool(self.settings.get("minimize_to_tray", True)))
        v["autostart_status"] = tk.StringVar(value="未开启")
        v["admin_status"] = tk.StringVar(value="")
        for i in range(3):
            v["bat_%d" % i] = tk.IntVar(value=0)
            v["bat_text_%d" % i] = tk.StringVar(value="—")
        self._touch_vars: Dict[Tuple[int, int], tk.StringVar] = {}
        for side in (1, 2):
            for gesture in (1, 2, 3, 5):
                self._touch_vars[(side, gesture)] = tk.StringVar(value="无操作")
        self._anc_cycle_vars = {m: tk.BooleanVar(value=False) for m, _ in P.ANC_CYCLE_MODES}

    def _style(self):
        p = self.palette
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(".", font=(FONT, 10), background=p["bg"], foreground=p["text"])
        style.configure("TFrame", background=p["bg"])
        style.configure("Card.TFrame", background=p["card"])
        style.configure("TLabel", background=p["bg"], foreground=p["text"])
        style.configure("Card.TLabel", background=p["card"], foreground=p["text"])
        style.configure("Muted.TLabel", background=p["bg"], foreground=p["muted"])
        style.configure("CardMuted.TLabel", background=p["card"], foreground=p["muted"])
        style.configure("Title.TLabel", font=(FONT, 20, "bold"), background=p["bg"], foreground=p["text"])
        style.configure("Sub.TLabel", font=(FONT, 10), background=p["bg"], foreground=p["muted"])
        style.configure("About.TLabel", font=(FONT, 16, "bold"), background=p["bg"], foreground=p["text"])
        style.configure("CardTitle.TLabel", font=(FONT, 12, "bold"), background=p["card"], foreground=p["text"])
        style.configure("Big.TLabel", font=(FONT, 18, "bold"), background=p["card"], foreground=p["text"])
        style.configure("Notice.TLabel", background=p["notice_bg"], foreground=p["notice_fg"],
                        padding=(10, 6))
        style.configure("TButton", padding=(12, 6), background=p["card_alt"],
                        foreground=p["text"], bordercolor=p["border"])
        style.map("TButton",
                  background=[("active", p["hover"]), ("disabled", p["card"])],
                  foreground=[("disabled", p["muted"])])
        style.configure("Accent.TButton", background=p["accent"], foreground="white",
                        padding=(14, 7), borderwidth=0)
        style.map("Accent.TButton",
                  background=[("active", p["accent_dark"]), ("disabled", "#d9a7a1")],
                  foreground=[("disabled", "#f5f5f5")])
        style.configure("TNotebook", background=p["bg"], borderwidth=0)
        style.configure("TNotebook.Tab", padding=(18, 9), font=(FONT, 10),
                        background=p["bg"], foreground=p["muted"])
        style.map("TNotebook.Tab",
                  background=[("selected", p["card"])],
                  foreground=[("selected", p["accent"])])
        style.configure("TLabelframe", background=p["card"], bordercolor=p["border"])
        style.configure("TLabelframe.Label", background=p["card"], foreground=p["text"],
                        font=(FONT, 10, "bold"))
        style.configure("TCheckbutton", background=p["card"], foreground=p["text"])
        style.map("TCheckbutton", background=[("active", p["card"])])
        style.configure("TRadiobutton", background=p["card"], foreground=p["text"])
        style.configure("Horizontal.TProgressbar", background=p["accent"], troughcolor=p["trough"])
        style.configure("TEntry", fieldbackground=p["input_bg"], foreground=p["text"],
                        insertcolor=p["text"], bordercolor=p["border"])
        style.configure("TCombobox", fieldbackground=p["input_bg"], foreground=p["text"],
                        background=p["card_alt"], arrowcolor=p["text"], bordercolor=p["border"])
        style.map("TCombobox",
                  fieldbackground=[("readonly", p["input_bg"])],
                  foreground=[("readonly", p["text"])])
        style.configure("TSpinbox", fieldbackground=p["input_bg"], foreground=p["text"],
                        arrowcolor=p["text"], bordercolor=p["border"])
        style.configure("TScale", background=p["card"], troughcolor=p["trough"])
        style.configure("Treeview", background=p["input_bg"], fieldbackground=p["input_bg"],
                        foreground=p["text"], bordercolor=p["border"])
        style.configure("Treeview.Heading", background=p["card_alt"], foreground=p["text"])
        style.map("Treeview", background=[("selected", p["accent"])],
                  foreground=[("selected", "white")])
        style.configure("Vertical.TScrollbar", background=p["card_alt"], troughcolor=p["bg"],
                        arrowcolor=p["text"], bordercolor=p["bg"])
        self.option_add("*TCombobox*Listbox.background", p["input_bg"])
        self.option_add("*TCombobox*Listbox.foreground", p["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", p["accent"])
        self.option_add("*TCombobox*Listbox.selectForeground", "white")

    # ------------------------------------------------------------------
    # UI 搭建
    # ------------------------------------------------------------------
    def _build_ui(self):
        header = ttk.Frame(self, padding=(18, 14, 18, 4))
        header.pack(fill="x")
        ttk.Label(header, text="原道 OriG in", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="  蓝牙耳机电脑控制台", style="Sub.TLabel").pack(side="left", pady=(8, 0))

        self.status_pill = tk.Label(header, textvariable=self._vars["status"],
                                    bg=self.palette["muted"],
                                    fg="white", font=(FONT, 9, "bold"), padx=12, pady=4)
        self.status_pill.pack(side="right", pady=(4, 0))
        self.codec_pill = tk.Label(header, text="编码 —", bg=self.palette["card_alt"],
                                   fg=self.palette["text"], font=(FONT, 9, "bold"),
                                   padx=10, pady=4)
        self.codec_pill.pack(side="right", padx=(0, 8), pady=(4, 0))
        ttk.Button(header, text="断开", command=self._disconnect).pack(side="right", padx=(6, 10), pady=(2, 0))
        self.btn_refresh = ttk.Button(header, text="刷新状态", command=self._refresh_all)
        self.btn_refresh.pack(side="right", padx=6, pady=(2, 0))
        self.theme_combo = ttk.Combobox(header, textvariable=self._vars["theme"],
                                        values=list(THEME_LABELS.values()),
                                        state="readonly", width=9)
        self.theme_combo.pack(side="right", pady=(2, 0))
        self.theme_combo.bind("<<ComboboxSelected>>", self._on_theme_selected)
        ttk.Label(header, text="外观").pack(side="right", padx=(14, 4))

        bar = ttk.Frame(self, padding=(18, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text="已配对设备").pack(side="left")
        self.dev_combo = ttk.Combobox(bar, textvariable=self._vars["device_choice"],
                                      state="readonly", width=34)
        self.dev_combo.pack(side="left", padx=(6, 12))
        self.dev_combo.bind("<<ComboboxSelected>>", self._on_device_selected)
        ttk.Label(bar, text="地址").pack(side="left")
        ttk.Entry(bar, textvariable=self._vars["address"], width=19).pack(side="left", padx=(6, 12))
        ttk.Label(bar, text="通道").pack(side="left")
        ttk.Spinbox(bar, from_=1, to=30, width=5, textvariable=self._vars["channel"]).pack(side="left", padx=(6, 12))
        self.btn_connect = ttk.Button(bar, text="连接耳机", style="Accent.TButton", command=self._connect)
        self.btn_connect.pack(side="left", padx=(4, 0))
        ttk.Button(bar, text="重新扫描", command=self._load_devices).pack(side="left", padx=8)

        style_note = ttk.Label(self, text="提示：先在 Windows「设置 → 蓝牙和其他设备」中配对耳机；连接后会自动读取全部状态。",
                               style="Muted.TLabel", padding=(18, 0, 18, 6))
        style_note.pack(fill="x")
        self.notice_holder = ttk.Frame(self, height=0)
        self.notice_holder.pack(fill="x")
        self.notice_holder.pack_propagate(False)
        self.notice_label = ttk.Label(self.notice_holder, textvariable=self._notice_var,
                                      style="Notice.TLabel", anchor="w")

        self.nb = ttk.Notebook(self)
        self.tab_overview = ScrollableFrame(self.nb, self.palette)
        self.tab_anc = ScrollableFrame(self.nb, self.palette)
        self.tab_sound = ScrollableFrame(self.nb, self.palette)
        self.tab_touch = ScrollableFrame(self.nb, self.palette)
        self.tab_adv = ScrollableFrame(self.nb, self.palette)
        self.tab_about = ScrollableFrame(self.nb, self.palette)
        self.nb.add(self.tab_overview, text="概览")
        self.nb.add(self.tab_anc, text="降噪")
        self.nb.add(self.tab_sound, text="音效")
        self.nb.add(self.tab_touch, text="触控")
        self.nb.add(self.tab_adv, text="高级")
        self.nb.add(self.tab_about, text="关于")

        self._build_overview()
        self._build_anc()
        self._build_sound()
        self._build_touch()
        self._build_adv()
        self._build_about()
        self._build_log()
        self.nb.pack(fill="both", expand=True, padx=14, pady=(0, 8))

    def _card(self, parent, title: str, **kw) -> ttk.LabelFrame:
        return ttk.LabelFrame(parent, text=title, padding=9, **kw)

    def _make_toggle(self, parent, text, variable, on_change=None, **kw) -> ToggleOption:
        btn = ToggleOption(parent, self.palette, variable, on_change,
                           text=text, anchor="w", justify="left", padx=12, pady=5, **kw)
        self._toggle_buttons.append(btn)
        return btn

    def _sync_toggle_buttons(self):
        for btn in getattr(self, "_toggle_buttons", []):
            btn.sync()

    def _build_overview(self):
        tab = self.tab_overview.inner
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=1)

        bat = self._card(tab, "电量")
        bat.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        names = ["左耳", "右耳", "充电盒"]
        self._bat_bars = []
        for i, name in enumerate(names):
            row = ttk.Frame(bat, style="Card.TFrame")
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=name, width=6, style="Card.TLabel").pack(side="left")
            bar = ttk.Progressbar(row, maximum=100, length=260)
            bar.pack(side="left", padx=8)
            self._bat_bars.append(bar)
            ttk.Label(row, textvariable=self._vars["bat_text_%d" % i], width=6,
                      style="Card.TLabel").pack(side="left")

        info = self._card(tab, "设备信息")
        info.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=(0, 8))
        rows = [("固件版本", "firmware"), ("协议版本", "protocol"),
                ("设备 ID", "device_id"), ("序列号", "serial")]
        for i, (label, key) in enumerate(rows):
            ttk.Label(info, text=label, style="CardMuted.TLabel", width=10).grid(row=i, column=0, sticky="w", pady=3)
            ttk.Label(info, textvariable=self._vars[key], style="Card.TLabel").grid(row=i, column=1, sticky="w", pady=3)

        quick = self._card(tab, "快速降噪")
        quick.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(0, 8))
        modes = [(P.NoiseMode.OFF, "关闭", "不处理环境声"),
                 (P.NoiseMode.TRANSPARENCY, "通透", "放大外界声音"),
                 (P.NoiseMode.ANC, "降噪", "标准主动降噪"),
                 (P.NoiseMode.DEEP_ANC, "深度降噪", "更强降噪"),
                 (P.NoiseMode.WIND_ANC, "抗风噪", "抑制风噪"),
                 (P.NoiseMode.EXPERIMENT_ANC, "实验性降噪", "固件实验模式")]
        self._quick_buttons = {}
        for i, (mode, name, desc) in enumerate(modes):
            b = OptionButton(quick, self.palette,
                             command=lambda m=mode: self._set_noise(m),
                             text="%s\n%s" % (name, desc),
                             font=(FONT, 9), padx=8, pady=2)
            b.grid(row=i // 3, column=i % 3, sticky="nsew", padx=4, pady=3)
            quick.columnconfigure(i % 3, weight=1)
            self._quick_buttons[int(mode)] = b

        summary = ttk.Frame(tab)
        summary.grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 0))
        rows = [("编码", "codec_now"), ("均衡器", "eq_now"),
                ("游戏", "game_text"), ("低延迟", "latency_text"),
                ("双连接", "dual_text"), ("入耳", "in_ear_text"),
                ("抗风噪", "wind_text")]
        for i, (label, key) in enumerate(rows):
            cell = ttk.Frame(summary)
            cell.grid(row=i // 4, column=i % 4, sticky="w", padx=(0, 22), pady=1)
            ttk.Label(cell, text=label + "：", style="Muted.TLabel").pack(side="left")
            ttk.Label(cell, textvariable=self._vars[key]).pack(side="left")

    def _build_anc(self):
        tab = self.tab_anc.inner
        tab.columnconfigure(0, weight=1)
        intro = ttk.Label(tab, text="选择耳机的降噪工作模式。切换后耳机会发出提示音。",
                          style="Muted.TLabel")
        intro.grid(row=0, column=0, sticky="w", pady=(0, 8))

        box = self._card(tab, "降噪模式")
        box.grid(row=1, column=0, sticky="ew")
        modes = [(P.NoiseMode.OFF, "关闭", "关闭 ANC，普通听音"),
                 (P.NoiseMode.TRANSPARENCY, "通透", "麦克风拾取外界声音"),
                 (P.NoiseMode.ANC, "降噪", "标准主动降噪"),
                 (P.NoiseMode.DEEP_ANC, "深度降噪", "最大程度降低环境噪声"),
                 (P.NoiseMode.WIND_ANC, "抗风噪", "户外骑行/跑步时抑制风噪"),
                 (P.NoiseMode.EXPERIMENT_ANC, "实验性降噪", "固件中的实验模式，效果因固件而异")]
        self._anc_buttons = {}
        for i, (mode, name, desc) in enumerate(modes):
            b = OptionButton(box, self.palette,
                             command=lambda m=mode: self._set_noise(m),
                             text="%s    %s" % (name, desc),
                             anchor="w", justify="left", padx=14, pady=9)
            b.grid(row=i // 2, column=i % 2, sticky="ew", padx=6, pady=4)
            box.columnconfigure(i % 2, weight=1)
            self._anc_buttons[int(mode)] = b
        ttk.Button(box, text="重新读取", command=lambda: self._read(P.Cmd.NOISE_CONTROL)).grid(
            row=3, column=0, columnspan=2, sticky="w", padx=10, pady=(6, 2))

        extra = self._card(tab, "附加功能")
        extra.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        self._make_toggle(extra, "抗风噪开关（独立命令）", self._vars["wind"],
                          self._on_wind).grid(row=0, column=0, sticky="w", padx=10, pady=4)
        self._make_toggle(extra, "入耳检测（摘下暂停 / 戴上播放）", self._vars["in_ear"],
                          self._on_in_ear).grid(row=1, column=0, sticky="w", padx=10, pady=4)
        self.btn_find = ttk.Button(extra, text="让耳机响铃", command=self._toggle_find)
        self.btn_find.grid(row=2, column=0, sticky="w", padx=10, pady=(8, 4))
        ttk.Label(extra, text="响铃 15 秒后自动停止；也可以再次点击手动停止。",
                  style="CardMuted.TLabel").grid(row=3, column=0, sticky="w", padx=10, pady=(0, 8))

    def _build_about(self):
        tab = self.tab_about.inner
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)

        head = ttk.Label(tab, text="原道 OriG in · 电脑控制台", style="About.TLabel")
        head.grid(row=0, column=0, sticky="w", pady=(0, 10))

        body = ttk.Frame(tab)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(1, weight=1)

        try:
            img_path = os.path.join(asset_dir(), "orig-in.png")
            img = tk.PhotoImage(file=img_path)
            if img.width() > 320:
                img = img.subsample(max(1, img.width() // 280))
            self._device_img = img
            self.about_img_label = tk.Label(body, image=img, bg=self.palette["bg"])
            self.about_img_label.grid(row=0, column=0, sticky="nw", padx=(0, 28))
        except Exception:
            self._device_img = None
            self.about_img_label = None

        tips = (
            "使用提示\n"
            "· 首次使用：先在 Windows「设置 → 蓝牙和其他设备」中配对耳机。\n"
            "· 连接成功后会自动读取全部状态；如无反应，点「刷新状态」。\n"
            "· 长按耳机触摸区可循环切换降噪模式（可在「触控」页配置循环项）。\n"
            "· 游戏模式会联动 EQ 预设和低延迟，切换后程序会自动刷新。\n"
            "· 若提示 WinError 10048，请等 10 秒再连接；手机 App 占用时也要先断开。\n\n"
            "协议信息\n"
            "· 传输：蓝牙经典 RFCOMM / SPP\n"
            "· 服务 UUID：0000a100-1000-8000-4e48-434b4354524c\n"
            "· 控制通道：12（OTA 通道 13）\n"
            "· 帧格式：4E | LEN | FLAG | CMD | PAYLOAD | [CRC16]\n"
            "· 逆向来源：nicehck 2.3.8 APK（设备配置 device-2.json）\n\n"
            "说明\n"
            "· 本程序为非官方工具，不包含 OTA 固件刷写。\n"
            "· 只使用 Python 标准库，源码运行，无需编译。"
        )
        self.about_text_label = tk.Label(body, text=tips, bg=self.palette["bg"],
                                             fg=self.palette["text"], justify="left",
                                             anchor="nw", font=(FONT, 10))
        self.about_text_label.grid(row=0, column=1, sticky="nw")

    def _build_sound(self):
        tab = self.tab_sound.inner
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=1)

        eq = self._card(tab, "均衡器预设")
        eq.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        ttk.Label(eq, text="选择预设", style="CardMuted.TLabel").pack(anchor="w")
        self.eq_combo = ttk.Combobox(eq, textvariable=self._vars["eq_preset"],
                                     state="readonly", width=32,
                                     values=[x[1] for x in P.EQ_PRESETS])
        self.eq_combo.pack(fill="x", pady=(4, 8))
        self.eq_combo.bind("<<ComboboxSelected>>", self._on_eq_selected)
        ttk.Label(eq, text="游戏模式会自动切换到「游戏优化」预设。",
                  style="CardMuted.TLabel").pack(anchor="w")

        tone = self._card(tab, "提示音量")
        tone.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=(0, 8))
        ttk.Label(tone, text="耳机提示音 / 按键音音量", style="CardMuted.TLabel").pack(anchor="w")
        row = ttk.Frame(tone, style="Card.TFrame")
        row.pack(fill="x", pady=8)
        self.tone_scale = ttk.Scale(row, from_=0, to=100, variable=self._vars["tone"],
                                    command=self._on_tone_move)
        self.tone_scale.pack(side="left", fill="x", expand=True)
        ttk.Label(row, textvariable=self._vars["tone_text"], width=5,
                  style="Card.TLabel").pack(side="left", padx=(8, 0))
        ttk.Label(tone, text="范围 0–100；松手后写入耳机。",
                  style="CardMuted.TLabel").pack(anchor="w")

        codec = self._card(tab, "蓝牙编码")
        codec.grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(0, 8))
        ttk.Label(codec, text="选择编码格式（SBC 需要固件 ≥ 4.07）",
                  style="CardMuted.TLabel").pack(anchor="w")
        self.codec_combo = ttk.Combobox(codec, textvariable=self._vars["codec"],
                                        state="readonly", width=24,
                                        values=[P.CODEC_LABELS[c] for c in
                                                (P.CodecType.LHDC, P.CodecType.AAC, P.CodecType.SBC)])
        self.codec_combo.pack(anchor="w", pady=(6, 6))
        self.codec_combo.bind("<<ComboboxSelected>>", self._on_codec_selected)

        game = self._card(tab, "游戏 / 低延迟")
        game.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(0, 8))
        self._make_toggle(game, "游戏模式", self._vars["game"],
                          self._on_game).pack(anchor="w", pady=3)
        self._make_toggle(game, "低延迟模式", self._vars["latency"],
                          self._on_latency).pack(anchor="w", pady=3)
        ttk.Label(game, text="此固件下游戏模式与低延迟联动，切换后会自动刷新状态。",
                  style="CardMuted.TLabel").pack(anchor="w", pady=(4, 0))

        peq = self._card(tab, "自定义均衡器（进阶）")
        peq.grid(row=2, column=0, columnspan=2, sticky="nsew")
        self.peq_hint = ttk.Label(peq, text="读取中…", style="CardMuted.TLabel")
        self.peq_hint.pack(anchor="w")
        cols = ("band", "filter", "freq", "gain", "q")
        self.peq_tree = ttk.Treeview(peq, columns=cols, show="headings", height=6)
        for c, t, w in (("band", "频段", 70), ("filter", "类型", 90),
                        ("freq", "频率 Hz", 100), ("gain", "增益 dB", 90), ("q", "Q 值", 80)):
            self.peq_tree.heading(c, text=t)
            self.peq_tree.column(c, width=w, anchor="center")
        self.peq_tree.pack(fill="x", pady=(6, 0))

    def _build_touch(self):
        tab = self.tab_touch.inner
        tab.columnconfigure(0, weight=1)
        ttk.Label(tab, text="把单击 / 双击 / 三击 / 长按映射到不同功能，修改后点「应用全部」。",
                  style="Muted.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))

        grid = self._card(tab, "触控映射")
        grid.grid(row=1, column=0, sticky="ew")
        gestures = [(1, "单击"), (2, "双击"), (3, "三击"), (5, "长按")]
        ttk.Label(grid, text="", style="Card.TLabel").grid(row=0, column=0)
        for j, (_, gname) in enumerate(gestures):
            ttk.Label(grid, text=gname, style="Card.TLabel",
                      font=(FONT, 10, "bold")).grid(row=0, column=j + 1, padx=8, pady=4)
        self._touch_combos = {}
        for i, (side, sname) in enumerate([(1, "左耳"), (2, "右耳")]):
            ttk.Label(grid, text=sname, style="Card.TLabel",
                      font=(FONT, 10, "bold")).grid(row=i + 1, column=0, padx=(8, 4), pady=6, sticky="w")
            for j, (gesture, _) in enumerate(gestures):
                cb = ttk.Combobox(grid, textvariable=self._touch_vars[(side, gesture)],
                                  state="readonly", width=16,
                                  values=[P.TOUCH_ACTION_LABELS[a] for a in P.TouchAction])
                cb.grid(row=i + 1, column=j + 1, padx=4, pady=6, sticky="ew")
                grid.columnconfigure(j + 1, weight=1)
                self._touch_combos[(side, gesture)] = cb
        ttk.Button(grid, text="应用全部", style="Accent.TButton",
                   command=self._apply_touch).grid(row=3, column=0, columnspan=5, pady=(10, 4))

        anc = self._card(tab, "降噪触控循环")
        anc.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        ttk.Label(anc, text="长按切换降噪时，依次经过下面勾选的模式。",
                  style="CardMuted.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", padx=10, pady=(0, 6))
        for i, (mode, name) in enumerate(P.ANC_CYCLE_MODES):
            self._make_toggle(anc, name, self._anc_cycle_vars[mode]).grid(
                row=1, column=i, sticky="w", padx=8, pady=3)
        ttk.Button(anc, text="应用循环", command=self._apply_anc_cycle).grid(
            row=2, column=0, columnspan=3, sticky="w", padx=10, pady=(6, 4))
        ttk.Label(anc, text="至少保留一个模式，否则耳机可能拒绝写入。",
                  style="CardMuted.TLabel").grid(row=3, column=0, columnspan=3, sticky="w", padx=10)

    def _build_adv(self):
        tab = self.tab_adv.inner
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=1)

        conn = self._card(tab, "连接与佩戴")
        conn.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        self._make_toggle(conn, "双设备连接（同时连手机和电脑）", self._vars["dual"],
                          self._on_dual).pack(anchor="w", pady=4)
        self._make_toggle(conn, "入耳检测", self._vars["in_ear"],
                          self._on_in_ear).pack(anchor="w", pady=4)
        ttk.Button(conn, text="重新读取全部状态", command=self._refresh_all).pack(anchor="w", pady=(10, 4))

        system = self._card(tab, "启动与托盘")
        system.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        row = ttk.Frame(system, style="Card.TFrame")
        row.pack(fill="x")
        self._make_toggle(row, "开机自动启动", self._vars["startup"],
                          self._on_startup_toggle).pack(side="left", padx=(0, 18), pady=3)
        self._make_toggle(row, "最小化到系统托盘", self._vars["minimize_tray"],
                          self._on_minimize_toggle).pack(side="left", pady=3)
        ttk.Label(system, textvariable=self._vars["autostart_status"],
                  style="CardMuted.TLabel").pack(anchor="w", pady=(2, 4))

        admin_row = ttk.Frame(system, style="Card.TFrame")
        admin_row.pack(fill="x", pady=(4, 2))
        ttk.Label(admin_row, text="权限：", style="CardMuted.TLabel").pack(side="left")
        ttk.Label(admin_row, textvariable=self._vars["admin_status"],
                  style="Card.TLabel").pack(side="left")
        self.btn_elevate = ttk.Button(admin_row, text="以管理员身份重启", command=self._elevate)
        self.btn_elevate.pack(side="left", padx=(12, 0))

        self.btn_upgrade = ttk.Button(system, text="创建管理员级无感启动",
                                     command=self._upgrade_autostart)
        self.btn_upgrade.pack(anchor="w", pady=(4, 2))

        ttk.Label(system, text="关闭窗口时：", style="CardMuted.TLabel").pack(anchor="w", pady=(6, 0))
        close_row = ttk.Frame(system, style="Card.TFrame")
        close_row.pack(fill="x", pady=(2, 4))
        for action, label in (("ask", "每次询问"), ("tray", "最小化到托盘"), ("exit", "直接退出")):
            btn = OptionButton(close_row, self.palette,
                               command=lambda a=action: self._set_close_action(a),
                               text=label, padx=12, pady=4)
            btn.pack(side="left", padx=(0, 8))
            self._close_buttons[action] = btn
        self._highlight_close_action()

        ttk.Button(system, text="立即隐藏到托盘", command=self._hide_to_tray).pack(
            anchor="w", pady=(6, 3))
        ttk.Label(system, text="托盘图标显示双耳平均电量；悬停可查看左右耳/充电盒电量、降噪、EQ 和蓝牙编码。",
                  style="CardMuted.TLabel").pack(anchor="w")

        raw = self._card(tab, "原始命令（调试）")
        raw.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=(0, 8))
        ttk.Label(raw, text="格式：命令 [字节...]，支持十六进制或十进制，例如：",
                  style="CardMuted.TLabel").pack(anchor="w")
        ttk.Label(raw, text="0x0201 02 00    或    513 2 0", style="Card.TLabel",
                  font=(MONO, 9)).pack(anchor="w", pady=(2, 6))
        row = ttk.Frame(raw, style="Card.TFrame")
        row.pack(fill="x")
        self.raw_var = tk.StringVar(value="0x0101")
        ttk.Entry(row, textvariable=self.raw_var, font=(MONO, 10)).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="发送", command=self._send_raw).pack(side="left", padx=(6, 0))
        ttk.Label(raw, text="写命令会改变耳机设置，请谨慎操作。", style="CardMuted.TLabel").pack(anchor="w", pady=(8, 0))

        info = self._card(tab, "运行信息")
        info.grid(row=2, column=0, columnspan=2, sticky="nsew")
        self.adv_info = tk.Text(info, height=5, font=(MONO, 9),
                                bg=self.palette["input_bg"], fg=self.palette["text"],
                                insertbackground=self.palette["text"], relief="flat",
                                borderwidth=0)
        self.adv_info.pack(fill="both", expand=True)
        self.adv_info.insert("1.0", "协议来源：nicehck 2.3.8 APK 逆向\n"
                                   "服务 UUID：0000a100-1000-8000-4e48-434b4354524c\n"
                                   "RFCOMM 通道：控制 12 / OTA 13\n"
                                   "本程序只使用 Python 标准库，无需安装依赖。")
        self.adv_info.config(state="disabled")

    def _build_log(self):
        frame = ttk.Frame(self, padding=(14, 0, 14, 8))
        frame.pack(side="bottom", fill="x")
        head = ttk.Frame(frame)
        head.pack(fill="x")
        ttk.Label(head, text="日志", style="Muted.TLabel").pack(side="left")
        self._make_toggle(head, "显示原始收发数据", self._verbose).pack(side="left", padx=12)
        ttk.Button(head, text="清空", command=self._clear_log).pack(side="right")
        logbox = ttk.Frame(frame)
        logbox.pack(fill="both", expand=True, pady=(4, 0))
        self.log_text = tk.Text(logbox, height=5, font=(MONO, 9),
                                bg=self.palette["log_bg"], fg=self.palette["log_fg"],
                                insertbackground=self.palette["text"], relief="flat",
                                borderwidth=0, state="disabled", wrap="none")
        self.log_text.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(logbox, command=self.log_text.yview)
        sb.grid(row=0, column=1, sticky="ns")
        logbox.rowconfigure(0, weight=1)
        logbox.columnconfigure(0, weight=1)
        self.log_text.config(yscrollcommand=sb.set)

    # ------------------------------------------------------------------
    # 设备选择 / 连接
    # ------------------------------------------------------------------
    def _load_devices(self):
        self._devices = list_paired_devices()
        origins = [x for x in self._devices if "orig" in x[1].lower() or "原道" in x[1]]
        self._origins = origins
        choices = ["%s  (%s)" % (n, a) for a, n in origins] + \
                  ["%s  (%s)" % (n, a) for a, n in self._devices if (a, n) not in origins]
        self.dev_combo["values"] = choices
        current = self._vars["address"].get().strip()
        if not current:
            saved = str(self.settings.get("address", "")).lower()
            preferred = None
            for addr, name in origins:
                if addr.lower() == saved:
                    preferred = (addr, name)
                    break
            if preferred is None and len(origins) == 1:
                preferred = origins[0]
            if preferred is not None:
                addr, name = preferred
                self._vars["address"].set(addr)
                self._vars["device_choice"].set("%s  (%s)" % (name, addr))
                self._vars["channel"].set(str(find_rfcomm_channel(addr)))
            elif choices:
                self.dev_combo.current(0)
                self._on_device_selected()
        self._log("发现 %d 个已配对设备，其中原道设备 %d 个。" % (len(self._devices), len(origins)))

    def _on_device_selected(self, event=None):
        text = self._vars["device_choice"].get()
        if "(" in text and text.endswith(")"):
            addr = text.rsplit("(", 1)[1].rstrip(")")
            self._vars["address"].set(addr)
            self._vars["channel"].set(str(find_rfcomm_channel(addr)))

    def _set_notice(self, text: str):
        self._notice_var.set(text)
        if text:
            self.notice_holder.pack_propagate(True)
            if not self.notice_label.winfo_ismapped():
                self.notice_label.pack(fill="x", padx=14, pady=(0, 4))
        else:
            self.notice_label.pack_forget()
            self.notice_holder.configure(height=0)
            self.notice_holder.pack_propagate(False)

    def _startup_auto(self):
        """启动后自动查找 OriG in：唯一设备自动连接，多个设备提示手动选择。"""
        origins = getattr(self, "_origins", [])
        if len(origins) == 1:
            addr, name = origins[0]
            self._vars["address"].set(addr)
            self._vars["device_choice"].set("%s  (%s)" % (name, addr))
            self._vars["channel"].set(str(find_rfcomm_channel(addr)))
            self._set_notice("已找到 %s，正在自动连接…" % name)
            self._connect(silent=True)
        elif len(origins) > 1:
            names = "、".join(n for _, n in origins)
            self._set_notice("检测到 %d 个 OriG in 设备（%s），请在上方下拉框中选择后点击「连接耳机」。"
                             % (len(origins), names))
            self._set_status_text("请选择设备", "#d97706")
            self._log("检测到多个 OriG in 设备，等待手动选择。")
        else:
            self._set_notice("未发现已配对的 OriG in，请先在 Windows「设置 → 蓝牙和其他设备」中配对耳机。")
            self._log("未发现 OriG in 设备。")

    def _connect(self, silent: bool = False):
        addr = self._vars["address"].get().strip()
        if not addr:
            if not silent:
                messagebox.showwarning("未选择设备", "请选择已配对设备或手动输入蓝牙地址。")
            return
        try:
            ch = int(self._vars["channel"].get())
        except ValueError:
            if not silent:
                messagebox.showwarning("通道无效", "RFCOMM 通道应为 1–30 的整数。")
            return
        self._connect_silent = silent
        if self.device is not None:
            try:
                self.device.disconnect()
            except Exception:
                pass
        self.device = NicehckDevice(
            addr, ch,
            on_state=lambda k, v: self._queue.put(("state", k, v)),
            on_log=lambda s: self._queue.put(("log", s)),
            on_status=lambda ok, m: self._queue.put(("status", ok, m)),
        )
        self._connect_token += 1
        token = self._connect_token
        self.btn_connect.config(state="disabled", text="连接中…")
        self._set_status_text("连接中…", "#d97706")
        self._set_notice("正在连接 %s（通道 %d）…" % (addr, ch))
        threading.Thread(target=self._connect_worker, args=(token,), daemon=True).start()

    def _connect_worker(self, token: int):
        try:
            self.device.connect()
            if token == self._connect_token:
                self._queue.put(("connected",))
        except Exception as e:
            if token == self._connect_token:
                self._queue.put(("connect_failed", str(e)))

    def _after_connect(self):
        self.btn_connect.config(state="normal", text="连接耳机")
        if self.device is None or not self.device.connected:
            return
        self._set_status_text("已连接", self.palette["green"])
        self._set_notice("")
        self._save_settings()
        self._update_tray()
        self.device.refresh_all()

    def _connect_failed(self, msg):
        self.btn_connect.config(state="normal", text="连接耳机")
        self._set_status_text("未连接", self.palette["muted"])
        self._log("连接失败：" + msg)
        if self._connect_silent:
            self._set_notice("自动连接失败：%s。请确认耳机已配对、未被手机占用，然后手动点击「连接耳机」。"
                             % msg.splitlines()[0][:120])
            return
        messagebox.showerror("连接失败", msg + "\n\n请确认：\n"
                                             "1. 耳机已在 Windows 中配对；\n"
                                             "2. 耳机没有连在手机 App 上；\n"
                                             "3. 通道号正确（默认 12）。\n"
                                             "如果刚断开过，请等 10 秒再试。")

    def _disconnect(self):
        self._connect_token += 1
        if self.device is not None:
            try:
                self.device.disconnect()
            except Exception:
                pass
        self._set_status_text("未连接", self.palette["muted"])
        self.codec_pill.config(text="编码 —")
        self._set_notice("")
        self._update_tray()
        self._log("已断开连接。")

    def _drain_queue(self):
        try:
            while True:
                item = self._queue.get_nowait()
                kind = item[0]
                if kind == "state":
                    self._on_state_ui(item[1], item[2])
                elif kind == "log":
                    self._log(item[1])
                elif kind == "status":
                    self._on_status_ui(item[1], item[2])
                elif kind == "connected":
                    self._after_connect()
                elif kind == "connect_failed":
                    self._connect_failed(item[1])
        except queue.Empty:
            pass
        finally:
            self.after(30, self._drain_queue)

    def _on_status_ui(self, ok: bool, msg: str):
        if ok:
            self._set_status_text("已连接", self.palette["green"])
        else:
            self._set_status_text("未连接", self.palette["muted"])
            self.codec_pill.config(text="编码 —")
            self._update_tray()

    def _set_status_text(self, text: str, color: Optional[str] = None):
        self._vars["status"].set(text)
        if color is None:
            self._refresh_status_color()
        else:
            self.status_pill.config(bg=color)

    def _refresh_status_color(self):
        text = self._vars["status"].get()
        if text == "已连接":
            color = self.palette["green"]
        elif "连接" in text or "选择" in text:
            color = "#d97706"
        else:
            color = self.palette["muted"]
        self.status_pill.config(bg=color)

    # ------------------------------------------------------------------
    # 外观 / 主题
    # ------------------------------------------------------------------
    def _on_theme_selected(self, event=None):
        label = self._vars["theme"].get()
        pref = THEME_VALUES.get(label, "system")
        self.theme_pref = pref
        self.dark = resolve_dark(pref)
        self.palette = DARK if self.dark else LIGHT
        self._apply_theme()
        self.settings["theme"] = pref
        save_settings(self.settings)
        self._log("外观已切换为：%s" % THEME_LABELS.get(pref, pref))

    def _apply_theme(self):
        p = self.palette
        self.configure(bg=p["bg"])
        self._style()
        for tab in (self.tab_overview, self.tab_anc, self.tab_sound,
                    self.tab_touch, self.tab_adv, self.tab_about):
            tab.apply_palette(p)
        for b in getattr(self, "_quick_buttons", {}).values():
            b.apply_palette(p)
        for b in getattr(self, "_anc_buttons", {}).values():
            b.apply_palette(p)
        for b in getattr(self, "_toggle_buttons", []):
            b.apply_palette(p)
        self.log_text.config(bg=p["log_bg"], fg=p["log_fg"], insertbackground=p["text"])
        self.adv_info.config(bg=p["input_bg"], fg=p["text"], insertbackground=p["text"])
        if getattr(self, "about_img_label", None) is not None:
            self.about_img_label.config(bg=p["bg"])
        if getattr(self, "about_text_label", None) is not None:
            self.about_text_label.config(bg=p["bg"], fg=p["text"])
        self.status_pill.config(fg="white")
        self.codec_pill.config(bg=p["card_alt"], fg=p["text"])
        self._refresh_status_color()
        self._set_titlebar_dark(self.dark)

    def _poll_theme(self):
        try:
            if self.theme_pref == "system":
                current = detect_system_dark()
                if current != self.dark:
                    self.dark = current
                    self.palette = DARK if current else LIGHT
                    self._apply_theme()
                    self._log("检测到系统外观变化，已自动切换为%s。" % ("深色" if current else "浅色"))
        finally:
            self.after(3000, self._poll_theme)

    def _set_titlebar_dark(self, dark: bool):
        if sys.platform != "win32":
            return
        try:
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            value = ctypes.c_int(1 if dark else 0)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                    break
        except Exception:
            pass

    def _save_settings(self):
        self.settings["theme"] = self.theme_pref
        self.settings["address"] = self._vars["address"].get().strip()
        self.settings["close_action"] = self.close_action
        self.settings["minimize_to_tray"] = bool(self._vars["minimize_tray"].get())
        try:
            self.settings["channel"] = int(self._vars["channel"].get())
        except Exception:
            pass
        save_settings(self.settings)

    # ------------------------------------------------------------------
    # 托盘 / 自启动
    # ------------------------------------------------------------------
    def _refresh_admin_ui(self):
        if self.admin:
            self._vars["admin_status"].set("管理员（%s）" % elevation.integrity_name())
            self.btn_elevate.config(text="已是管理员权限", state="disabled")
        else:
            self._vars["admin_status"].set("普通用户（%s）" % elevation.integrity_name())
            self.btn_elevate.config(text="以管理员身份重启（UAC）", state="normal")

    def _refresh_autostart_status(self):
        try:
            mode = autostart.mode()
        except Exception:
            mode = None
        self._autostart_mode = mode
        text = {
            "task": "开机启动：管理员级登录任务（无 UAC 提示）",
            "run": "开机启动：普通启动项（无 UAC，普通权限）",
            None: "开机启动：未开启",
        }.get(mode, "开机启动：未开启")
        self._vars["autostart_status"].set(text)
        if hasattr(self, "btn_upgrade"):
            if mode == "task":
                self.btn_upgrade.config(text="已是管理员无感启动", state="disabled")
            else:
                self.btn_upgrade.config(text="创建管理员级无感启动", state="normal")

    def _on_startup_toggle(self):
        enabled = bool(self._vars["startup"].get())
        minimized = bool(self._vars["minimize_tray"].get())
        mode = None
        try:
            if enabled:
                mode = autostart.enable(minimized, elevated=self.admin)
            else:
                autostart.disable(elevated=self.admin)
        except Exception as e:
            self._vars["startup"].set(not enabled)
            self._sync_toggle_buttons()
            self._refresh_autostart_status()
            messagebox.showerror("开机自启动设置失败", str(e))
            return
        self.settings["start_with_windows"] = enabled
        save_settings(self.settings)
        self._refresh_autostart_status()
        if enabled and mode == "task":
            self._log("已创建管理员级开机任务，登录时将无 UAC 提示直接启动。")
        elif enabled:
            self._log("已写入普通开机启动项。")
            if not self.admin:
                messagebox.showinfo(
                    "普通权限启动",
                    "当前是普通权限，开机时会以普通权限启动（不会弹 UAC）。\n\n"
                    "如果希望开机即以管理员权限运行并创建管理员级登录任务，"
                    "请先在下方点击「以管理员身份重启（UAC）」，"
                    "获得管理员权限后再关闭/开启一次「开机自动启动」。")
        else:
            self._log("开机自启动已关闭。")

    def _on_minimize_toggle(self):
        enabled = bool(self._vars["minimize_tray"].get())
        if enabled and not self._tray_ok:
            self._vars["minimize_tray"].set(False)
            self._sync_toggle_buttons()
            messagebox.showwarning(
                "系统托盘不可用",
                "当前环境无法创建系统托盘图标，已关闭「最小化到系统托盘」。\n"
                "可以点击「以管理员身份重启」后重试。")
            return
        self.settings["minimize_to_tray"] = enabled
        save_settings(self.settings)
        mode = getattr(self, "_autostart_mode", None)
        if mode == "run":
            try:
                autostart.set_run_key(True, enabled)
            except Exception:
                pass
        elif mode == "task":
            if self.admin:
                try:
                    autostart.create_task(enabled)
                except Exception as e:
                    self._log("更新开机任务失败：%s" % e)
            else:
                self._log("管理员开机任务需要管理员权限才能更新启动方式。")
        self._log("最小化到系统托盘已%s。" % ("开启" if enabled else "关闭"))

    def _upgrade_autostart(self):
        if not self.admin:
            messagebox.showinfo(
                "需要管理员权限",
                "创建管理员级无感启动需要先获取管理员权限。\n"
                "请点击「以管理员身份重启（UAC）」，重启后再点此按钮。")
            return
        try:
            autostart.enable(bool(self._vars["minimize_tray"].get()), elevated=True)
        except Exception as e:
            messagebox.showerror("创建管理员无感启动失败", str(e))
            return
        self._vars["startup"].set(True)
        self._sync_toggle_buttons()
        self.settings["start_with_windows"] = True
        save_settings(self.settings)
        self._refresh_autostart_status()
        self._log("已创建管理员级登录任务，登录时不会弹 UAC。")

    def _elevate(self):
        if self.admin:
            return
        if not messagebox.askyesno(
                "获取管理员权限",
                "将重新启动本程序并请求 Windows UAC 授权。\n\n"
                "管理员权限用于：\n"
                "· 在管理员级别注册托盘图标\n"
                "· 创建登录时无 UAC 提示的管理员级开机任务\n\n"
                "继续吗？"):
            return
        self._save_settings()
        try:
            ok = elevation.relaunch_as_admin()
        except Exception as e:
            ok = False
            self._log("提权失败：%s" % e)
        if ok:
            self._quit_app()
        else:
            messagebox.showerror(
                "未获得管理员权限",
                "UAC 授权被取消或启动失败。托盘和普通开机启动仍可继续使用。")

    def _set_close_action(self, action: str):
        if action == "tray" and not self._tray_ok:
            messagebox.showwarning(
                "系统托盘不可用",
                "当前无法注册托盘图标，不能设置为「最小化到托盘」。\n"
                "请改用「每次询问」或「直接退出」。")
            self._highlight_close_action()
            return
        self.close_action = action
        self.settings["close_action"] = action
        save_settings(self.settings)
        self._highlight_close_action()
        self._log("关闭窗口方式已设置为：%s" % {
            "ask": "每次询问", "tray": "最小化到托盘", "exit": "直接退出"}.get(action, action))

    def _highlight_close_action(self):
        for action, btn in self._close_buttons.items():
            btn.set_selected(action == self.close_action)

    def _ask_close_action(self):
        if self._close_dialog_open:
            return None
        self._close_dialog_open = True
        try:
            dlg = CloseDialog(self, self.palette, offer_tray=self._tray_ok)
            result = dlg.result
            if result and dlg.remember:
                self.close_action = result
                self.settings["close_action"] = result
                save_settings(self.settings)
                self._highlight_close_action()
            return result
        finally:
            self._close_dialog_open = False

    def _on_unmap(self, event=None):
        if event is not None and event.widget is not self:
            return
        if not self._vars["minimize_tray"].get():
            return
        if self.state() == "iconic" and self._tray_ok:
            self.after(20, self._hide_to_tray)

    def _hide_to_tray(self):
        if not self._tray_ok:
            messagebox.showwarning("系统托盘不可用",
                                   "当前环境无法创建托盘图标，不能最小化到托盘。")
            return
        if self.state() in ("normal", "zoomed"):
            self._pre_hide_state = self.state()
        self.withdraw()

    def _show_window(self):
        try:
            self.deiconify()
            target = self._pre_hide_state if self._pre_hide_state in ("normal", "zoomed") else "normal"
            if self.state() != target:
                self.state(target)
            self.lift()
            self.focus_force()
        except Exception:
            pass

    def _drain_tray_actions(self):
        if self.tray is not None:
            try:
                while True:
                    action = self.tray.actions.get_nowait()
                    if action == "show":
                        self._show_window()
                    elif action == "hide":
                        self._hide_to_tray()
                    elif action == "quit":
                        self._quit_app()
                        return
            except queue.Empty:
                pass
        # 有托盘时 25ms 轮询，保证点击后几乎立即唤出；无托盘时降低到 500ms 省 CPU
        self.after(25 if self._tray_ok else 500, self._drain_tray_actions)

    def _tray_text(self):
        if self.device is None or not self.device.connected:
            return None, "原道 OriG in\n未连接"
        s = self.device.state
        left, right, case = s.get("battery", (None, None, None))
        values = [v for v in (left, right) if isinstance(v, int) and v >= 0]
        level = int(round(sum(values) / len(values))) if values else None

        def pct(v):
            return "%d%%" % v if isinstance(v, int) and v >= 0 else "未知"

        case_text = pct(case) if isinstance(case, int) and case > 0 else "未知"
        mode = (s.get("noise") or (None, 0))[0]
        noise = P.NOISE_LABELS.get(mode, "未知") if mode is not None else "未知"
        preset = s.get("eq_preset")
        if preset is not None:
            eq_label = next((x[1] for x in P.EQ_PRESETS if x[0] == preset), "预设 %s" % preset)
            eq = eq_label.split(" (")[0]
        elif s.get("eq_bands"):
            eq = "自定义"
        else:
            eq = "未知"
        codec_id = s.get("codec")
        codec = P.CODEC_LABELS.get(codec_id, "未知") if codec_id is not None else "未知"
        tip = ("OriG in 平均 %s\n"
               "左 %s · 右 %s · 盒 %s\n"
               "降噪 %s · EQ %s · 编码 %s") % (
            ("%d%%" % level) if level is not None else "未知",
            pct(left), pct(right), case_text, noise, eq, codec)
        return level, tip[:127]

    def _update_tray(self):
        if not self._tray_ok or self.tray is None:
            return
        # 合并短时间内的多次状态变化，减少 Shell_NotifyIcon 调用
        if self._tray_update_after is not None:
            return
        self._tray_update_after = self.after(60, self._flush_tray)

    def _flush_tray(self):
        self._tray_update_after = None
        if not self._tray_ok or self.tray is None:
            return
        level, tip = self._tray_text()
        self.tray.update(level, tip)

    # ------------------------------------------------------------------
    # 状态更新
    # ------------------------------------------------------------------
    def _on_state_ui(self, key: str, value):
        if key == "protocol":
            self._vars["protocol"].set("%d.%d" % value)
        elif key == "firmware":
            self._vars["firmware"].set(value)
        elif key == "device_id":
            self._vars["device_id"].set("%d (0x%02X)" % (value, value))
        elif key == "serial":
            self._vars["serial"].set(value or "—")
        elif key == "battery":
            labels = ["左耳", "右耳", "充电盒"]
            for i, v in enumerate(value):
                self._vars["bat_%d" % i].set(v)
                self._bat_bars[i]["value"] = v
                self._vars["bat_text_%d" % i].set("%d%%" % v if v else "—")
        elif key == "noise":
            mode = value[0] if value else 0
            self._suspend = True
            self._vars["noise"].set(mode)
            self._suspend = False
            self._highlight_quick(mode)
        elif key == "tone":
            self._suspend = True
            self._vars["tone"].set(value)
            self._vars["tone_text"].set(str(value))
            self._suspend = False
        elif key == "codec":
            label = P.CODEC_LABELS.get(value, str(value))
            self._suspend = True
            self._vars["codec"].set(label)
            self._vars["codec_now"].set(label)
            self._suspend = False
            self.codec_pill.config(text="编码 " + label)
        elif key == "dual":
            self._vars["dual"].set(bool(value))
            self._vars["dual_text"].set("开" if value else "关")
        elif key == "latency":
            self._vars["latency"].set(bool(value))
            self._vars["latency_text"].set("开" if value else "关")
        elif key == "game":
            self._vars["game"].set(bool(value))
            self._vars["game_text"].set("开" if value else "关")
        elif key == "in_ear":
            self._vars["in_ear"].set(bool(value))
            self._vars["in_ear_text"].set("开" if value else "关")
        elif key == "wind":
            self._vars["wind"].set(bool(value))
            self._vars["wind_text"].set("开" if value else "关")
        elif key == "eq":
            preset, bands = value
            self._suspend = True
            if preset is not None:
                label = next((x[1] for x in P.EQ_PRESETS if x[0] == preset), "预设 %d" % preset)
                self._vars["eq_preset"].set(label)
                self._vars["eq_now"].set(label)
            else:
                self._vars["eq_now"].set("自定义" if bands else "—")
            self._suspend = False
            self._update_peq(preset, bands)
        elif key == "touch":
            self._apply_touch_state(value)
        elif key == "anc_touch":
            for mode, enabled in value:
                if mode in self._anc_cycle_vars:
                    self._anc_cycle_vars[mode].set(bool(enabled))
        elif key == "ack":
            pass
        for btn in self._toggle_buttons:
            btn.sync()
        self._update_tray()

    def _highlight_quick(self, mode: int):
        for m, b in self._quick_buttons.items():
            b.set_selected(m == mode)
        for m, b in getattr(self, "_anc_buttons", {}).items():
            b.set_selected(m == mode)

    def _apply_touch_state(self, items):
        existing = {}
        for side, key_type, gesture, action in items:
            existing[(side, gesture)] = (key_type, action)
        self._suspend = True
        for (side, gesture), var in self._touch_vars.items():
            if (side, gesture) in existing:
                _, action = existing[(side, gesture)]
                var.set(P.TOUCH_ACTION_LABELS.get(action, "无操作"))
        self._suspend = False

    def _update_peq(self, preset, bands: List[dict]):
        for i in self.peq_tree.get_children():
            self.peq_tree.delete(i)
        if bands:
            self.peq_hint.config(text="设备支持自定义参数均衡，当前显示 %d 个频段。" % len(bands))
            for b in bands:
                self.peq_tree.insert("", "end", values=(
                    b.get("band", "?"), "峰值" if b.get("filter") == 0 else str(b.get("filter")),
                    "%g" % b.get("freq", 0), "%.2f" % b.get("gain", 0), "%.2f" % b.get("q", 0)))
        else:
            self.peq_hint.config(text="当前为预设均衡模式（预设索引 %s），此固件未开放自定义频段。"
                                 % (preset if preset is not None else "?"))

    # ------------------------------------------------------------------
    # 控件事件
    # ------------------------------------------------------------------
    def _read(self, cmd: int):
        if not self._ready():
            return
        try:
            self.device.read(cmd)
        except Exception as e:
            self._log("读取失败：%s" % e)

    def _ready(self) -> bool:
        if self.device is None or not self.device.connected:
            self._log("请先连接耳机。")
            return False
        return True

    def _call(self, fn, *args, **kwargs):
        if not self._ready():
            return
        try:
            fn(*args, **kwargs)
        except Exception as e:
            self._log("命令失败：%s" % e)

    def _set_noise(self, mode: int):
        self._call(self.device.set_noise, int(mode), 0)
        self._highlight_quick(int(mode))

    def _on_wind(self):
        if self._suspend:
            return
        self._call(self.device.set_wind, self._vars["wind"].get())

    def _on_in_ear(self):
        if self._suspend:
            return
        self._call(self.device.set_in_ear, self._vars["in_ear"].get())

    def _on_dual(self):
        if self._suspend:
            return
        self._call(self.device.set_dual, self._vars["dual"].get())

    def _on_game(self):
        if self._suspend:
            return
        self._call(self.device.set_game, self._vars["game"].get())

    def _on_latency(self):
        if self._suspend:
            return
        self._call(self.device.set_latency, self._vars["latency"].get())

    def _on_tone_move(self, value):
        if self._suspend:
            return
        try:
            v = int(float(value))
        except Exception:
            return
        self._vars["tone_text"].set(str(v))
        if self._tone_after:
            self.after_cancel(self._tone_after)
        self._tone_after = self.after(350, lambda: self._commit_tone(v))

    def _commit_tone(self, v: int):
        self._tone_after = None
        self._call(self.device.set_tone, v)

    def _on_eq_selected(self, event=None):
        if self._suspend:
            return
        label = self._vars["eq_preset"].get()
        idx = next((x[0] for x in P.EQ_PRESETS if x[1] == label), None)
        if idx is None:
            return
        self._call(self.device.set_eq_preset, idx)

    def _on_codec_selected(self, event=None):
        if self._suspend:
            return
        label = self._vars["codec"].get()
        for c, name in P.CODEC_LABELS.items():
            if name == label:
                self._call(self.device.set_codec, int(c))
                return

    def _apply_touch(self):
        if not self._ready():
            return
        current = {}
        for side, kt, gesture, action in self.device.state.get("touch", []):
            current[(side, gesture)] = kt
        items = []
        for (side, gesture), var in self._touch_vars.items():
            label = var.get()
            action = next((int(a) for a, n in P.TOUCH_ACTION_LABELS.items() if n == label), 0)
            kt = current.get((side, gesture), 1)
            items.append((side, int(kt), gesture, action))
        self.device.apply_touch_map(items)
        self._log("已下发 8 组触控映射。")

    def _apply_anc_cycle(self):
        items = [(m, bool(self._anc_cycle_vars[m].get())) for m, _ in P.ANC_CYCLE_MODES]
        if not any(on for _, on in items):
            messagebox.showwarning("至少选择一个模式", "降噪循环至少需要保留一个模式。")
            return
        self._call(self.device.set_anc_touch, items)
        self._log("已下发降噪触控循环。")

    def _toggle_find(self):
        if not self._ready():
            return
        if not self._finding:
            self._call(self.device.find_earbuds, True)
            self._finding = True
            self.btn_find.config(text="停止响铃")
            self._find_after = self.after(15000, self._stop_find)
            self._log("让耳机响铃，15 秒后自动停止。")
        else:
            self._stop_find()

    def _stop_find(self):
        if self._find_after:
            try:
                self.after_cancel(self._find_after)
            except Exception:
                pass
            self._find_after = None
        if self._finding:
            self._call(self.device.find_earbuds, False)
            self._finding = False
        self.btn_find.config(text="让耳机响铃")

    def _refresh_all(self):
        if not self._ready():
            return
        self.device.refresh_all()
        self._log("正在重新读取全部状态…")

    def _send_raw(self):
        if not self._ready():
            return
        try:
            self.device.raw_send(self.raw_var.get())
        except Exception as e:
            messagebox.showerror("命令格式错误", str(e))

    # ------------------------------------------------------------------
    # 日志 / 定时
    # ------------------------------------------------------------------
    def _log(self, s: str):
        if not self._verbose.get() and (s.startswith("TX  ") or s.startswith("RX  ")):
            return
        ts = time.strftime("%H:%M:%S")
        self.log_text.config(state="normal")
        self.log_text.insert("end", "[%s] %s\n" % (ts, s))
        # 限制行数
        lines = int(self.log_text.index("end-1c").split(".")[0])
        if lines > 600:
            self.log_text.delete("1.0", "100.0")
        self.log_text.see("end")
        self.log_text.config(state="disabled")

    def _clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.config(state="disabled")

    def _tick(self):
        # 每 45 秒刷新一次电量
        if self.device is not None and self.device.connected:
            if time.time() - self._last_battery_read > 45:
                self._last_battery_read = time.time()
                try:
                    self.device.read(P.Cmd.BATTERY_STATUS)
                except Exception:
                    pass
        self.after(5000, self._tick)

    def _on_close(self):
        if self._quitting:
            return
        action = self.close_action
        if action == "tray" and not self._tray_ok:
            action = "ask"
        if action == "ask":
            result = self._ask_close_action()
            if result is None:
                return
            action = result
        if action == "tray":
            if self._tray_ok:
                self._hide_to_tray()
            else:
                self._quit_app()
            return
        self._quit_app()

    def _quit_app(self):
        if self._quitting:
            return
        self._quitting = True
        try:
            if self._finding and self.device is not None and self.device.connected:
                self.device.find_earbuds(False)
        except Exception:
            pass
        try:
            if self.device is not None:
                self.device.disconnect()
        except Exception:
            pass
        try:
            if self.tray is not None:
                self.tray.stop()
        except Exception:
            pass
        self.destroy()


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
