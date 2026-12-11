# -*- coding: utf-8 -*-
"""用户设置持久化：外观模式、上次连接的设备与通道。

源码运行时优先写到程序目录；打包 exe 后写到 exe 所在目录；
不可写时退回到 %APPDATA%。
"""
from __future__ import annotations

import json
import os
import sys
from typing import Dict, List

APP_NAME = "NiceHCKConsole"


def _program_settings() -> str:
    if getattr(sys, "frozen", False):
        return os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "settings.json")
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "settings.json")


def _appdata_settings() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_NAME, "settings.json")


def settings_paths() -> List[str]:
    paths = [_program_settings(), _appdata_settings()]
    if getattr(sys, "frozen", False):
        # 单文件 exe 的 _MEIPASS 是临时目录，不作为设置位置
        paths = [p for p in paths if "_MEI" not in p]
    return paths


def settings_path() -> str:
    return settings_paths()[0]


def load_settings() -> Dict:
    for path in settings_paths():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return {}


def save_settings(data: Dict) -> None:
    for path in settings_paths():
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
            return
        except Exception:
            continue
