# -*- coding: utf-8 -*-
"""OriG in 设备连接、状态机与命令封装。"""
from __future__ import annotations

import socket
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from . import protocol as P
from .discovery import find_rfcomm_channel, pretty_address

try:
    HAS_BT = hasattr(socket, "AF_BLUETOOTH") and hasattr(socket, "BTPROTO_RFCOMM")
except Exception:  # pragma: no cover
    HAS_BT = False


class DeviceError(Exception):
    pass


STATE_DEFAULTS = {
    "protocol": None,          # (major, minor)
    "device_id": None,
    "firmware": "?",
    "firmware_num": 0,
    "serial": "",
    "battery": (None, None, None),
    "status6": b"",
    "noise": (None, 0),
    "tone": None,
    "touch": [],
    "codec": None,
    "dual": None,
    "latency": None,
    "eq_preset": None,
    "eq_bands": [],
    "eq_raw": b"",
    "game": None,
    "in_ear": None,
    "anc_touch": [],
    "bass": None,
    "spatial": None,
    "volume_adaptive": None,
    "wind": None,
    "ack": None,
}

READ_ORDER = [
    P.Cmd.PROTOCOL_VERSION, P.Cmd.DEVICE_ID, P.Cmd.FIRMWARE_VERSION,
    P.Cmd.SERIAL_NUMBER, P.Cmd.BATTERY_STATUS, P.Cmd.HEADPHONE_STATUS,
    P.Cmd.NOISE_CONTROL, P.Cmd.TONE_VOLUME, P.Cmd.TOUCH_CONTROLS,
    P.Cmd.CODEC, P.Cmd.DUAL_CONNECTION, P.Cmd.LOW_LATENCY_MODE,
    P.Cmd.EQUALIZER, P.Cmd.GAMING_ENHANCEMENT, P.Cmd.IN_EAR_DETECTION,
    P.Cmd.ANC_TOUCH_CONTROL, P.Cmd.EXPERIMENT_WIND,
]


class NicehckDevice:
    def __init__(self, address: str, channel: Optional[int] = None,
                 on_state: Optional[Callable[[str, object], None]] = None,
                 on_log: Optional[Callable[[str], None]] = None,
                 on_status: Optional[Callable[[bool, str], None]] = None):
        self.address = pretty_address(address)
        self.channel = channel if channel else find_rfcomm_channel(self.address)
        self.on_state = on_state or (lambda k, v: None)
        self.on_log = on_log or (lambda s: None)
        self.on_status = on_status or (lambda ok, s: None)

        self.state: Dict[str, object] = dict(STATE_DEFAULTS)
        self._sock: Optional[socket.socket] = None
        self._reader: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._send_lock = threading.Lock()
        self._connected = False
        self._version_event = threading.Event()
        self._last_rx = 0.0
        self._buf = b""

    # ------------------------------------------------------------------
    # 连接管理
    # ------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self._connected

    def connect(self, attempts: int = 3) -> None:
        if not HAS_BT:
            raise DeviceError("当前 Python 不支持 Windows 蓝牙 RFCOMM 套接字。")
        last_err = None
        for i in range(attempts):
            try:
                self._connect_once()
                return
            except Exception as e:
                last_err = e
                self._close_socket()
                msg = "连接失败（第 %d/%d 次）：%s" % (i + 1, attempts, e)
                self.on_log(msg)
                if i + 1 < attempts:
                    # WinError 10048 需要等旧 RFCOMM 通道释放
                    time.sleep(6 if getattr(e, "winerror", None) == 10048 else 2)
        raise DeviceError("无法连接耳机：%s" % last_err)

    def _connect_once(self) -> None:
        self._version_event.clear()
        self._buf = b""
        s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        s.settimeout(10.0)
        self.on_log("正在连接 %s 通道 %d ..." % (self.address, self.channel))
        s.connect((self.address, self.channel))
        s.settimeout(0.4)
        self._sock = s
        self._connected = True
        self._stop.clear()
        self._reader = threading.Thread(target=self._reader_loop, name="nicehck-reader", daemon=True)
        self._reader.start()
        self.on_log("RFCOMM 已连接，握手 ...")
        # 握手：读取协议版本
        self.send(P.Cmd.PROTOCOL_VERSION)
        if not self._version_event.wait(3.0):
            raise DeviceError("耳机未返回协议版本，可能通道不对或固件不支持。")
        # 读一次固件版本
        self.send(P.Cmd.FIRMWARE_VERSION)
        time.sleep(0.2)
        self.on_status(True, "已连接")
        self.on_log("已连接：%s  通道 %d  协议 %s" % (
            self.address, self.channel,
            "%d.%d" % self.state["protocol"] if self.state["protocol"] else "?"))

    def _close_socket(self) -> None:
        self._connected = False
        s, self._sock = self._sock, None
        if s is not None:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                s.close()
            except Exception:
                pass

    def disconnect(self) -> None:
        self._stop.set()
        self._close_socket()
        r = self._reader
        if r is not None and r.is_alive() and r is not threading.current_thread():
            r.join(timeout=2.0)
        self._reader = None
        self.on_status(False, "已断开")

    # ------------------------------------------------------------------
    # 读写
    # ------------------------------------------------------------------
    def send(self, cmd: int, payload: bytes = b"") -> None:
        s = self._sock
        if s is None:
            raise DeviceError("未连接")
        frame = P.build_frame(cmd, payload)
        with self._send_lock:
            s.sendall(frame)
        self.on_log("TX  %s" % frame.hex(" "))

    def read(self, cmd: int) -> None:
        self.send(cmd, b"")

    def write(self, cmd: int, payload: bytes = b"") -> None:
        self.send(cmd, payload)

    def raw_send(self, text: str) -> None:
        """格式：'0x0201 02 00' 或 '513 2 0'。"""
        parts = text.replace(",", " ").split()
        if not parts:
            raise DeviceError("请输入命令")
        cmd = int(parts[0], 0)
        payload = bytes(int(x, 0) & 0xFF for x in parts[1:])
        self.send(cmd, payload)

    def refresh_all(self) -> None:
        if not self._connected:
            return
        def run():
            for cmd in READ_ORDER:
                if not self._connected:
                    return
                try:
                    self.send(cmd)
                except Exception:
                    return
                time.sleep(0.07)
        threading.Thread(target=run, daemon=True).start()

    def delayed_read(self, cmd: int, delay: float = 0.18) -> None:
        def run():
            time.sleep(delay)
            if self._connected:
                try:
                    self.send(cmd)
                except Exception:
                    pass
        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------------
    # 接收线程
    # ------------------------------------------------------------------
    def _reader_loop(self) -> None:
        s = self._sock
        buf = b""
        while not self._stop.is_set() and s is not None:
            try:
                data = s.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not data:
                break
            self._last_rx = time.time()
            buf += data
            frames, buf = P.parse_stream(buf)
            for f in frames:
                try:
                    self._handle(f)
                except Exception as e:  # 不让单帧错误拖垮连接
                    self.on_log("处理帧出错：%s" % e)
        if not self._stop.is_set():
            self._connected = False
            self.on_status(False, "连接已断开")
            self.on_log("连接已断开")

    def _handle(self, f: P.Frame) -> None:
        self.on_log("RX  %s" % f.raw.hex(" "))
        # 写命令的 ACK / 回显
        if f.cmd in set(int(x) for x in P.WriteCmd):
            self.state["ack"] = (f.cmd, f.payload)
            self.on_state("ack", (f.cmd, f.payload))
            return
        try:
            cmd = P.Cmd(f.cmd)
        except ValueError:
            return
        self._apply(cmd, f.payload)

    def _apply(self, cmd: P.Cmd, p: bytes) -> None:
        if cmd == P.Cmd.PROTOCOL_VERSION and len(p) >= 2:
            v = (p[1], p[0])
            self.state["protocol"] = v
            self.on_state("protocol", v)
            self._version_event.set()
        elif cmd == P.Cmd.DEVICE_ID and p:
            self.state["device_id"] = p[0]
            self.on_state("device_id", p[0])
        elif cmd == P.Cmd.FIRMWARE_VERSION:
            text, num = P.format_firmware(p)
            self.state["firmware"] = text
            self.state["firmware_num"] = num
            self.on_state("firmware", text)
        elif cmd == P.Cmd.SERIAL_NUMBER:
            hx = p.hex()
            try:
                asc = p.decode("ascii")
                serial = asc if asc.isprintable() else hx
            except Exception:
                serial = hx
            self.state["serial"] = serial
            self.on_state("serial", serial)
        elif cmd == P.Cmd.BATTERY_STATUS and len(p) >= 3:
            val = (p[0], p[1], p[2])
            self.state["battery"] = val
            self.on_state("battery", val)
        elif cmd == P.Cmd.HEADPHONE_STATUS:
            self.state["status6"] = p
            self.on_state("status6", p)
        elif cmd == P.Cmd.NOISE_CONTROL and p:
            val = (p[0], p[1] if len(p) > 1 else 0)
            self.state["noise"] = val
            self.on_state("noise", val)
        elif cmd == P.Cmd.TONE_VOLUME and p:
            self.state["tone"] = p[0]
            self.on_state("tone", p[0])
        elif cmd == P.Cmd.TOUCH_CONTROLS:
            items = P.decode_touch(p)
            self.state["touch"] = items
            self.on_state("touch", items)
        elif cmd == P.Cmd.CODEC and p:
            self.state["codec"] = p[0]
            self.on_state("codec", p[0])
        elif cmd == P.Cmd.DUAL_CONNECTION and p:
            self.state["dual"] = p[0] != 0
            self.on_state("dual", p[0] != 0)
        elif cmd == P.Cmd.LOW_LATENCY_MODE and p:
            self.state["latency"] = p[0] != 0
            self.on_state("latency", p[0] != 0)
        elif cmd == P.Cmd.EQUALIZER:
            preset, bands = self._decode_eq(p)
            self.state["eq_preset"] = preset
            self.state["eq_bands"] = bands
            self.state["eq_raw"] = p
            self.on_state("eq", (preset, bands))
        elif cmd == P.Cmd.GAMING_ENHANCEMENT and p:
            self.state["game"] = p[0] != 0
            self.on_state("game", p[0] != 0)
        elif cmd == P.Cmd.IN_EAR_DETECTION and p:
            self.state["in_ear"] = p[0] != 0
            self.on_state("in_ear", p[0] != 0)
        elif cmd == P.Cmd.ANC_TOUCH_CONTROL:
            items = P.decode_anc_touch(p)
            self.state["anc_touch"] = items
            self.on_state("anc_touch", items)
        elif cmd == P.Cmd.BASS_BOOST and p:
            self.state["bass"] = p[0] != 0
            self.on_state("bass", p[0] != 0)
        elif cmd == P.Cmd.SPATIAL_AUDIO and len(p) >= 2:
            self.state["spatial"] = (p[0] != 0, p[1])
            self.on_state("spatial", (p[0] != 0, p[1]))
        elif cmd == P.Cmd.VOLUME_ADAPTIVE and p:
            self.state["volume_adaptive"] = p[0] != 0
            self.on_state("volume_adaptive", p[0] != 0)
        elif cmd == P.Cmd.EXPERIMENT_WIND and p:
            self.state["wind"] = p[0] != 0
            self.on_state("wind", p[0] != 0)

    @staticmethod
    def _decode_eq(p: bytes) -> Tuple[Optional[int], List[dict]]:
        if not p:
            return None, []
        if len(p) == 1:
            return p[0], []
        slot = p[0]
        body = p[1:]
        bands: List[dict] = []
        # 常见格式：slot + N*9；或 slot + bandIndex + N*9
        if len(body) % 9 == 0:
            chunks = [body[i:i + 9] for i in range(0, len(body), 9)]
        elif len(body) >= 9 and (len(body) - 1) % 9 == 0:
            chunks = [body[i + 1:i + 10] for i in range(0, len(body) - 1, 9)]
        elif len(body) % 8 == 0:
            # 无滤波类型字节，补 0
            chunks = [body[i:i + 8] for i in range(0, len(body), 8)]
            chunks = [bytes([c[0], 0]) + c[1:] for c in chunks]
        else:
            return None, []
        for c in chunks:
            if len(c) < 9:
                continue
            try:
                freq = c[2] | (c[3] << 8)
                gain = int.from_bytes(c[4:6], "little", signed=True) / 100.0
                q = int.from_bytes(c[6:8], "little", signed=True) / 100.0
                bands.append({"slot": slot, "band": c[0], "filter": c[1],
                              "freq": freq, "gain": gain, "q": q})
            except Exception:
                continue
        return None, bands

    # ------------------------------------------------------------------
    # 功能封装
    # ------------------------------------------------------------------
    def set_noise(self, mode: int, level: int = 0) -> None:
        self.write(P.WriteCmd.NOISE_CONTROL, bytes([mode & 0xFF, level & 0xFF]))
        self.delayed_read(P.Cmd.NOISE_CONTROL)

    def set_tone(self, value: int) -> None:
        value = max(0, min(100, int(value)))
        self.write(P.WriteCmd.TONE_VOLUME, bytes([value]))
        self.delayed_read(P.Cmd.TONE_VOLUME)

    def set_codec(self, codec: int) -> None:
        self.write(P.WriteCmd.CODEC, bytes([codec & 0xFF]))
        self.delayed_read(P.Cmd.CODEC)

    def set_dual(self, on: bool) -> None:
        self.write(P.WriteCmd.DUAL_CONNECTION, bytes([1 if on else 0]))
        self.delayed_read(P.Cmd.DUAL_CONNECTION)

    def set_latency(self, on: bool) -> None:
        self.write(P.WriteCmd.LOW_LATENCY_MODE, bytes([1 if on else 0]))
        self.delayed_read(P.Cmd.LOW_LATENCY_MODE)
        self.delayed_read(P.Cmd.GAMING_ENHANCEMENT)

    def set_game(self, on: bool) -> None:
        self.write(P.WriteCmd.GAMING_ENHANCEMENT, bytes([1 if on else 0]))
        self.delayed_read(P.Cmd.GAMING_ENHANCEMENT)
        self.delayed_read(P.Cmd.EQUALIZER)
        self.delayed_read(P.Cmd.LOW_LATENCY_MODE)

    def set_in_ear(self, on: bool) -> None:
        self.write(P.WriteCmd.IN_EAR_DETECTION, bytes([1 if on else 0]))
        self.delayed_read(P.Cmd.IN_EAR_DETECTION)

    def set_wind(self, on: bool) -> None:
        self.write(P.WriteCmd.WIND_NOISE, bytes([1 if on else 0]))
        self.delayed_read(P.Cmd.EXPERIMENT_WIND)

    def set_bass(self, on: bool) -> None:
        self.write(P.WriteCmd.BASS_BOOST, bytes([1 if on else 0]))
        self.delayed_read(P.Cmd.BASS_BOOST)

    def set_volume_adaptive(self, on: bool) -> None:
        self.write(P.WriteCmd.VOLUME_ADAPTIVE, bytes([1 if on else 0]))
        self.delayed_read(P.Cmd.VOLUME_ADAPTIVE)

    def set_spatial(self, on: bool, mode: int = 0) -> None:
        self.write(P.WriteCmd.SPATIAL_AUDIO, bytes([1 if on else 0, mode & 0xFF]))
        self.delayed_read(P.Cmd.SPATIAL_AUDIO)

    def set_eq_preset(self, index: int) -> None:
        self.write(P.WriteCmd.EQUALIZER, bytes([index & 0xFF]))
        self.delayed_read(P.Cmd.EQUALIZER, 0.25)
        self.delayed_read(P.Cmd.GAMING_ENHANCEMENT, 0.3)

    def set_eq_band(self, slot: int, band: int, filter_type: int,
                    freq: int, gain: float, q: float) -> None:
        payload = bytes([
            slot & 0xFF, band & 0xFF, filter_type & 0xFF,
            freq & 0xFF, (freq >> 8) & 0xFF,
        ]) + int(round(gain * 100)).to_bytes(2, "little", signed=True) \
           + int(round(q * 100)).to_bytes(2, "little", signed=True)
        self.write(P.WriteCmd.EQUALIZER, payload)
        self.delayed_read(P.Cmd.EQUALIZER, 0.25)

    def set_touch(self, side: int, key_type: int, gesture: int, action: int) -> None:
        self.write(P.WriteCmd.TOUCH_CONTROL, bytes([side, key_type, gesture, action]))
        self.delayed_read(P.Cmd.TOUCH_CONTROLS, 0.22)

    def apply_touch_map(self, items: List[Tuple[int, int, int, int]]) -> None:
        def run():
            for it in items:
                if not self._connected:
                    return
                self.write(P.WriteCmd.TOUCH_CONTROL, bytes(it))
                time.sleep(0.14)
            time.sleep(0.2)
            if self._connected:
                self.send(P.Cmd.TOUCH_CONTROLS)
        threading.Thread(target=run, daemon=True).start()

    def set_anc_touch(self, items: List[Tuple[int, bool]]) -> None:
        self.write(P.WriteCmd.ANC_TOUCH_CONTROL, P.encode_anc_touch(items))
        self.delayed_read(P.Cmd.ANC_TOUCH_CONTROL, 0.22)

    def find_earbuds(self, start: bool) -> None:
        self.write(P.WriteCmd.FIND_EARBUDS, bytes([1 if start else 0]))

    def close(self) -> None:
        self.disconnect()
