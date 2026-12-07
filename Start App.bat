@echo off
setlocal
title InvoicePilot AI
cd /d "%~dp0"

echo.
echo  InvoicePilot AI - starting with Docker
echo  -------------------------------------

where docker >nul 2>nul
if errorlevel 1 (
  echo  Docker Desktop is required: https://www.docker.com/products/docker-desktop/
  pause
  exit /b 1
)
docker info >nul 2>nul
if errorlevel 1 (
  echo  Docker is installed but not running. Start Docker Desktop, then run this file again.
  pause
  exit /b 1
)

if not exist ".env" (
  echo  Creating .env with random secrets...
  powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$r = { $b = New-Object byte[] 32; [Security.Cryptography.RNGCryptoServiceProvider]::new().GetBytes($b); ([BitConverter]::ToString($b) -replace '-','').ToLower() };" ^
    "Set-Content -Path .env -Encoding ascii -Value @(('JWT_SECRET_KEY=' + (& $r)), ('POSTGRES_PASSWORD=' + (& $r)), 'IP_PORT=8096')"
)

findstr /r /c:"^JWT_SECRET_KEY=.* POSTGRES_PASSWORD=" .env >nul 2>nul
if not errorlevel 1 (
  echo  Note: this .env was written on one line by an older version of this script, so the
  echo  database uses the default password. To regenerate it: docker compose down -v ^(deletes
  echo  all InvoicePilot data^), delete .env, then run this file again.
)

set "IP_PORT=8096"
for /f "tokens=1,2 delims==" %%A in ('findstr /b "IP_PORT=" .env') do set "IP_PORT=%%B"

echo  Building and starting containers (the first run takes a few minutes)...
docker compose up -d --build
if errorlevel 1 (
  echo  Docker Compose failed. See the messages above.
  pause
  exit /b 1
)

echo  Waiting for the app to become ready...
set /a tries=0
:wait
set /a tries+=1
powershell -NoProfile -Command "try { (Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 http://127.0.0.1:%IP_PORT%/api/health/ready).StatusCode } catch { exit 1 }" >nul 2>nul
if not errorlevel 1 goto ready
if %tries% GEQ 60 (
  echo  The app did not become ready. Check: docker compose logs app
  pause
  exit /b 1
)
timeout /t 2 /nobreak >nul
goto wait

:ready
echo.
echo  InvoicePilot AI is running at http://localhost:%IP_PORT%
echo  Stop it with:  docker compose down
start "" "http://localhost:%IP_PORT%"
pause
