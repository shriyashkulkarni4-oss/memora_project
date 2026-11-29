@echo off
echo Starting Memoryhive (Memora) with Temporal workflow engine...
cd /d "%~dp0"
docker compose --env-file .env -f cml-memoryhive-build/runtime/docker-compose.temporal.yml up -d
echo.
echo ========================================================
echo Memoryhive is up and running!
echo Frontend:     http://localhost:3000
echo Backend API:  http://localhost:8000/docs
echo Temporal UI:  http://localhost:8088
echo Adminer DB:   http://localhost:8089
echo MinIO UI:     http://localhost:9003
echo ========================================================
pause
