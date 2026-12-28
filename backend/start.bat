@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Sadra Backend
echo Starting Sadra backend...
python run.py
echo.
echo Backend stopped. Press any key to close.
pause >nul
