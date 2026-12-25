@echo off
cd /d "%~dp0"
rem BACKUP ONLY: use when the HTML cannot reach Binance directly. Starts local PowerShell server (localhost:8824) and opens the dashboard.
start "1225_Claude_U20_Server" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp01225_Claude_Unified20_Server.ps1"
