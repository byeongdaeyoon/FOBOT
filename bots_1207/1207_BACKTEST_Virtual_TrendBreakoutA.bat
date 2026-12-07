@echo off
rem 1207 TrendBreakoutA 14-day backtest (run this first)
if "%~1"=="__run" goto main
cmd /k call "%~f0" __run
exit /b
:main
title TrendBreakoutA BACKTEST
cd /d "%~dp0"
if not exist "1207_Virtual_TrendBreakoutA_LS_15M_SL20TP40_BTCtrend_10x_Core3_Backtest14d_DailyCSV.py" echo [ERROR] 1207_Virtual_TrendBreakoutA_LS_15M_SL20TP40_BTCtrend_10x_Core3_Backtest14d_DailyCSV.py is not in this folder. Put .py and .bat together. && exit /b 1
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY python --version >nul 2>nul && set "PY=python"
if not defined PY echo [ERROR] Python not found. Install from python.org with "Add python.exe to PATH". && exit /b 1
%PY% "1207_Virtual_TrendBreakoutA_LS_15M_SL20TP40_BTCtrend_10x_Core3_Backtest14d_DailyCSV.py" --backtest
echo.
echo Finished. Results folder: csv_1207_TrendBreakoutA
exit /b 0
