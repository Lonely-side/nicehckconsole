# -*- coding: utf-8 -*-
"""设备发现：读取 Windows 蓝牙注册表中的已配对设备与 RFCOMM 通道。"""
from __future__ import annotations

import re
import subprocess
import sys
from typing import List, Optional, Tuple

try:
    import winreg
except Exception:  # pragma: no cover
    winreg = None

BTHPORT_DEVICES = r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices"
ORIGIN_SERVICE_UUID = bytes.fromhex("0000a100100080004e48434b4354524c")


def normalize_address(addr: str) -> str:
    """'AA:BB:CC:DD:EE:FF' -> 'aabbccddeeff'"""
    s = re.sub(r"[^0-9A-Fa-f]", "", addr or "")
    return s.lower()


def pretty_address(key: str) -> str:
    k = normalize_address(key).upper()
    if len(k) != 12:
        return key
    return ":".join(k[i:i + 2] for i in range(0, 12, 2))


def list_paired_devices() -> List[Tuple[str, str]]:
    """返回 [(BD_ADDR, 名称)]，按名称排序。优先注册表，失败则用 PowerShell。"""
    result: List[Tuple[str, str]] = []
    if winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, BTHPORT_DEVICES) as root:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(root, i)
                    except OSError:
                        break
                    i += 1
                    if not re.fullmatch(r"[0-9a-fA-F]{12}", sub):
                        continue
                    name = ""
                    try:
                        with winreg.OpenKey(root, sub) as dev:
                            try:
                                raw, _ = winreg.QueryValueEx(dev, "Name")
                                if isinstance(raw, bytes):
                                    name = raw.decode("utf-8", "ignore").strip("\x00").strip()
                            except OSError:
                                pass
                    except OSError:
                        pass
                    if name:
                        result.append((pretty_address(sub), name))
        except OSError:
            result = []
    if not result:
        result = _list_via_powershell()
    result.sort(key=lambda x: x[1].lower())
    return result


def _list_via_powershell() -> List[Tuple[str, str]]:
    if sys.platform != "win32":
        return []
    ps = (
        "Get-PnpDevice -Class Bluetooth -ErrorAction SilentlyContinue | "
        "Where-Object { $_.InstanceId -like 'BTHENUM\\DEV_*' } | "
        "ForEach-Object { $_.FriendlyName + '|' + $_.InstanceId }"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            stderr=subprocess.DEVNULL, timeout=8, encoding="utf-8", errors="ignore",
        )
    except Exception:
        return []
    res = []
    for line in out.splitlines():
        line = line.strip()
        if "|" not in line:
            continue
        name, iid = line.split("|", 1)
        m = re.search(r"DEV_([0-9A-Fa-f]{12})", iid)
        if m:
            res.append((pretty_address(m.group(1)), name.strip()))
    return res


def find_rfcomm_channel(address: str, default: int = 12) -> int:
    """从 Windows SDP 缓存里查找原道自定义服务的 RFCOMM 通道。"""
    if winreg is None:
        return default
    key = normalize_address(address)
    if not key:
        return default
    path = BTHPORT_DEVICES + "\\" + key + "\\CachedServices"
    found = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as k:
            i = 0
            while True:
                try:
                    _, value, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                if not isinstance(value, bytes):
                    continue
                pos = value.find(ORIGIN_SERVICE_UUID)
                if pos < 0:
                    continue
                # SDP: ... 35 05 19 00 03 08 <channel>
                for j in range(pos, min(len(value) - 4, pos + 80)):
                    if value[j:j + 4] == b"\x19\x00\x03\x08":
                        ch = value[j + 4]
                        if 1 <= ch <= 30:
                            found.append(ch)
                        break
    except OSError:
        return default
    if found:
        # 同一个服务可能缓存多份，取出现次数最多的
        return max(set(found), key=found.count)
    return default


def find_origin_devices() -> List[Tuple[str, str]]:
    return [(a, n) for a, n in list_paired_devices() if "orig" in n.lower() or "原道" in n]
