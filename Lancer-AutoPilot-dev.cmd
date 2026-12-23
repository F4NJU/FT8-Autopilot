@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
for %%D in ("FT8-AutoPilot" "WSJTX-AutoPilot") do (
  if not defined FT8_AUTOPILOT_APP_DIR if exist "%ProgramFiles%\%%~D\_internal\wsjtx-ap1\bin\wsjtx.exe" set "FT8_AUTOPILOT_APP_DIR=%ProgramFiles%\%%~D"
)
py -m wsjtx_autopilot.gui.app
