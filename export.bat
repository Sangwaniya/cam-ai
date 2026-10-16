@echo off
setlocal
cd /d "%~dp0"

echo ===================================================
echo     CamAI - Software Export & Packaging Tool
echo ===================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found in .venv!
    echo Please set up .venv before exporting.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" export.py %*

if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Export failed with exit code %errorlevel%.
    pause
    exit /b %errorlevel%
)
