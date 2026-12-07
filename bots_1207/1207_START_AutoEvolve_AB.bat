@echo off
rem 1207 AutoEvolve A/B loop: starts champion bots, daily optimize, challenger test, promote/retire.
if "%~1"=="__run" goto main
cmd /k call "%~f0" __run
exit /b
:main
title 1207 AutoEvolve AB
cd /d "%~dp0"
if not exist "1207_AutoEvolve_AB_Loop_ChampChal_Safety.py" echo [ERROR] 1207_AutoEvolve_AB_Loop_ChampChal_Safety.py is not in this folder. && exit /b 1
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY python --version >nul 2>nul && set "PY=python"
if not defined PY echo [ERROR] Python not found. Install from python.org with "Add python.exe to PATH". && exit /b 1
%PY% "1207_AutoEvolve_AB_Loop_ChampChal_Safety.py"
echo.
echo AutoEvolve loop finished. Records: evolve_1207 folder
exit /b 0
