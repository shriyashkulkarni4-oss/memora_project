@echo off
setlocal enabledelayedexpansion

echo ========================================================
echo Starting Memoryhive (Memora) with Temporal Engine...
echo ========================================================
cd /d "%~dp0"

:: 1. Ensure .env exists
if not exist ".env" (
    if exist ".env.example" (
        echo [.env] Not found. Creating .env from .env.example...
        copy /y ".env.example" ".env" >nul
    ) else (
        echo [WARNING] No .env or .env.example found!
    )
)

:: 2. Check if Docker daemon is running
docker info >nul 2>&1
if !ERRORLEVEL! NEQ 0 (
    echo [Docker] Docker Desktop is not running.
    echo [Docker] Attempting to launch Docker Desktop automatically...

    if exist "%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe" (
        start "" "%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe"
    ) else if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
        start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
    ) else (
        echo [ERROR] Could not find Docker Desktop.exe in standard paths.
        echo Please start Docker Desktop from the Start menu and rerun start.bat.
        pause
        exit /b 1
    )

    echo [Docker] Waiting for Docker daemon to become ready - this may take up to 90 seconds...
    set /a RETRIES=0

    :WAIT_FOR_DOCKER
    timeout /t 5 /nobreak >nul
    docker info >nul 2>&1
    if !ERRORLEVEL! EQU 0 goto DOCKER_IS_READY

    set /a RETRIES+=5
    if !RETRIES! GEQ 90 (
        echo.
        echo [ERROR] Docker daemon did not respond within 90 seconds.
        echo Please ensure Docker Desktop is open and fully started, then run start.bat again.
        pause
        exit /b 1
    )
    echo [Docker] Still starting... !RETRIES!s elapsed
    goto WAIT_FOR_DOCKER
)

:DOCKER_IS_READY
echo [Docker] Engine is running and ready.
echo.
echo Starting all Memoryhive containers...
docker compose --env-file .env -f cml-memoryhive-build/runtime/docker-compose.temporal.yml up -d

if !ERRORLEVEL! NEQ 0 (
    echo.
    echo [ERROR] Failed to start containers via Docker Compose.
    pause
    exit /b !ERRORLEVEL!
)

echo.
echo ========================================================
echo Memoryhive is up and running!
echo Frontend:     http://localhost:3000
echo Backend API:  http://localhost:8000/docs
echo Temporal UI:  http://localhost:8088
echo Adminer DB:   http://localhost:8089
echo MinIO UI:     http://localhost:9001
echo ========================================================
echo.
pause
