@echo off
cd /d "%~dp0"
python wso2_launcher.py start
if errorlevel 1 echo Startup failed. See the message above and integrations\wso2\README.md.
pause
