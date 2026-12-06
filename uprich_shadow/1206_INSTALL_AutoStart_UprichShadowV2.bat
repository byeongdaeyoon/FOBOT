@echo off
rem 1206 UprichShadowV2 - run automatically when Windows starts (optional).
setlocal
set "SU=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "ME=%~dp0"
> "%SU%\1206_UprichShadowV2_AutoStart.bat" (
  echo @echo off
  echo cd /d "%ME%"
  echo call "%ME%1206_START_Virtual_UprichShadowV2.bat"
)
if exist "%SU%\1206_UprichShadowV2_AutoStart.bat" (
  echo OK: bot will start automatically at Windows login.
  echo Remove: run 1206_UNINSTALL_AutoStart_UprichShadowV2.bat
) else (
  echo [ERROR] could not write to Startup folder.
)
pause
