@echo off
setlocal
rem Windows defines PUBLIC as the shared user folder. Let Compose read PUBLIC from .env.
set "PUBLIC="
cd /d "%~dp0"
if /i "%~1"=="--check-tunnel" goto tunnelCheck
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
:tunnelCheck
echo Checking Cloudflare Tunnel...
powershell.exe -NoProfile -NonInteractive -Command "$ids = docker compose --profile online ps -q tunnel; if ($LASTEXITCODE -ne 0 -or !$ids) {exit 2}; $state = docker inspect --format '{{.State.Status}}' $ids; if ($state -notcontains 'running') {exit 2}; $logs = docker compose --profile online logs --no-color --tail 150 tunnel 2>&1; if ($logs -match 'Registered tunnel connection') {exit 0}; exit 1"
if errorlevel 2 goto tunnelDown
if errorlevel 1 goto tunnelPending
echo Tunnel registered. For video check SAR logs for Cloudflare SFU connected.
exit /b 0
:tunnelPending
echo Tunnel container running. Registration not yet confirmed. Check Cloudflare dashboard.
if /i "%~1"=="--check-tunnel" exit /b 1
pause
exit /b 1
:tunnelDown
echo Unable to confirm tunnel container is running. SAR web is a separate service.
if /i "%~1"=="--check-tunnel" exit /b 2
docker compose --profile online ps -a
docker compose --profile online logs --tail 10 tunnel
pause
exit /b 2
