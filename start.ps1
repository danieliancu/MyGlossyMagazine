# Starts CREMEDITION: sets up what is missing, then runs the web page and the worker together.
# Usage:  .\start.ps1   (Ctrl+C stops both)
param([int]$Port = 8000)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = '1'
$py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'

if (-not (Test-Path $py)) {
    $base = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if (-not (Test-Path $base)) {
        $found = Get-Command python -ErrorAction SilentlyContinue
        if ($found) { $base = $found.Source }
    }
    $ok = $false
    if ($base -and (Test-Path $base)) {
        & $base -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)'
        $ok = $LASTEXITCODE -eq 0
    }
    if (-not $ok) {
        Write-Host 'Python 3.12 or newer is needed. Install it with: winget install Python.Python.3.12' -ForegroundColor Red
        exit 1
    }
    Write-Host 'First start: preparing the environment...'
    & $base -m venv .venv
    & $py -m pip install -q --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE -ne 0) { Write-Host 'The packages could not be installed.' -ForegroundColor Red; exit 1 }
}

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "Port $Port is already in use. The application may be running already: http://127.0.0.1:$Port" -ForegroundColor Yellow
    Write-Host 'To use another port:  .\start.ps1 -Port 8010'
    exit 1
}

& $py manage.py migrate -v 0
if ($LASTEXITCODE -ne 0) { exit 1 }

$worker = Start-Process $py -ArgumentList 'manage.py', 'runworker' -NoNewWindow -PassThru
try {
    Write-Host ''
    Write-Host "  CR$([char]0xC8)M$([char]0xC9)DITION is running:  http://127.0.0.1:$Port" -ForegroundColor Green
    Write-Host '  Put a folder of photographs in data\input. Press Ctrl+C to stop.'
    Write-Host ''
    & $py manage.py runserver "127.0.0.1:$Port" --noreload
}
finally {
    if (-not $worker.HasExited) { Stop-Process -Id $worker.Id -ErrorAction SilentlyContinue }
}
