@echo off
setlocal
title ProcessAI Studio installer
cd /d "%~dp0"
set "APP=%~dp0"
set "VENV_PY=%~dp0.venv\Scripts\python.exe"

echo.
echo  ============================================================
echo   ProcessAI Studio installer
echo  ============================================================
echo   This sets everything up in this folder. The first install
echo   takes about 5-10 minutes. Windows may ask "Allow changes?"
echo   while Python or Graphviz are installed: click Yes.
echo  ============================================================
echo.

rem ---- 1. winget ---------------------------------------------------------------
echo [1/6] Checking winget (the Windows package installer) ...
where winget >nul 2>nul
if errorlevel 1 goto no_winget
echo        OK

rem ---- 2. Python 3.12 ----------------------------------------------------------
echo [2/6] Checking Python 3.12 ...
call :find_python
if defined PY goto have_python
echo        Not found. Installing Python 3.12 (Windows may ask "Allow changes?") ...
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto have_python
winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
call :find_python
if not defined PY goto python_failed
:have_python
echo        OK

rem ---- 3. Graphviz -------------------------------------------------------------
echo [3/6] Checking Graphviz (draws the flowcharts) ...
call :find_dot
if defined DOT goto have_dot
echo        Not found. Installing Graphviz (Windows may ask "Allow changes?") ...
winget install -e --id Graphviz.Graphviz --silent --accept-package-agreements --accept-source-agreements
call :find_dot
if not defined DOT goto graphviz_failed
:have_dot
echo        OK

rem ---- 4. App libraries in .venv ---------------------------------------------------
echo [4/6] Checking the app's private Python environment (.venv) ...
if not exist "%VENV_PY%" goto make_venv
"%VENV_PY%" -c "import streamlit, langgraph, processai" >nul 2>nul
if errorlevel 1 goto make_venv
echo        Already set up, checking for missing libraries ...
goto pip_install
:make_venv
if exist "%APP%.venv" echo        Repairing an incomplete environment ...
if exist "%APP%.venv" rmdir /s /q "%APP%.venv"
echo        Creating .venv ...
if defined PYLAUNCH goto venv_launcher
"%PY%" -m venv "%APP%.venv"
if errorlevel 1 goto venv_failed
goto pip_install
:venv_launcher
%PYLAUNCH% -m venv "%APP%.venv"
if errorlevel 1 goto venv_failed
:pip_install
echo        Installing app libraries. This is the slow part (5-10 minutes the first time) ...
"%VENV_PY%" -m pip install --disable-pip-version-check -q --upgrade pip
if errorlevel 1 goto pip_failed
"%VENV_PY%" -m pip install --disable-pip-version-check -r "%APP%requirements.txt"
if errorlevel 1 goto pip_failed
echo        OK

rem ---- 5. Desktop shortcut --------------------------------------------------------
echo [5/6] Creating the "ProcessAI Studio" desktop shortcut ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP%scripts\windows\make_shortcut.ps1" -AppDir "%APP%."
if errorlevel 1 echo        Could not create the shortcut. You can start the app with start.bat in this folder instead.
if not errorlevel 1 echo        OK

rem ---- 6. Self-check -----------------------------------------------------------
echo [6/6] Running a quick self-check ...
"%VENV_PY%" "%APP%scripts\selfcheck.py"
if errorlevel 1 goto selfcheck_failed

echo.
echo  ============================================================
echo   Done! Double-click "ProcessAI Studio" on your desktop.
echo   (Or double-click start.bat in this folder.)
echo  ============================================================
echo.
pause
exit /b 0

:find_python
rem Known install folders first: capturing a path printed by Python garbles non-English user names.
set "PY="
set "PYLAUNCH="
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY=%LocalAppData%\Programs\Python\Python312\python.exe"
if defined PY exit /b 0
if exist "%ProgramFiles%\Python312\python.exe" set "PY=%ProgramFiles%\Python312\python.exe"
if defined PY exit /b 0
py -3.12 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PYLAUNCH=py -3.12"
if defined PYLAUNCH set "PY=py"
if defined PY exit /b 0
python -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)" >nul 2>nul
if not errorlevel 1 set "PYLAUNCH=python"
if defined PYLAUNCH set "PY=python"
exit /b 0

:find_dot
set "DOT="
for /f "delims=" %%i in ('where dot 2^>nul') do if not defined DOT set "DOT=%%i"
if defined DOT exit /b 0
if exist "%ProgramFiles%\Graphviz\bin\dot.exe" set "DOT=%ProgramFiles%\Graphviz\bin\dot.exe"
if defined DOT exit /b 0
if exist "%ProgramFiles(x86)%\Graphviz\bin\dot.exe" set "DOT=%ProgramFiles(x86)%\Graphviz\bin\dot.exe"
exit /b 0

rem ---- errors ----------------------------------------------------------------------
:no_winget
set "MSG=winget (App Installer) is missing. Install 'App Installer' from the Microsoft Store (https://aka.ms/getwinget), then double-click install.bat again."
goto fail
:python_failed
set "MSG=Python 3.12 could not be installed. Check your internet connection and double-click install.bat again. If it keeps failing, install Python 3.12 from python.org."
goto fail
:graphviz_failed
set "MSG=Graphviz could not be installed. Check your internet connection and double-click install.bat again. If it keeps failing, install Graphviz from graphviz.org."
goto fail
:venv_failed
set "MSG=Could not create the .venv folder. Make sure this folder is not read-only (for example, unzip it into Documents) and try again."
goto fail
:pip_failed
set "MSG=Installing the app libraries failed. This usually means no internet connection. Connect and double-click install.bat again (finished steps are skipped)."
goto fail
:selfcheck_failed
set "MSG=The self-check failed (see the message above). Double-click install.bat again; if it keeps failing, please report the message above."
goto fail

:fail
echo.
echo  ============================================================
echo   Installation stopped.
echo  ============================================================
echo   %MSG%
echo.
pause
exit /b 1
