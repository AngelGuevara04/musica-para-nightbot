@echo off
cd /d "%~dp0"
echo Compilando MusicaParaNightbot.exe...
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --onefile --windowed --name "MusicaParaNightbot" --collect-all customtkinter --hidden-import yt_dlp --hidden-import segno --add-data "docs;docs" main.py
if errorlevel 1 (
    echo Error durante la compilacion.
    pause
    exit /b 1
)
echo.
echo Listo! Ejecutable generado en: dist\MusicaParaNightbot.exe
pause
