@echo off
rem starts jarvis without a window, look for the icon by the clock
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0jarvis.py"
