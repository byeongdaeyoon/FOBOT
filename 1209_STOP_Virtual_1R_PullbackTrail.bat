@echo off
cd /d "%~dp0"
rem 1209 1R payoff virtual bot - save and stop (within 10 sec)
echo stop> 1209_1R.stop
echo STOP signal sent. The bot saves and exits within 10 seconds.
timeout /t 5 >nul
