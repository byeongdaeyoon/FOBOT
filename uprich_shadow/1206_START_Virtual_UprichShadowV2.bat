@echo off
chcp 65001 >nul
cd /d %~dp0
rem 같은 파일이 이미 켜져 있으면 STOP 파일로 끄고 15초 기다린 뒤 다시 켭니다
if exist "1206_Virtual_UprichShadowV2_SL20_BETrail_RevShadow_10x_Core3_LowAPI_DailyCSV.lock" (
  echo stop> "1206_Virtual_UprichShadowV2_SL20_BETrail_RevShadow_10x_Core3_LowAPI_DailyCSV.STOP"
  timeout /t 15 >nul
)
start "1206_Virtual_UprichShadowV2_SL20_BETrail_RevShadow_10x_Core3_LowAPI_DailyCSV" cmd /k "mode con cols=110 lines=60 & python 1206_Virtual_UprichShadowV2_SL20_BETrail_RevShadow_10x_Core3_LowAPI_DailyCSV.py --run"
