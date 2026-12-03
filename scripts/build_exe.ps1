$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    $Py = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }
    Write-Host "1/2 Verifying MediaPipe .task models..."
    & $Py ".\scripts\download_models.py"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "2/2 Building AxisGuard standalone package with PyInstaller..."
    & $Py -m PyInstaller --noconfirm --clean ".\axisguard.spec"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "Build complete: $Root\dist\AxisGuard\AxisGuard.exe"
}
finally {
    Pop-Location
}
