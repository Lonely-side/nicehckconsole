@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在打包 onedir 快速版...
python -m PyInstaller --noconfirm --clean --onedir --windowed ^
  --name NiceHCKConsole ^
  --icon "%~dp0app.ico" ^
  --version-file "%~dp0version_info.txt" ^
  --add-data "%~dp0nicehck_console\assets;nicehck_console\assets" ^
  --exclude-module PIL --exclude-module numpy --exclude-module pandas ^
  --exclude-module matplotlib --exclude-module PyQt5 --exclude-module PySide6 ^
  --exclude-module scipy --exclude-module pytest --exclude-module pygame ^
  --distpath "%~dp0dist_fast" --workpath "%~dp0build_fast" --specpath "%~dp0build_fast" ^
  main.py
if errorlevel 1 (
    echo.
    echo 打包失败，请查看上面的错误信息。
    pause
    exit /b 1
)
echo.
echo 完成：dist_fast\NiceHCKConsole\NiceHCKConsole.exe
pause
