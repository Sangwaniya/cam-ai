@echo off
setlocal
title CamAI Surveillance Server
cd /d "%~dp0"

echo ===================================================
echo     CamAI - Perimeter Intrusion Detection System
echo ===================================================
echo.

if not exist ".venv\Scripts\activate.bat" goto :no_venv

echo Activating virtual environment...
call ".venv\Scripts\activate.bat"
echo [OK] Virtual environment activated successfully.

echo.
echo Starting CamAI server...
echo Web UI will be available at: http://localhost:8000
echo.
echo (Keep this window open. Press Ctrl+C to stop the server)
echo ===================================================
echo.

:: Automatically open browser once server starts (in background after 3s)
start "" powershell -WindowStyle Hidden -NoProfile -Command "Start-Sleep -Seconds 3; Start-Process 'http://localhost:8000'"

:: Launch FastAPI / Uvicorn server using the activated venv python
python app.py

if %errorlevel% neq 0 (
    echo.
    echo ===================================================
    echo [ERROR] Server exited with code %errorlevel%.
    echo Check the error messages above for details.
    echo ===================================================
    pause
)
goto :eof

:no_venv
echo [ERROR] Virtual environment not found in .venv!
echo This project requires the dependencies installed in .venv.
echo.
pause
exit /b 1
