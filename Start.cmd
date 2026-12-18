@echo off
setlocal
rem Windows defines PUBLIC as the shared user folder. Let Compose read PUBLIC from .env.
set "PUBLIC="
cd /d "%~dp0"
if not exist .env copy /Y .env.example .env >nul
rem Read the effective configuration without printing credentials.
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; try { $raw=docker compose --profile online config --format json; if ($LASTEXITCODE -ne 0) {exit 2}; $cfg=ConvertFrom-Json -InputObject ($raw -join [Environment]::NewLine); $v=$cfg.services.sar.environment; if ($v.PUBLIC -eq '0') {exit 0}; if ($v.PUBLIC -ne '1') {Write-Host 'Set PUBLIC=0 or PUBLIC=1 in .env'; exit 2}; if (!$cfg.services.tunnel.environment.TUNNEL_TOKEN -or !$v.SFU_APP_ID -or !$v.SFU_SECRET -or $v.VIEW_PASSWORD.Length -lt 16 -or $v.VIEW_PASSWORD -match '[^ -~]') {Write-Host 'Check TUNNEL_TOKEN, SFU_APP_ID, SFU_SECRET and VIEW_PASSWORD (16+ printable ASCII characters) in .env'; exit 2}; exit 10 } catch {exit 2}"
set "mode=%errorlevel%"
if "%mode%"=="10" goto online
if "%mode%"=="0" goto local
echo Configuration error. Check Docker Desktop and .env.
if /i "%~1"=="--check" exit /b 1
pause
exit /b 1
:local
echo LOCAL - PUBLIC=0. Tunnel disabled. Edit .env to enable PUBLIC=1.
if /i "%~1"=="--check" exit /b 0
docker compose --profile online stop tunnel
if errorlevel 1 goto failure
docker compose up -d --build sar
if errorlevel 1 goto failure
goto waitWeb
:online
echo ONLINE - PUBLIC=1. Starting SAR and Cloudflare Tunnel.
if /i "%~1"=="--check" exit /b 0
docker compose --profile online up -d --build sar tunnel
if errorlevel 1 goto failure
:waitWeb
for %%i in (1 2 3) do if not exist "videos\%%i.mp4" echo Missing videos\%%i.mp4
for /l %%i in (1,1,45) do (
  curl.exe -s -o NUL --max-time 2 http://127.0.0.1:8080/ && goto ready
  timeout /t 2 /nobreak >nul
)
:failure
echo Startup failed. Check Docker Desktop and the service logs below.
docker compose --profile online logs --tail 20
pause
exit /b 1
:ready
start "" http://127.0.0.1:8080/
if "%mode%"=="0" exit /b 0
echo Checking Cloudflare Tunnel...
for /l %%i in (1,1,15) do (
  docker compose --profile online ps --status running --services tunnel | findstr /x "tunnel" >nul && goto running
  timeout /t 2 /nobreak >nul
)
goto failure
:running
docker compose --profile online logs --tail 80 tunnel 2>&1 | findstr /c:"Registered tunnel connection" >nul && exit /b 0
echo Tunnel container running. Check Healthy status in Cloudflare and verify the public URL.
docker compose --profile online logs --tail 10 tunnel
pause
