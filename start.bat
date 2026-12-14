@echo off
setlocal
cd /d "%~dp0"
set "APP=%~dp0"
set "VENV_PY=%~dp0.venv\Scripts\python.exe"
set "PORT=8501"

rem Re-open this window minimized (the desktop shortcut already starts it minimized).
if "%PROCESSAI_MINIMIZED%"=="1" goto run
set "PROCESSAI_MINIMIZED=1"
start "ProcessAI Studio" /min "%~f0"
exit /b 0

:run
title ProcessAI Studio
echo.
echo  ============================================================
echo   Keep this window open while using ProcessAI Studio. Close it to stop the app.
echo  ============================================================
echo.
if not exist "%VENV_PY%" goto not_installed

rem Already running? Just open the browser again.
netstat -ano | findstr /r /c:"127.0.0.1:%PORT% .*LISTENING" >nul
if not errorlevel 1 goto already_running

rem Graphviz may not be on PATH right after installing it. The app's own copy (tools\graphviz) comes first.
if exist "%ProgramFiles%\Graphviz\bin\dot.exe" set "PATH=%ProgramFiles%\Graphviz\bin;%PATH%"
if exist "%APP%tools\graphviz\bin\dot.exe" set "PATH=%APP%tools\graphviz\bin;%PATH%"

echo  Starting ProcessAI Studio ... your browser opens in a few seconds.
echo  Address: http://localhost:%PORT%
start "" /b powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%APP%scripts\windows\open_browser.ps1" -Port %PORT%
"%VENV_PY%" -m streamlit run "%APP%app.py" --server.address 127.0.0.1 --server.port %PORT% --server.headless true --browser.gatherUsageStats false
echo.
echo  ProcessAI Studio has stopped.
pause
exit /b 0

:already_running
echo  ProcessAI Studio is already running. Opening it in your browser ...
start "" http://localhost:%PORT%
timeout /t 3 /nobreak >nul
exit /b 0

:not_installed
echo  ProcessAI Studio is not installed yet.
echo  Double-click install.bat in this folder first.
echo.
pause
exit /b 1
