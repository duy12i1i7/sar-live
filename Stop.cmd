@echo off
cd /d "%~dp0"
docker compose --profile online down
if errorlevel 1 pause
