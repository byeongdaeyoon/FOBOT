@echo off
cd /d %~dp0
echo stop> "1206_Virtual_UprichShadowV2_SL20_BETrail_RevShadow_10x_Core3_LowAPI_DailyCSV.STOP"
echo 저장 후 종료 신호를 보냈습니다.
timeout /t 3 >nul
