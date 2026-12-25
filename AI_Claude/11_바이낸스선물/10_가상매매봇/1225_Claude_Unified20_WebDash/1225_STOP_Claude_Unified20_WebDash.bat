@echo off
rem 1225 Claude Unified20 - stop local server (browser state is kept; reopen with START)
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 http://localhost:8824/api/stop | Out-Null; 'Server stopped.' } catch { 'Server was not running.' }"
timeout /t 3 >nul
