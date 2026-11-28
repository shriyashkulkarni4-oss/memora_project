@echo off
echo Stopping Memoryhive (Memora)...
cd /d "%~dp0"
docker compose --env-file .env -f cml-memoryhive-build/runtime/docker-compose.full.yml stop
echo All Memoryhive services have stopped.
pause
