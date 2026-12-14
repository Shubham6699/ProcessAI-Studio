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
echo   takes about 5-10 minutes and needs an internet connection.
echo   If Windows asks "Allow changes?", click Yes.
echo  ============================================================
echo.

rem ---- 1. winget (optional) ---------------------------------------------------------
rem winget is only a helper: without it, or when it fails, Python and Graphviz are downloaded directly.
echo [1/6] Checking winget (the Windows package installer) ...
set "HAVE_WINGET="
where winget >nul 2>nul
if not errorlevel 1 set "HAVE_WINGET=1"
if defined HAVE_WINGET echo        OK
if not defined HAVE_WINGET echo        Not available. That is fine: Python and Graphviz will be downloaded directly.

rem ---- 2. Python 3.12 ----------------------------------------------------------
echo [2/6] Checking Python 3.12 ...
call :find_python
if defined PY goto have_python
if not defined HAVE_WINGET goto python_direct
echo        Not found. Installing Python 3.12 with winget ...
winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto have_python
winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
call :find_python
if defined PY goto have_python
echo        winget did not work. Trying a direct download from python.org instead ...
:python_direct
echo        Downloading Python 3.12 from python.org (just for you, no admin needed) ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP%scripts\windows\get_python.ps1"
call :find_python
if not defined PY goto python_failed
:have_python
echo        OK

rem ---- 3. Graphviz -------------------------------------------------------------
rem First choice: a private copy inside this folder (no admin rights, no installer that can crash).
rem Second choice: winget. If both fail the app still works; only PDF/SVG/PNG flowchart export is missing.
echo [3/6] Checking Graphviz (draws the flowcharts) ...
set "NO_GRAPHVIZ="
call :find_dot
if defined DOT goto have_dot
echo        Not found. Downloading Graphviz into this folder (no admin needed) ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%APP%scripts\windows\get_graphviz.ps1" -AppDir "%APP%."
call :find_dot
if defined DOT goto have_dot
if not defined HAVE_WINGET goto no_graphviz
echo        Trying winget instead (Windows may ask "Allow changes?") ...
winget install -e --id Graphviz.Graphviz --silent --accept-package-agreements --accept-source-agreements
call :find_dot
if defined DOT goto have_dot
:no_graphviz
set "NO_GRAPHVIZ=1"
set "PROCESSAI_ALLOW_NO_GRAPHVIZ=1"
echo        WARNING: Graphviz could not be set up. The installation continues:
echo        the app works, but PDF/SVG/PNG flowchart downloads stay off until
echo        you double-click install.bat again with a working internet connection.
goto graphviz_done
:have_dot
echo        OK
:graphviz_done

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
rem (a failed pip update is harmless: the next line works with the bundled pip too)
"%VENV_PY%" -m pip install --disable-pip-version-check -r "%APP%requirements.txt"
if errorlevel 1 goto pip_retry
goto pip_done
:pip_retry
echo        A download was interrupted. Trying once more ...
"%VENV_PY%" -m pip install --disable-pip-version-check --retries 10 --timeout 60 -r "%APP%requirements.txt"
if errorlevel 1 goto pip_failed
:pip_done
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
if defined NO_GRAPHVIZ echo   Note: PDF/SVG/PNG flowchart downloads are off (Graphviz is missing).
if defined NO_GRAPHVIZ echo   Run install.bat again later to add Graphviz; nothing else is redone.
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
if exist "%APP%tools\graphviz\bin\dot.exe" set "DOT=%APP%tools\graphviz\bin\dot.exe"
if defined DOT exit /b 0
for /f "delims=" %%i in ('where dot 2^>nul') do if not defined DOT set "DOT=%%i"
if defined DOT exit /b 0
if exist "%ProgramFiles%\Graphviz\bin\dot.exe" set "DOT=%ProgramFiles%\Graphviz\bin\dot.exe"
if defined DOT exit /b 0
if exist "%ProgramFiles(x86)%\Graphviz\bin\dot.exe" set "DOT=%ProgramFiles(x86)%\Graphviz\bin\dot.exe"
exit /b 0

rem ---- errors ----------------------------------------------------------------------
:python_failed
set "MSG=Python 3.12 could not be installed (winget and the direct download both failed). Check your internet connection and double-click install.bat again. If it keeps failing, install Python 3.12 from python.org, then run install.bat again."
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
