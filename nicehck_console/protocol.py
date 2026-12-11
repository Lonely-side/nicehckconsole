# -*- coding: utf-8 -*-
"""原道 OriG in 蓝牙耳机串口协议编解码。

帧格式（RFCOMM / SPP，自定义 UUID 0000a100-1000-8000-4e48-434b4354524c）::

    4E | LEN(LE16) | CRC_FLAG | CMD(LE16) | PAYLOAD... | [CRC16(LE16)]

* LEN = 3 + len(PAYLOAD)
* CRC_FLAG = 0 表示无校验；1 表示末尾带 CRC16/MODBUS（初值 0xFFFF，多项式 0xA001）
* 手机 App 发出的帧 CRC_FLAG 恒为 0，CRC 仅用于接收校验。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import List, Tuple

MAGIC = 0x4E
MAX_FRAME = 4096


class Cmd(IntEnum):
    """读 / 通知命令（耳机 -> 主机）。写命令在 WRITE_BASE 段。"""
    PROTOCOL_VERSION = 0x0001
    DEVICE_ID = 0x0002
    FIRMWARE_VERSION = 0x0003
    SERIAL_NUMBER = 0x0004
    BATTERY_STATUS = 0x0005
    HEADPHONE_STATUS = 0x0006

    NOISE_CONTROL = 0x0101
    TONE_VOLUME = 0x0102
    TOUCH_CONTROLS = 0x0103
    CODEC = 0x0104
    DUAL_CONNECTION = 0x0105
    LOW_LATENCY_MODE = 0x0106
    EQUALIZER = 0x0107
    GAMING_ENHANCEMENT = 0x0108
    IN_EAR_DETECTION = 0x0109
    ANC_TOUCH_CONTROL = 0x010A
    BASS_BOOST = 0x010B
    SPATIAL_AUDIO = 0x010C
    DUAL_DEVICE_STATUS = 0x010D
    VOLUME_ADAPTIVE = 0x010E
    EXPERIMENT_WIND = 0x01E1


class WriteCmd(IntEnum):
    """写命令（主机 -> 耳机）。数值由逆向 App 的 Lsv4 命令构造器得到。"""
    NOISE_CONTROL = 0x0201
    TONE_VOLUME = 0x0202
    TOUCH_CONTROL = 0x0203
    CODEC = 0x0204
    DUAL_CONNECTION = 0x0205
    LOW_LATENCY_MODE = 0x0206
    EQUALIZER = 0x0207
    GAMING_ENHANCEMENT = 0x0208
    IN_EAR_DETECTION = 0x0209
    ANC_TOUCH_CONTROL = 0x020A
    BASS_BOOST = 0x020B
    SPATIAL_AUDIO = 0x020C
    DUAL_DEVICE_STATUS = 0x020D
    VOLUME_ADAPTIVE = 0x020E
    WIND_NOISE = 0x02E1
    FIND_EARBUDS = 0x03A2


# 写命令 -> 对应的读命令，用于写后刷新
WRITE_TO_READ = {
    WriteCmd.NOISE_CONTROL: Cmd.NOISE_CONTROL,
    WriteCmd.TONE_VOLUME: Cmd.TONE_VOLUME,
    WriteCmd.TOUCH_CONTROL: Cmd.TOUCH_CONTROLS,
    WriteCmd.CODEC: Cmd.CODEC,
    WriteCmd.DUAL_CONNECTION: Cmd.DUAL_CONNECTION,
    WriteCmd.LOW_LATENCY_MODE: Cmd.LOW_LATENCY_MODE,
    WriteCmd.EQUALIZER: Cmd.EQUALIZER,
    WriteCmd.GAMING_ENHANCEMENT: Cmd.GAMING_ENHANCEMENT,
    WriteCmd.IN_EAR_DETECTION: Cmd.IN_EAR_DETECTION,
    WriteCmd.ANC_TOUCH_CONTROL: Cmd.ANC_TOUCH_CONTROL,
    WriteCmd.BASS_BOOST: Cmd.BASS_BOOST,
    WriteCmd.SPATIAL_AUDIO: Cmd.SPATIAL_AUDIO,
    WriteCmd.VOLUME_ADAPTIVE: Cmd.VOLUME_ADAPTIVE,
    WriteCmd.WIND_NOISE: Cmd.EXPERIMENT_WIND,
}


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


@dataclass
class Frame:
    cmd: int
    payload: bytes
    raw: bytes
    crc_ok: bool = True

    def __str__(self) -> str:
        return "cmd=0x%04X len=%d payload=%s" % (self.cmd, len(self.payload), self.payload.hex(" "))


def build_frame(cmd: int, payload: bytes = b"", with_crc: bool = False) -> bytes:
    """构造一帧。默认不带 CRC（与安卓 App 行为一致）。"""
    payload = bytes(payload)
    length = len(payload) + 3
    out = bytearray()
    out.append(MAGIC)
    out.append(length & 0xFF)
    out.append((length >> 8) & 0xFF)
    out.append(1 if with_crc else 0)
    out.append(cmd & 0xFF)
    out.append((cmd >> 8) & 0xFF)
    out.extend(payload)
    if with_crc:
        crc = crc16_modbus(bytes(out))
        out.append(crc & 0xFF)
        out.append((crc >> 8) & 0xFF)
    return bytes(out)


def parse_stream(buf: bytes) -> Tuple[List[Frame], bytes]:
    """从字节流中解析出所有完整帧，返回 (帧列表, 剩余字节)。"""
    frames: List[Frame] = []
    i = 0
    n = len(buf)
    while True:
        # 找帧头
        start = buf.find(bytes([MAGIC]), i)
        if start < 0:
            return frames, b""
        if n - start < 6:
            return frames, buf[start:]
        length = buf[start + 1] | (buf[start + 2] << 8)
        flag = buf[start + 3]
        if length < 3 or length > MAX_FRAME:
            i = start + 1
            continue
        has_crc = flag != 0
        total = 3 + length + (2 if has_crc else 0)
        if n - start < total:
            return frames, buf[start:]
        raw = buf[start:start + total]
        cmd = raw[4] | (raw[5] << 8)
        end = total - (2 if has_crc else 0)
        payload = raw[6:end]
        crc_ok = True
        if has_crc:
            want = raw[end] | (raw[end + 1] << 8)
            crc_ok = crc16_modbus(raw[:end]) == want
        if crc_ok:
            frames.append(Frame(cmd=cmd, payload=bytes(payload), raw=raw, crc_ok=True))
        i = start + total


# ---------------------------------------------------------------------------
# 枚举 / 中文标签
# ---------------------------------------------------------------------------

class NoiseMode(IntEnum):
    OFF = 0
    TRANSPARENCY = 1
    ANC = 2
    DEEP_ANC = 3
    EXPERIMENT_ANC = 16
    WIND_ANC = 17


NOISE_LABELS = {
    NoiseMode.OFF: "关闭",
    NoiseMode.TRANSPARENCY: "通透",
    NoiseMode.ANC: "降噪",
    NoiseMode.DEEP_ANC: "深度降噪",
    NoiseMode.WIND_ANC: "抗风噪",
    NoiseMode.EXPERIMENT_ANC: "实验性降噪",
}

class TouchSide(IntEnum):
    LEFT = 1
    RIGHT = 2

SIDE_LABELS = {TouchSide.LEFT: "左耳", TouchSide.RIGHT: "右耳"}

class Gesture(IntEnum):
    ONE_CLICK = 1
    DOUBLE_CLICK = 2
    TRIPLE_CLICK = 3
    LONG_PRESS = 5

GESTURE_LABELS = {
    Gesture.ONE_CLICK: "单击",
    Gesture.DOUBLE_CLICK: "双击",
    Gesture.TRIPLE_CLICK: "三击",
    Gesture.LONG_PRESS: "长按",
}

class TouchAction(IntEnum):
    NONE = 0
    PLAY_PAUSE = 1
    PREVIOUS = 2
    NEXT = 3
    ANC_SWITCH = 4
    VOLUME_DOWN = 5
    VOLUME_UP = 6
    GAME_MODE = 7
    VOICE_ASSISTANT = 8

TOUCH_ACTION_LABELS = {
    TouchAction.NONE: "无操作",
    TouchAction.PLAY_PAUSE: "播放/暂停",
    TouchAction.PREVIOUS: "上一曲",
    TouchAction.NEXT: "下一曲",
    TouchAction.ANC_SWITCH: "切换降噪模式",
    TouchAction.VOLUME_DOWN: "音量 -",
    TouchAction.VOLUME_UP: "音量 +",
    TouchAction.GAME_MODE: "游戏模式",
    TouchAction.VOICE_ASSISTANT: "语音助手",
}

class CodecType(IntEnum):
    AAC = 0
    LHDC = 1
    SBC = 2

CODEC_LABELS = {
    CodecType.AAC: "AAC",
    CodecType.LHDC: "LHDC",
    CodecType.SBC: "SBC",
}

# 设备配置里的 EQ 顺序：Pop, Balance, Rock, Natural, Fine Tune, Velvet Voice, Gaming
EQ_PRESETS = [
    (0, "悔恨之泪 (Pop)", 0),
    (1, "均衡中正 (Balance)", 0),
    (2, "欧美澎湃 (Rock)", 0),
    (3, "真律还原 (Natural)", 0),
    (5, "细腻佳音 (Fine Tune)", 407),
    (6, "温婉人声 (Velvet Voice)", 407),
    (4, "游戏优化 (Gaming)", 0),
]

ANC_CYCLE_MODES = [
    (0, "关闭"),
    (1, "通透"),
    (2, "降噪"),
]


def format_firmware(payload: bytes) -> Tuple[str, int]:
    """固件版本字节形如 08 04 -> 显示 4.08，数值 408。"""
    if len(payload) < 2:
        if len(payload) == 1:
            return "0.%02d" % payload[0], int(payload[0])
        return "?", 0
    major = payload[1]
    minor = payload[0]
    return "%d.%02d" % (major, minor), major * 100 + minor


def decode_touch(payload: bytes) -> List[Tuple[int, int, int, int]]:
    """4 字节一组：side, keyType, gesture, action。"""
    out = []
    for i in range(0, len(payload) - 3, 4):
        out.append((payload[i], payload[i + 1], payload[i + 2], payload[i + 3]))
    return out


def encode_touch(items: List[Tuple[int, int, int, int]]) -> bytes:
    out = bytearray()
    for side, key_type, gesture, action in items:
        out.extend([side & 0xFF, key_type & 0xFF, gesture & 0xFF, action & 0xFF])
    return bytes(out)


def decode_anc_touch(payload: bytes) -> List[Tuple[int, bool]]:
    out = []
    for i in range(0, len(payload) - 1, 2):
        out.append((payload[i], payload[i + 1] != 0))
    return out


def encode_anc_touch(items: List[Tuple[int, bool]]) -> bytes:
    out = bytearray()
    for mode, enabled in items:
        out.extend([mode & 0xFF, 1 if enabled else 0])
    return bytes(out)
