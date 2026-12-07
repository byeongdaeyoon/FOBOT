@echo off
rem STOP TrendBreakoutA (saves CSV and exits)
cd /d "%~dp0"
echo stop> "1207_Virtual_TrendBreakoutA_LS_15M_SL20TP40_BTCtrend_10x_Core3_Backtest14d_DailyCSV.STOP"
echo STOP signal sent.
timeout /t 3 >nul
