@echo off
rem 1206 UprichShadowV2 STOP - saves and closes the bot.
echo stop> "%~dp0uprich_shadow_v2\1206_Virtual_UprichShadowV2_SL20_BETrail_RevShadow_10x_Core3_LowAPI_DailyCSV.STOP"
echo STOP signal sent. The bot saves CSV and exits within a few seconds.
timeout /t 3 >nul
