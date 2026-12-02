@echo off
REM Baut eine eigenstaendige EXE nach dist\MusikazzV1M\
cd /d "%~dp0"
if not exist .venv call run.bat
.venv\Scripts\pip install pyinstaller
.venv\Scripts\pyinstaller --noconfirm --windowed --name MusikazzV1M --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 main.py
xcopy /E /I /Y presets dist\MusikazzV1M\presets
echo.
echo Fertig: dist\MusikazzV1M\MusikazzV1M.exe
pause
