@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在打包单文件 exe...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name NiceHCKConsole ^
  --icon "%~dp0app.ico" ^
  --version-file "%~dp0version_info.txt" ^
  --add-data "%~dp0nicehck_console\assets;nicehck_console\assets" ^
  --exclude-module PIL --exclude-module numpy --exclude-module pandas ^
  --exclude-module matplotlib --exclude-module PyQt5 --exclude-module PySide6 ^
  --exclude-module scipy --exclude-module pytest --exclude-module pygame ^
  --distpath "%~dp0dist" --workpath "%~dp0build" --specpath "%~dp0build" ^
  main.py
if errorlevel 1 (
    echo.
    echo 打包失败，请查看上面的错误信息。
    pause
    exit /b 1
)
echo.
echo 完成：dist\NiceHCKConsole.exe
pause
