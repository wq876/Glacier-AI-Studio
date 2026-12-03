@echo off
REM Thin wrapper: all logic lives in scripts\start_demo.py
REM Keep this file ASCII-only (cmd parses .bat with the console code page).
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
title Glacier AI Studio - Demo
set "PY=D:\Miniconda_3\envs\gee\python.exe"

if not exist "%PY%" (
  echo [ERROR] Python not found: %PY%
  echo         Edit PY at the top of start_demo.bat
  pause
  exit /b 1
)

"%PY%" "%~dp0scripts\start_demo.py"
echo.
pause
