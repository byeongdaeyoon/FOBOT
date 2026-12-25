@echo off
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 http://localhost:8824/api/stop | Out-Null; 'Server stopped.' } catch { 'Server was not running.' }"
timeout /t 3 >nul
