@echo off
rem Launcher: finds 10_* bot folder and starts 1225 Unified20 web dashboard (paper trading only)
for /d %%D in ("%~dp0..\10_*") do (
  if exist "%%~fD\1225_Claude_Unified20_WebDash\1225_START_Claude_Unified20_WebDash.bat" (
    call "%%~fD\1225_Claude_Unified20_WebDash\1225_START_Claude_Unified20_WebDash.bat"
    goto :eof
  )
)
echo Bot folder not found.
pause
