@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Missing local Python environment. See docs\RESEARCH_V084.md.
  pause
  exit /b 1
)
set "PYTHONDONTWRITEBYTECODE=1"
set "MPLCONFIGDIR=%CD%\outputs\v084\mpl"
".venv\Scripts\python.exe" -m market_structure_lab.readiness_v084 --study --open %*
set "result=%errorlevel%"
if not "%result%"=="0" pause
exit /b %result%
