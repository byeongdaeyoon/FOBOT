@echo off
cd /d "%~dp0"
rem 1225 Claude Unified20 virtual futures web dashboard - starts local server (PowerShell, no Python) and opens the browser
rem Paper trading only. No orders, no API key. Keep the server window and the browser tab open.
start "1225_Claude_U20_Server" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp01225_Claude_Unified20_Server.ps1"
