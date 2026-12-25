@echo off
rem 1225 Claude Unified20 - opens the HTML dashboard directly (no server, no Python). Paper trading only.
rem Prefers Microsoft Edge (folder auto-save works in Edge/Chrome). Keep the tab open.
start "" msedge "%~dp01225_Claude_Unified20_WebDash.html" 2>nul || start "" "%~dp01225_Claude_Unified20_WebDash.html"
