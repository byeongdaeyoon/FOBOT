@echo off
rem 1207 AutoEvolve - start automatically at Windows login (optional).
set "SU=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "F=%SU%\1207_AutoEvolve_AB_AutoStart.bat"
> "%F%" echo @echo off
>> "%F%" echo cd /d "%~dp0"
>> "%F%" echo call "%~dp01207_START_AutoEvolve_AB.bat"
if exist "%F%" echo OK: AutoEvolve will start at Windows login. Remove: 1207_UNINSTALL_AutoStart_AutoEvolve_AB.bat
if not exist "%F%" echo [ERROR] could not write to Startup folder.
pause
