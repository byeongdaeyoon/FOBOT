@echo off
rem 1206 UprichShadowV2 - remove automatic start.
set "SU=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
if exist "%SU%\1206_UprichShadowV2_AutoStart.bat" del "%SU%\1206_UprichShadowV2_AutoStart.bat"
echo Auto start removed.
pause
