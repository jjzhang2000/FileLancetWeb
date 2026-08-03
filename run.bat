@echo off
chcp 65001 >nul
echo ========================================
echo   FileLancetWeb
echo ========================================
echo.

set "ROOT=%~dp0"

echo [1/2] Starting backend...
start "" /min cmd /c "cd /d "%ROOT%backend" && python -m uvicorn app.main:app --host 127.0.0.1 --port 8000"

echo [2/2] Starting frontend...
start "" /min cmd /c "cd /d "%ROOT%frontend" && npm run dev"

echo Waiting for server...
timeout /t 5 /nobreak >nul

echo Opening browser...
start http://localhost:5173

echo.
echo Server running at http://localhost:5173
echo Press any key to close this window (servers will keep running).
pause >nul
