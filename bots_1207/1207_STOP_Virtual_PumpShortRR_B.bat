@echo off
rem STOP PumpShortRR_B (saves CSV and exits)
cd /d "%~dp0"
echo stop> "1207_Virtual_PumpShortRR_B_5M_ClimaxStop_SL20TP40_10x_Core3_Backtest14d_DailyCSV.STOP"
echo STOP signal sent.
timeout /t 3 >nul
