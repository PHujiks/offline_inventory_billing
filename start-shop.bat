@echo off
REM Run from source on Windows (needs Python 3.10+). Most shops should use ClothShop.exe instead.
cd /d %~dp0
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\pip install -r requirements.txt
)
.venv\Scripts\python run.py
pause
