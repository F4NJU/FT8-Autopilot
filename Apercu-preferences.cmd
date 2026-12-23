@echo off
setlocal
set "APP=%~dp0dist\FT8-AutoPilot"
start "Apercu des preferences" /D "%APP%" "%APP%\FT8-AutoPilot.exe" --preview-settings
endlocal
