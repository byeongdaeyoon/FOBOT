@echo off
rem 1207 Optimizer for bot A and B (walk-forward, 30 days, cache). Run this, then BACKTEST/START bots.
if "%~1"=="__run" goto main
cmd /k call "%~f0" __run
exit /b
:main
title 1207 OPTIMIZE A B
cd /d "%~dp0"
if not exist "1207_Optimizer_WalkForward_AB_30d_Cache.py" echo [ERROR] 1207_Optimizer_WalkForward_AB_30d_Cache.py is not in this folder. && exit /b 1
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY python --version >nul 2>nul && set "PY=python"
if not defined PY echo [ERROR] Python not found. && exit /b 1
%PY% "1207_Optimizer_WalkForward_AB_30d_Cache.py" --days 30
echo.
echo Finished. Report: 1207_Optimizer_report.txt
exit /b 0
