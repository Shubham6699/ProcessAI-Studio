# Puts a private copy of Graphviz in <app>\tools\graphviz (no admin rights, no "Allow changes?" prompt).
# Called by install.bat (users never run this by hand). Uses the official Windows ZIP from graphviz.org's
# release server and checks its SHA-256 fingerprint before unpacking. Exit code 0 = dot.exe works.
param([Parameter(Mandatory = $true)][string]$AppDir)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # the progress bar makes downloads 10x slower in Windows PowerShell 5
$Version = '16.1.3'
$Url = "https://gitlab.com/api/v4/projects/4207231/packages/generic/graphviz-releases/$Version/windows_10_cmake_Release_Graphviz-$Version-win64.zip"
$Sha256 = '8713D2D0F19294C163D56650B8BF53F41030FC4308CE2389EFD075D818428573'

# Windows PowerShell 5 turns any text a program writes to stderr into an error; with 'Stop' that would abort the
# script, so programs (curl, tar, dot) run with 'Continue' and are judged by their exit code instead.
function Invoke-Native([scriptblock]$Block) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Block 2>&1 | Out-String } catch { $global:LASTEXITCODE = 1; '' } finally { $ErrorActionPreference = $old }
}

try {
    $app = (Resolve-Path -LiteralPath $AppDir).Path
    $tools = Join-Path $app 'tools'
    $target = Join-Path $tools 'graphviz'
    $dot = Join-Path $target 'bin\dot.exe'
    $tmp = Join-Path $tools '_download'
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null
    $zip = Join-Path $tmp 'graphviz.zip'

    # Download: PowerShell first, then Windows' own curl.exe (Windows 10 1803 and later).
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $ok = $false
    for ($try = 1; $try -le 3 -and -not $ok; $try++) {
        try {
            Invoke-WebRequest -Uri $Url -OutFile $zip -UseBasicParsing -TimeoutSec 300
            $ok = $true
        } catch {
            $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
            if (Test-Path -LiteralPath $curl) {
                $null = Invoke-Native { & $curl -L -s -f --retry 2 -o $zip $Url }
                if ($LASTEXITCODE -eq 0) { $ok = $true }
            }
            if (-not $ok) { Start-Sleep -Seconds 3 }
        }
    }
    if (-not $ok) { Write-Host '       Could not download Graphviz (no internet connection, or a firewall blocked gitlab.com).'; exit 1 }

    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
    if ($hash -ne $Sha256) { Write-Host '       The Graphviz download was damaged or changed (fingerprint check failed).'; exit 1 }

    # Unpack: Windows' own tar.exe is fast; Expand-Archive is the fallback.
    $unz = Join-Path $tmp 'unzipped'
    New-Item -ItemType Directory -Force -Path $unz | Out-Null
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    $unpacked = $false
    if (Test-Path -LiteralPath $tar) {
        $null = Invoke-Native { & $tar -xf $zip -C $unz }
        if ($LASTEXITCODE -eq 0) { $unpacked = $true }
    }
    if (-not $unpacked) {
        Remove-Item -LiteralPath $unz -Recurse -Force
        Expand-Archive -LiteralPath $zip -DestinationPath $unz -Force
    }
    $inner = Get-ChildItem -LiteralPath $unz -Directory | Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'bin\dot.exe') } | Select-Object -First 1
    if (-not $inner) { Write-Host '       The Graphviz download did not contain dot.exe.'; exit 1 }

    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
    Move-Item -LiteralPath $inner.FullName -Destination $target
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue

    # Prove it works: draw a tiny picture.
    $test = Join-Path $tools 'selftest.gv'
    Set-Content -LiteralPath $test -Value 'digraph { a -> b }' -Encoding Ascii
    $svg = Invoke-Native { & $dot -Tsvg $test }
    Remove-Item -LiteralPath $test -Force -ErrorAction SilentlyContinue
    if ($LASTEXITCODE -ne 0 -or $svg -notmatch '<svg') { Write-Host '       Graphviz was unpacked but does not run on this PC.'; exit 1 }
    exit 0
} catch {
    Write-Host ('       Graphviz download failed: ' + $_.Exception.Message)
    exit 1
}
