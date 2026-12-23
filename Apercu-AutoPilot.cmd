@echo off
setlocal
set "APP=%~dp0dist\FT8-AutoPilot"
if exist "%APP%\FT8-AutoPilot.exe" (
  start "Demo FT8 AutoPilot" /D "%APP%" "%APP%\FT8-AutoPilot.exe" --preview-ui
) else (
  cd /d "%~dp0"
  set "PYTHONPATH=%~dp0src;%PYTHONPATH%"
  py -m wsjtx_autopilot.gui.app --preview-ui
)
endlocal
