$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    $Py = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }

    $BasePrefix = (& $Py -c "import sys; print(sys.base_prefix)").Trim()
    $TclDir = Join-Path $BasePrefix "tcl\tcl8.6"
    $TkDir = Join-Path $BasePrefix "tcl\tk8.6"
    if (Test-Path $TclDir) { $env:TCL_LIBRARY = $TclDir }
    if (Test-Path $TkDir) { $env:TK_LIBRARY = $TkDir }

    Write-Host "1/2 Verifying MediaPipe .task models..."
    & $Py ".\scripts\download_models.py"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "2/2 Building AxisGuard standalone package with PyInstaller..."
    & $Py -m PyInstaller --noconfirm --clean ".\axisguard.spec"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    if (-not (Test-Path "$Root\dist\AxisGuard\_internal\_tcl_data")) {
        throw "Build verification failed: _tcl_data missing from dist\AxisGuard\_internal"
    }
    if (-not (Test-Path "$Root\dist\AxisGuard\_internal\_tk_data")) {
        throw "Build verification failed: _tk_data missing from dist\AxisGuard\_internal"
    }

    Write-Host "Build complete: $Root\dist\AxisGuard\AxisGuard.exe"
}
finally {
    Pop-Location
}
