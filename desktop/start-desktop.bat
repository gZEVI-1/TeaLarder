@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo Создайте окружение: python -m venv .venv ^&^& .venv\Scripts\pip install -r desktop\requirements.txt
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m desktop
