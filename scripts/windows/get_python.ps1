# Installs Python 3.12 for the current user only (no admin rights) from python.org, when winget is missing or fails.
# Called by install.bat (users never run this by hand). Checks the installer's SHA-256 fingerprint before running it.
# Python goes to %LocalAppData%\Programs\Python\Python312, where install.bat looks first. Exit code 0 = installed.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Url = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe'
$Sha256 = '67B5635E80EA51072B87941312D00EC8927C4DB9BA18938F7AD2D27B328B95FB'

# Windows PowerShell 5 turns any text a program writes to stderr into an error; with 'Stop' that would abort the
# script, so programs (curl, tar, dot) run with 'Continue' and are judged by their exit code instead.
function Invoke-Native([scriptblock]$Block) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Block 2>&1 | Out-String } catch { $global:LASTEXITCODE = 1; '' } finally { $ErrorActionPreference = $old }
}

try {
    $exe = Join-Path $env:TEMP 'processai-python-3.12.10-amd64.exe'
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $ok = $false
    for ($try = 1; $try -le 3 -and -not $ok; $try++) {
        try {
            Invoke-WebRequest -Uri $Url -OutFile $exe -UseBasicParsing -TimeoutSec 300
            $ok = $true
        } catch {
            $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
            if (Test-Path -LiteralPath $curl) {
                $null = Invoke-Native { & $curl -L -s -f --retry 2 -o $exe $Url }
                if ($LASTEXITCODE -eq 0) { $ok = $true }
            }
            if (-not $ok) { Start-Sleep -Seconds 3 }
        }
    }
    if (-not $ok) { Write-Host '       Could not download Python (no internet connection, or a firewall blocked python.org).'; exit 1 }
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $Sha256) {
        Write-Host '       The Python download was damaged or changed (fingerprint check failed).'; exit 1
    }
    $switches = '/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Shortcuts=0 AssociateFiles=0'
    $p = Start-Process -FilePath $exe -ArgumentList $switches -Wait -PassThru
    Remove-Item -LiteralPath $exe -Force -ErrorAction SilentlyContinue
    if ($p.ExitCode -ne 0 -and $p.ExitCode -ne 3010) { Write-Host ('       The Python installer stopped with code ' + $p.ExitCode + '.'); exit 1 }
    exit 0
} catch {
    Write-Host ('       Python download failed: ' + $_.Exception.Message)
    exit 1
}
