# -*- coding: utf-8 -*-
"""命令行控制工具（可选）：python cli.py status / anc anc ..."""
from __future__ import annotations

import argparse
import sys
import time

from nicehck_console import protocol as P
from nicehck_console.device import NicehckDevice
from nicehck_console.discovery import find_origin_devices, find_rfcomm_channel

NOISE_NAMES = {
    "off": P.NoiseMode.OFF, "transparency": P.NoiseMode.TRANSPARENCY,
    "anc": P.NoiseMode.ANC, "deep": P.NoiseMode.DEEP_ANC,
    "wind": P.NoiseMode.WIND_ANC, "experimental": P.NoiseMode.EXPERIMENT_ANC,
}


def make_device(args) -> NicehckDevice:
    addr = args.address
    if not addr:
        origins = find_origin_devices()
        if not origins:
            print("未找到已配对的 OriG in，请先用 --address 指定地址。")
            sys.exit(2)
        addr = origins[0][0]
    ch = args.channel or find_rfcomm_channel(addr)
    d = NicehckDevice(addr, ch, on_log=lambda s: print(s) if args.verbose else None)
    d.connect()
    return d


def print_state(d: NicehckDevice):
    s = d.state
    print("协议版本 : %s" % ("%d.%d" % s["protocol"] if s["protocol"] else "?"))
    print("固件版本 : %s" % s["firmware"])
    print("设备 ID  : %s" % s["device_id"])
    print("序列号   : %s" % s["serial"])
    b = s["battery"]
    print("电量     : 左 %s%% / 右 %s%% / 盒 %s%%" % b)
    n = s["noise"]
    print("降噪     : %s (mode=%s level=%s)" % (P.NOISE_LABELS.get(n[0], n[0]), n[0], n[1]))
    print("提示音量 : %s" % s["tone"])
    print("编码     : %s" % P.CODEC_LABELS.get(s["codec"], s["codec"]))
    print("EQ 预设  : %s" % s["eq_preset"])
    print("游戏模式 : %s" % s["game"])
    print("低延迟   : %s" % s["latency"])
    print("双连接   : %s" % s["dual"])
    print("入耳检测 : %s" % s["in_ear"])
    print("抗风噪   : %s" % s["wind"])
    print("触控     : %s" % s["touch"])
    print("降噪循环 : %s" % s["anc_touch"])


def main():
    ap = argparse.ArgumentParser(description="原道 OriG in 命令行控制")
    ap.add_argument("--address", help="耳机蓝牙地址，默认自动查找")
    ap.add_argument("--channel", type=int, help="RFCOMM 通道，默认自动检测")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="action", required=True)

    sub.add_parser("status", help="读取全部状态")
    p = sub.add_parser("watch", help="持续显示电量")
    p.add_argument("--interval", type=float, default=5.0)

    p = sub.add_parser("anc", help="设置降噪模式")
    p.add_argument("mode", choices=list(NOISE_NAMES.keys()) + ["0", "1", "2", "3", "16", "17"])
    p.add_argument("--level", type=int, default=0)

    p = sub.add_parser("tone", help="设置提示音量 0-100")
    p.add_argument("value", type=int)

    p = sub.add_parser("eq", help="设置 EQ 预设索引")
    p.add_argument("index", type=int)

    p = sub.add_parser("codec", help="设置编码：0=AAC 1=LHDC 2=SBC")
    p.add_argument("value", type=int, choices=[0, 1, 2])

    for name in ("game", "latency", "dual", "inear", "wind"):
        p = sub.add_parser(name, help="开/关")
        p.add_argument("value", choices=["on", "off"])

    p = sub.add_parser("find", help="查找耳机")
    p.add_argument("value", choices=["start", "stop"])

    p = sub.add_parser("touch", help="设置单个触控映射")
    p.add_argument("side", type=int, choices=[1, 2], help="1=左耳 2=右耳")
    p.add_argument("gesture", type=int, choices=[1, 2, 3, 5], help="1单击 2双击 3三击 5长按")
    p.add_argument("action", type=int, help="0无 1播放 2上一曲 3下一曲 4降噪 5音量- 6音量+ 7游戏 8语音")

    p = sub.add_parser("raw", help="发送原始命令")
    p.add_argument("text", nargs="+")

    args = ap.parse_args()
    d = make_device(args)
    try:
        if args.action == "status":
            d.refresh_all()
            time.sleep(2.5)
            print_state(d)
        elif args.action == "watch":
            while True:
                d.read(P.Cmd.BATTERY_STATUS)
                time.sleep(0.6)
                b = d.state["battery"]
                print("电量 左 %s%% / 右 %s%% / 盒 %s%%" % b, flush=True)
                time.sleep(max(0.5, args.interval))
        elif args.action == "anc":
            mode = NOISE_NAMES.get(args.mode) if args.mode in NOISE_NAMES else int(args.mode)
            d.set_noise(int(mode), args.level)
            time.sleep(0.5)
            print("降噪已设置为", P.NOISE_LABELS.get(int(mode), mode))
        elif args.action == "tone":
            d.set_tone(args.value)
        elif args.action == "eq":
            d.set_eq_preset(args.index)
        elif args.action == "codec":
            d.set_codec(args.value)
        elif args.action == "game":
            d.set_game(args.value == "on")
        elif args.action == "latency":
            d.set_latency(args.value == "on")
        elif args.action == "dual":
            d.set_dual(args.value == "on")
        elif args.action == "inear":
            d.set_in_ear(args.value == "on")
        elif args.action == "wind":
            d.set_wind(args.value == "on")
        elif args.action == "find":
            d.find_earbuds(args.value == "start")
        elif args.action == "touch":
            d.set_touch(args.side, 1, args.gesture, args.action)
        elif args.action == "raw":
            d.raw_send(" ".join(args.text))
        time.sleep(0.5)
    finally:
        d.disconnect()


if __name__ == "__main__":
    main()
