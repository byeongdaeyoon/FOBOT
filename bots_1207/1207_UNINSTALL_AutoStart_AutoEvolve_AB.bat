@echo off
rem 1207 AutoEvolve - remove automatic start.
set "F=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\1207_AutoEvolve_AB_AutoStart.bat"
if exist "%F%" del "%F%"
echo Auto start removed.
pause
