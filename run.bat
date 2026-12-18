@echo off
REM AI Image Generator: one command. Double-click, or:  run   /  run -Stop  /  run -Restart
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
if errorlevel 1 pause
