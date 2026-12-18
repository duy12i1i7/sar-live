@echo off
setlocal
cd /d "%~dp0"
docker info >nul 2>&1
if errorlevel 1 (
  echo Start Docker Desktop with WSL 2 and Linux containers first.
  pause
  exit /b 1
)
if not exist .env copy /Y .env.example .env >nul
for %%i in (1 2 3) do if not exist "videos\%%i.mp4" echo Missing videos\%%i.mp4
findstr /x /c:"PUBLIC=1" .env >nul
if errorlevel 1 (
  docker compose --profile online stop tunnel
  docker compose up -d --build sar
) else (
  docker compose --profile online up -d --build
)
if errorlevel 1 goto failure
for /l %%i in (1,1,45) do (
  curl.exe -s -o NUL --max-time 2 http://127.0.0.1:8080/ && goto ready
  timeout /t 2 /nobreak >nul
)
:failure
docker compose --profile online logs --tail 25
pause
exit /b 1
:ready
start "" http://127.0.0.1:8080/
