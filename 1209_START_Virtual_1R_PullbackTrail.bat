@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 1209 1R payoff virtual bot - stop old/same bot, then start new (no orders, no API key)
echo stop> 1209_1R.stop
echo Stopping previous 1209_1R bot (12 sec)...
timeout /t 12 /nobreak >nul
del 1209_1R.stop 2>nul
del 1209_1R.lock 2>nul
start "1209_1R_Virtual" cmd /k python 1209_Virtual_1R_Payoff_PullbackTrail_1H_BTCalign_RiskFixed_StepLock_TimeStop_Shadow.py --run
