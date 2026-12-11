# -*- coding: utf-8 -*-
"""纯 ctypes 实现的 Windows 通知区（系统托盘）图标。

* 图标由 assets/tray/battery_XXX.ico 提供，显示双耳平均电量
* 悬停提示包含左右耳/充电盒电量、降噪、EQ、蓝牙编码
* 左键显示主窗口，右键菜单：显示 / 隐藏 / 退出
"""
from __future__ import annotations

import ctypes
import os
import queue
import threading
import time
import traceback
from ctypes import wintypes

WM_APP = 0x8000
WM_TRAY = WM_APP + 1
WM_NULL = 0x0000
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B
WM_DESTROY = 0x0002

NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040

TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080
TPM_BOTTOMALIGN = 0x0020
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800

IDI_APPLICATION = 32512
IDC_ARROW = 32512

QS_ALLINPUT = 0x04FF
INFINITE = 0xFFFFFFFF
MSGFLT_ALLOW = 1


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


def _load_libs():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                      wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR,
                                  wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                  wintypes.UINT]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
    user32.LoadIconW.restype = wintypes.HICON
    user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
    user32.LoadCursorW.restype = wintypes.HANDLE
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT,
                                   ctypes.c_size_t, wintypes.LPCWSTR]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      wintypes.HWND, ctypes.c_void_p]
    user32.TrackPopupMenu.restype = wintypes.UINT
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                    wintypes.UINT, wintypes.UINT, wintypes.UINT]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                    wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
    kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL,
                                      wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.SetEvent.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    user32.MsgWaitForMultipleObjects.argtypes = [
        wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL,
        wintypes.DWORD, wintypes.DWORD]
    user32.MsgWaitForMultipleObjects.restype = wintypes.DWORD
    user32.ChangeWindowMessageFilterEx.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.DWORD, ctypes.c_void_p]
    user32.ChangeWindowMessageFilterEx.restype = wintypes.BOOL
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD,
                                          ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    return user32, shell32, kernel32


class TrayIcon:
    def __init__(self, icon_dir: str):
        self.icon_dir = icon_dir
        self.available = False
        self.error = None
        self.actions: "queue.Queue[str]" = queue.Queue()
        self._stop = threading.Event()
        self._thread = None
        self._pending = None
        self._lock = threading.Lock()
        self._icons = {}
        self._hwnd = None
        self._nid = None
        self._wndproc = None
        self._wake = None
        if os.name != "nt":
            return
        try:
            self._user32, self._shell32, self._kernel32 = _load_libs()
        except Exception:
            self._user32 = self._shell32 = self._kernel32 = None

    def start(self) -> bool:
        if self._user32 is None:
            return False
        self._thread = threading.Thread(target=self._run, name="nicehck-tray", daemon=True)
        self._thread.start()
        for _ in range(30):
            if self.available:
                return True
            time.sleep(0.03)
        return self.available

    def stop(self) -> None:
        self._stop.set()
        if self._wake:
            try:
                self._kernel32.SetEvent(self._wake)
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def update(self, level, tooltip: str) -> None:
        if level is None:
            name = "battery_unknown.ico"
        else:
            lv = max(0, min(100, int(round(float(level) / 5.0) * 5)))
            name = "battery_%03d.ico" % lv
        path = os.path.join(self.icon_dir, name)
        tip = tooltip.replace("\n", "\r\n")[:127]
        with self._lock:
            self._pending = (path, tip)
        if self._wake:
            try:
                self._kernel32.SetEvent(self._wake)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # 托盘线程
    # ------------------------------------------------------------------
    def _run(self):
        try:
            self._wake = self._kernel32.CreateEventW(None, False, False, None)
            if not self._wake:
                raise OSError("CreateEventW failed")
            self._create_window()
            self._add_icon()
            self.available = True
            handles = (wintypes.HANDLE * 1)(self._wake)
            while not self._stop.is_set():
                msg = wintypes.MSG()
                while self._user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    self._user32.TranslateMessage(ctypes.byref(msg))
                    self._user32.DispatchMessageW(ctypes.byref(msg))
                self._apply_pending()
                if self._stop.is_set():
                    break
                # 事件驱动等待：有托盘消息或新图标/提示时立即唤醒，否则最多等 1 秒
                self._user32.MsgWaitForMultipleObjects(1, handles, False, 1000, QS_ALLINPUT)
        except Exception:
            self.error = traceback.format_exc()
            self.available = False
        finally:
            self._remove_icon()
            if self._wake:
                try:
                    self._kernel32.CloseHandle(self._wake)
                except Exception:
                    pass
                self._wake = None

    def _create_window(self):
        hinst = self._kernel32.GetModuleHandleW(None)
        class_name = "NiceHCKConsoleTrayWnd"
        self._wndproc = WNDPROC(self._on_message)
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.hCursor = self._user32.LoadCursorW(None, self._res_id(IDC_ARROW))
        wc.lpszClassName = class_name
        atom = self._user32.RegisterClassW(ctypes.byref(wc))
        if not atom and ctypes.get_last_error() not in (0, 1410):
            raise OSError("RegisterClassW failed")
        hwnd = self._user32.CreateWindowExW(
            0, class_name, "NiceHCKConsole", 0, 0, 0, 0, 0,
            None, None, hinst, None)
        if not hwnd:
            raise OSError("CreateWindowExW failed")
        self._hwnd = hwnd
        # 管理员权限运行时，Explorer 以中完整性发送 WM_TRAY 会被 UIPI 拦截；
        # 显式放行该消息，托盘菜单和左键才能工作。
        try:
            self._user32.ChangeWindowMessageFilterEx(
                hwnd, WM_TRAY, MSGFLT_ALLOW, None)
        except Exception:
            pass

    def _icon_handle(self, path: str):
        if path in self._icons:
            return self._icons[path]
        hicon = self._user32.LoadImageW(None, path, IMAGE_ICON, 0, 0,
                                        LR_LOADFROMFILE | LR_DEFAULTSIZE)
        if not hicon:
            hicon = self._user32.LoadIconW(None, self._res_id(IDI_APPLICATION))
        self._icons[path] = hicon
        return hicon

    @staticmethod
    def _res_id(value):
        return ctypes.cast(ctypes.c_void_p(value), wintypes.LPCWSTR)

    def _base_nid(self):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        return nid

    def _add_icon(self):
        path = os.path.join(self.icon_dir, "battery_unknown.ico")
        nid = self._base_nid()
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self._icon_handle(path)
        nid.szTip = "原道 OriG in · 未连接"
        if not self._shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            raise OSError("Shell_NotifyIcon NIM_ADD failed")
        self._nid = nid

    def _remove_icon(self):
        if self._hwnd is None:
            return
        try:
            nid = self._base_nid()
            self._shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        except Exception:
            pass
        try:
            self._user32.DestroyWindow(self._hwnd)
        except Exception:
            pass
        for h in self._icons.values():
            try:
                self._user32.DestroyIcon(h)
            except Exception:
                pass
        self._icons.clear()
        self._hwnd = None

    def _apply_pending(self):
        with self._lock:
            pending = self._pending
            self._pending = None
        if pending is None:
            return
        path, tip = pending
        nid = self._base_nid()
        nid.uFlags = NIF_ICON | NIF_TIP
        nid.hIcon = self._icon_handle(path)
        nid.szTip = tip
        self._shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _on_message(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAY:
            event = lparam & 0xFFFF
            if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self.actions.put("show")
                return 0
            if event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._show_menu()
                return 0
        return self._user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _show_menu(self):
        menu = self._user32.CreatePopupMenu()
        self._user32.AppendMenuW(menu, MF_STRING, 1, "显示主窗口")
        self._user32.AppendMenuW(menu, MF_STRING, 2, "隐藏到托盘")
        self._user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        self._user32.AppendMenuW(menu, MF_STRING, 3, "退出")
        pt = wintypes.POINT()
        self._user32.GetCursorPos(ctypes.byref(pt))
        self._user32.SetForegroundWindow(self._hwnd)
        cmd = self._user32.TrackPopupMenu(
            menu, TPM_RETURNCMD | TPM_NONOTIFY | TPM_BOTTOMALIGN,
            pt.x, pt.y, 0, self._hwnd, None)
        self._user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
        self._user32.DestroyMenu(menu)
        if cmd == 1:
            self.actions.put("show")
        elif cmd == 2:
            self.actions.put("hide")
        elif cmd == 3:
            self.actions.put("quit")
