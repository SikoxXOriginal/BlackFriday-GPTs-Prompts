@echo off
REM Musikazz V1-M Control - Start (installiert beim ersten Mal die Abhaengigkeiten)
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv || (echo Python 3.10+ fehlt: https://www.python.org/downloads/ & pause & exit /b 1)
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\pip install -r requirements.txt
)
start "" .venv\Scripts\pythonw.exe main.py
