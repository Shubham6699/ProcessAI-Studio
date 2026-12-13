# Waits until ProcessAI Studio answers on this computer, then opens it in the default browser. Called by start.bat.
param([int]$Port = 8501)
for ($i = 0; $i -lt 120; $i++) {
    try {
        Invoke-WebRequest -Uri "http://127.0.0.1:$Port/_stcore/health" -UseBasicParsing -TimeoutSec 2 | Out-Null
        Start-Process "http://localhost:$Port"
        exit 0
    } catch { Start-Sleep -Seconds 1 }
}
