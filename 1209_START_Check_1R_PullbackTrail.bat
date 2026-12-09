@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 1209 check run: past 30 days 1H backtest (no orders, no API key). Takes 2-5 min first time.
python 1209_Virtual_1R_Payoff_PullbackTrail_1H_BTCalign_RiskFixed_StepLock_TimeStop_Shadow.py --check --days 30
echo.
echo Result saved: 1209_1R_check_report.txt / 1209_1R_check_trades.csv
pause
