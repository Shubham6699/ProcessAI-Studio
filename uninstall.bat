@echo off
setlocal
title Uninstall ProcessAI Studio
cd /d "%~dp0"
set "APP=%~dp0"
echo.
echo  This removes ProcessAI Studio's private Python environment (.venv)
echo  and the "ProcessAI Studio" desktop shortcut.
echo  Python and Graphviz stay installed, because other programs may use them.
echo  (A private Graphviz copy in this folder's "tools" goes when you delete the folder.)
echo.
choice /c YN /m "  Uninstall now"
if errorlevel 2 goto cancelled

echo  Stopping the app if it is running ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*streamlit*' -and $_.CommandLine -like ('*' + $env:APP + '*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"

echo  Removing .venv ...
if exist ".venv" rmdir /s /q ".venv"
echo  Removing the desktop shortcut ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$l = Join-Path ([Environment]::GetFolderPath('Desktop')) 'ProcessAI Studio.lnk'; if (Test-Path $l) { Remove-Item $l }"

echo.
echo  Done. You can now delete this folder.
echo  To remove the others too: Windows Settings, Apps, then uninstall Python 3.12 or Graphviz.
echo.
pause
exit /b 0

:cancelled
echo  Nothing was changed.
pause
exit /b 0
