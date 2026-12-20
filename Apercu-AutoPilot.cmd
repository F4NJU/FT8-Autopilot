@echo off
setlocal
set "APP=%~dp0dist\WSJTX-AutoPilot"
if exist "%APP%\WSJTX-AutoPilot.exe" (
  start "Demo FT8 AutoPilot" /D "%APP%" "%APP%\WSJTX-AutoPilot.exe" --preview-ui
) else (
  cd /d "%~dp0"
  set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
  py -m wsjtx_autopilot.gui.app --preview-ui
)
endlocal
