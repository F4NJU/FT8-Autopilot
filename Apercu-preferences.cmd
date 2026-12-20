@echo off
setlocal
set "APP=%~dp0dist\WSJTX-AutoPilot"
start "Apercu des preferences" /D "%APP%" "%APP%\WSJTX-AutoPilot.exe" --preview-settings
endlocal
