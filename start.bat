@echo off
echo Starting Memoryhive (Memora)...
cd /d "%~dp0"
docker compose --env-file .env -f cml-memoryhive-build/runtime/docker-compose.full.yml up -d
echo.
echo ========================================================
echo Memoryhive is up and running!
echo Frontend:    http://localhost:3000
echo Backend API: http://localhost:8000/docs
echo ========================================================
pause
