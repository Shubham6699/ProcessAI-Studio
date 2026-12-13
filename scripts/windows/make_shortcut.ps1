# Creates the "ProcessAI Studio" desktop shortcut. Called by install.bat (users never run this by hand).
param([Parameter(Mandatory = $true)][string]$AppDir)
$ErrorActionPreference = 'Stop'
$app = (Resolve-Path -LiteralPath $AppDir).Path
$desktop = [Environment]::GetFolderPath('Desktop')   # also correct when OneDrive moves the Desktop
$link = Join-Path $desktop 'ProcessAI Studio.lnk'
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($link)
$s.TargetPath = Join-Path $app 'start.bat'
$s.WorkingDirectory = $app
$s.IconLocation = (Join-Path $app 'assets\processai.ico') + ',0'
$s.WindowStyle = 7   # minimized
$s.Description = 'Start ProcessAI Studio'
$s.Save()
Write-Host "       Shortcut: $link"
