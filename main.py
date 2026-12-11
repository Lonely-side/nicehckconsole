# -*- coding: utf-8 -*-
"""原道 OriG in 电脑控制台 - 启动入口。"""
import os
import sys


def _enable_dpi_awareness():
    """避免 Windows 125%/150% 缩放下 Tk 窗口被裁切。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # SYSTEM_DPI_AWARE
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _write_crash(exc):
    import traceback
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    try:
        with open(os.path.join(_base_dir(), "error.log"), "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            0, "程序启动失败，详细信息已写入 error.log。\n\n" + str(exc)[:500],
            "NiceHCK Console", 0x10)
    except Exception:
        pass


_enable_dpi_awareness()

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    from nicehck_console.gui import App
    if "--selftest" in sys.argv:
        app = App(auto_connect=False, start_minimized=False)
        app.update_idletasks()
        app.update()
        msg = "GUI selftest OK: %dx%d (screen %dx%d)" % (
            app.winfo_width(), app.winfo_height(),
            app.winfo_screenwidth(), app.winfo_screenheight())
        try:
            print(msg)
        except Exception:
            pass
        try:
            with open(os.path.join(_base_dir(), "selftest.txt"), "w", encoding="utf-8") as f:
                f.write(msg + "\n")
        except Exception:
            pass
        app.destroy()
        return
    app = App(start_minimized=("--minimized" in sys.argv))
    app.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        _write_crash(exc)
