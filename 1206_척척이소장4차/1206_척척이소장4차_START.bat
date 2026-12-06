@echo off
chcp 65001 >nul
cd /d "%~dp0"
set CHUK_BASE=C:\AI팀
python "1206_척척이소장4차.py"
if errorlevel 1 pause
