@echo off
REM Start the control panel (web dashboard) for the confidence-gated agent.
REM Opens at http://127.0.0.1:8765 - localhost only, no network needed.
REM Needs Python 3 only, no extra packages.
cd /d "%~dp0"
python dashboard.py %*

REM Prefer the command line instead? Run the demo flow without the panel:
REM   python main.py --auto-review
