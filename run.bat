@echo off
REM ============================================================
REM  AI Trading Agent  -  launch the orchestrator GUI
REM  Edit configuration and start/stop the pipeline visually.
REM  Pass --no-gui as an argument to keep the legacy CLI loop.
REM ============================================================
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not on PATH.
    echo         Run setup.bat first, or install Python 3.10+.
    pause
    exit /b 1
)

python "%~dp0Main Orchestrator\mainOrchestrator.py" %*
if errorlevel 1 (
    echo.
    echo [ERROR] The orchestrator exited with an error.
    pause
)
endlocal
