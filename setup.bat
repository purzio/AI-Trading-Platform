@echo off
REM ============================================================
REM  AI Trading Agent  -  one-time setup
REM  Installs Python dependencies. Run once after copying the
REM  project folder to a new computer.
REM ============================================================
setlocal
cd /d "%~dp0"

echo.
echo === AI Trading Agent setup ===
echo Project folder: %CD%
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not on PATH.
    echo         Install Python 3.10+ from https://www.python.org/downloads/
    echo         and make sure "Add Python to PATH" is checked.
    pause
    exit /b 1
)

python --version
echo.

REM ── TLS bundle sanitization ──────────────────────────────────────────
REM pip 24+ refuses to start if SSL_CERT_FILE / REQUESTS_CA_BUNDLE /
REM CURL_CA_BUNDLE / PIP_CERT point at a file that no longer exists
REM (e.g. a deleted virtualenv's certifi/cacert.pem). On Windows the
REM problem is usually one of these survives from an old venv shell.
REM
REM We clear them for THIS script only (setlocal scope), then point pip
REM at Python's installed certifi bundle via PIP_CERT. After that we run
REM all pip commands with --isolated so any rogue %APPDATA%\pip\pip.ini
REM is also ignored. None of this touches the user's permanent settings.
echo Sanitizing TLS environment for pip ...
if defined SSL_CERT_FILE       echo   was SSL_CERT_FILE      = "%SSL_CERT_FILE%"
if defined REQUESTS_CA_BUNDLE  echo   was REQUESTS_CA_BUNDLE = "%REQUESTS_CA_BUNDLE%"
if defined CURL_CA_BUNDLE      echo   was CURL_CA_BUNDLE     = "%CURL_CA_BUNDLE%"
if defined PIP_CERT            echo   was PIP_CERT           = "%PIP_CERT%"
set "SSL_CERT_FILE="
set "REQUESTS_CA_BUNDLE="
set "CURL_CA_BUNDLE="
set "PIP_CERT="

REM Find this Python's certifi bundle (if certifi is installed) and use it
REM explicitly. If certifi isn't there yet we still fall back to pip's
REM built-in certificate handling, which works as long as the env vars
REM above are cleared.
for /f "delims=" %%P in ('python -c "import importlib.util,sys; s=importlib.util.find_spec('certifi'); print(__import__('certifi').where()) if s else sys.exit(0)" 2^>nul') do set "PIP_CERT=%%P"
if defined PIP_CERT (
    echo   using certifi bundle: "%PIP_CERT%"
) else (
    echo   certifi not installed yet; using pip default CA handling
)
echo.

echo Upgrading pip...
python -m pip --isolated install --upgrade pip
if errorlevel 1 goto :fail

echo.
echo Removing legacy 'dotenv' stub package if present...
REM PyPI has two confusingly-named packages:
REM   - 'dotenv'        : an unrelated stub that does NOT ship `from dotenv import load_dotenv`
REM   - 'python-dotenv' : the real package the AI Agent module needs
REM Older copies of requirements.txt listed 'dotenv' by mistake. If the bad
REM one is installed on this machine it shadows python-dotenv and Step 5
REM crashes with `ModuleNotFoundError: No module named 'dotenv'`.
REM We uninstall it before the install step. -y suppresses the prompt;
REM the command succeeds even if 'dotenv' was never installed.
python -m pip --isolated uninstall -y dotenv >nul 2>&1

echo.
echo Installing required packages from requirements.txt ...
python -m pip --isolated install -r "%~dp0requirements.txt"
if errorlevel 1 goto :fail

echo.
echo Verifying python-dotenv is importable...
python -c "from dotenv import load_dotenv; print('  OK: python-dotenv is importable')"
if errorlevel 1 (
    echo.
    echo [ERROR] python-dotenv is still not importable after install.
    echo         Try manually: python -m pip uninstall -y dotenv python-dotenv
    echo                       python -m pip install python-dotenv
    pause
    exit /b 1
)

echo.
echo === Setup complete ===
echo You can now launch the orchestrator with run.bat
echo.
pause
exit /b 0

:fail
echo.
echo [ERROR] Setup failed. Check the messages above.
pause
exit /b 1
