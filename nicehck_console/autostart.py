# -*- coding: utf-8 -*-
"""开机自启动。

普通权限：写入 HKCU Run（登录后以普通权限启动，无 UAC）。
管理员权限：创建登录触发的计划任务并设置“最高权限”，登录时由任务计划程序
静默以管理员身份启动，不会弹 UAC。
"""
from __future__ import annotations

import os
import subprocess
import sys

try:
    import winreg
except Exception:  # pragma: no cover
    winreg = None

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "NiceHCKConsole"
TASK_NAME = "NiceHCKConsole"
CREATE_NO_WINDOW = 0x08000000


def _python_exe() -> str:
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        candidate = exe[:-len("python.exe")] + "pythonw.exe"
        if os.path.exists(candidate):
            return candidate
    return exe


def startup_command(minimized: bool = True) -> str:
    if getattr(sys, "frozen", False):
        cmd = '"%s"' % sys.executable
    else:
        main_py = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
        cmd = '"%s" "%s"' % (_python_exe(), main_py)
    if minimized:
        cmd += " --minimized"
    return cmd


# ----------------------------------------------------------------------
# HKCU Run
# ----------------------------------------------------------------------
def run_key_exists() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, VALUE_NAME)
        return True
    except OSError:
        return False


def set_run_key(enabled: bool, minimized: bool = True) -> None:
    if winreg is None:
        raise OSError("当前系统不支持注册表自启动")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                        winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ,
                              startup_command(minimized))
        else:
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass


# ----------------------------------------------------------------------
# 计划任务（管理员级无感启动）
# ----------------------------------------------------------------------
def _schtasks(args, timeout: int = 20):
    try:
        return subprocess.run(
            ["schtasks", *args], capture_output=True, text=True,
            encoding="mbcs", errors="ignore", timeout=timeout,
            creationflags=CREATE_NO_WINDOW)
    except Exception as e:
        raise OSError("无法调用任务计划程序：%s" % e)


def task_exists() -> bool:
    try:
        r = _schtasks(["/Query", "/TN", TASK_NAME])
        return r.returncode == 0
    except Exception:
        return False


def create_task(minimized: bool = True) -> None:
    cmd = startup_command(minimized)
    r = _schtasks(["/Create", "/TN", TASK_NAME, "/TR", cmd,
                   "/SC", "ONLOGON", "/RL", "HIGHEST", "/IT",
                   "/DELAY", "0000:05", "/F"])
    if r.returncode != 0:
        raise OSError("创建开机任务失败：%s" % (r.stderr or r.stdout or "未知错误"))


def delete_task() -> None:
    if not task_exists():
        return
    r = _schtasks(["/Delete", "/TN", TASK_NAME, "/F"])
    if r.returncode != 0:
        raise OSError("删除开机任务失败：%s" % (r.stderr or r.stdout or "未知错误"))


# ----------------------------------------------------------------------
# 对外接口
# ----------------------------------------------------------------------
def mode():
    """返回 'task' / 'run' / None。"""
    if task_exists():
        return "task"
    if run_key_exists():
        return "run"
    return None


def is_enabled() -> bool:
    return mode() is not None


def enable(minimized: bool = True, elevated: bool = False) -> str:
    if task_exists():
        if not elevated:
            raise PermissionError(
                "当前已有管理员级开机任务，需要以管理员身份运行才能修改。")
        create_task(minimized)
        try:
            set_run_key(False, minimized)
        except Exception:
            pass
        return "task"
    if elevated:
        create_task(minimized)
        try:
            set_run_key(False, minimized)
        except Exception:
            pass
        return "task"
    set_run_key(True, minimized)
    return "run"


def disable(elevated: bool = False) -> None:
    if task_exists() and not elevated:
        raise PermissionError("当前开机项由管理员任务创建，需要以管理员身份运行才能删除。")
    try:
        set_run_key(False)
    except Exception:
        pass
    if task_exists():
        delete_task()
