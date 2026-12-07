@echo off
rem 1207 AutoEvolve: stop the loop and ALL A/B bots (champion and challenger). CSV is saved.
cd /d "%~dp0"
echo stop> "1207_AutoEvolve_AB_Loop_ChampChal_Safety.STOP"
for %%F in (1207_Virtual_*.py) do echo stop> "%%~nF.STOP"
for %%F in (1207_Virtual_*.py) do echo stop> "%%~nF_chal.STOP"
echo STOP signal sent to loop and all A/B bots.
timeout /t 5 >nul
