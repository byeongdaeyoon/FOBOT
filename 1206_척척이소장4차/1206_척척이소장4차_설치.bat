@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/2] PySide6 설치
python -m pip install -r requirements.txt
echo [2/2] 시험 실행 (4-A 뼈대 + 봇 성적)
python -m unittest tests.test_4a tests.test_bot_report
pause
