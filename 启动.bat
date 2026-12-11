@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
    echo.
    echo 没有找到 Python。请先安装 Python 3.9 或更高版本，并勾选 "Add python.exe to PATH"。
    echo.
    pause
    exit /b 1
)
echo 正在启动原道 OriG in 电脑控制台...
python main.py
if errorlevel 1 pause
