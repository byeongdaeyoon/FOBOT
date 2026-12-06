@echo off
rem 1206 UprichShadowV2 START - double click. Works in any folder (C:\Auto_...).
setlocal
cd /d "%~dp0"
set "STEM=1206_Virtual_UprichShadowV2_SL20_BETrail_RevShadow_10x_Core3_LowAPI_DailyCSV"
if not exist "%STEM%.py" (
  echo [ERROR] %STEM%.py is not in this folder:
  echo         %CD%
  echo Put the .py file and this .bat in the same folder.
  pause
  exit /b 1
)
set "PY="
for %%P in ("py -3" "python" "python3") do (
  if not defined PY (
    %%~P -c "import sys; sys.exit(0 if sys.version_info>=(3,7) else 1)" >nul 2>nul && set "PY=%%~P"
  )
)
if not defined PY (
  echo [ERROR] Python 3.7+ not found.
  echo Install from https://www.python.org/downloads/ and check "Add python.exe to PATH".
  pause
  exit /b 1
)
if exist "%STEM%.lock" (
  echo Same bot may be running. Sending STOP and waiting 15 sec...
  echo stop> "%STEM%.STOP"
  timeout /t 15 /nobreak >nul
  if exist "%STEM%.STOP" del "%STEM%.STOP"
)
echo Starting %STEM%.py with %PY% ...
start "UprichShadowV2" cmd /k "chcp 65001>nul & mode con cols=110 lines=60 & set PYTHONIOENCODING=utf-8& %PY% %STEM%.py --run"
endlocal
