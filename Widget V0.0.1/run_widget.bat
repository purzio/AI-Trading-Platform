@echo off
REM ============================================================
REM  Widget V0.0.1 - manual launcher
REM
REM  Use cases:
REM    run_widget.bat            -> ensure dashboard is up (orchestrator-style)
REM    run_widget.bat --status   -> report whether the dashboard is up
REM    run_widget.bat --stop     -> stop the dashboard process
REM    run_widget.bat --foreground  -> run the Flask server in this window
REM                                    (useful for debugging startup errors)
REM ============================================================
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not on PATH. Run setup.bat at the project root first.
    pause
    exit /b 1
)

if /I "%~1"=="--foreground" (
    python "%~dp0run_dashboard.py"
    pause
    exit /b %ERRORLEVEL%
)

python "%~dp0main.py" %*
endlocal
