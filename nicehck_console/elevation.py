# -*- coding: utf-8 -*-
"""管理员权限检测与以管理员身份重启。"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

SW_SHOWNORMAL = 1
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20
TOKEN_INTEGRITY_LEVEL = 25


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


class TOKEN_MANDATORY_LABEL(ctypes.Structure):
    _fields_ = [("Label", SID_AND_ATTRIBUTES)]


def _token_info():
    """返回 (elevated: bool, integrity_rid: int)。"""
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetTokenInformation.restype = wintypes.BOOL
    advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
    advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
    advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(),
                                     TOKEN_QUERY, ctypes.byref(token)):
        return False, 0
    try:
        elevated = wintypes.DWORD(0)
        size = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, TOKEN_ELEVATION,
                                     ctypes.byref(elevated),
                                     ctypes.sizeof(elevated), ctypes.byref(size))
        advapi32.GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL,
                                     None, 0, ctypes.byref(size))
        rid = 0
        if size.value:
            buf = ctypes.create_string_buffer(size.value)
            if advapi32.GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL,
                                            buf, size.value, ctypes.byref(size)):
                label = ctypes.cast(buf, ctypes.POINTER(TOKEN_MANDATORY_LABEL)).contents
                sid = label.Label.Sid
                if sid:
                    count = advapi32.GetSidSubAuthorityCount(sid).contents.value
                    rid = advapi32.GetSidSubAuthority(sid, count - 1).contents.value
        return bool(elevated.value), int(rid)
    finally:
        kernel32.CloseHandle(token)


def is_admin() -> bool:
    """是否已提升为管理员且完整性级别至少为中。"""
    try:
        elevated, rid = _token_info()
        return elevated and rid >= 0x2000
    except Exception:
        return False


def integrity_name() -> str:
    try:
        _, rid = _token_info()
        if rid >= 0x4000:
            return "系统"
        if rid >= 0x3000:
            return "高完整性"
        if rid >= 0x2000:
            return "中完整性"
        if rid >= 0x1000:
            return "低完整性"
        return "未知"
    except Exception:
        return "未知"


def _pythonw() -> str:
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        candidate = exe[:-len("python.exe")] + "pythonw.exe"
        if os.path.exists(candidate):
            return candidate
    return exe


def relaunch_as_admin(extra_args: str = "") -> bool:
    """通过 UAC 重新启动当前程序；成功返回 True。"""
    if is_admin():
        return True
    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = ""
        cwd = os.path.dirname(os.path.abspath(exe))
    else:
        exe = _pythonw()
        main_py = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
        params = '"%s"' % main_py
        cwd = os.path.dirname(main_py)
    if extra_args:
        params += " " + extra_args
    params += " --elevated"

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteW.argtypes = [
        ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
        ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int]
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    result = shell32.ShellExecuteW(None, "runas", exe, params, cwd, SW_SHOWNORMAL)
    return int(result or 0) > 32
