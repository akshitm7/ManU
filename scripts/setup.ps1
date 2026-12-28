# Creates the virtual environment outside the OneDrive-synced project folder.
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$venv = Join-Path $env:USERPROFILE '.united\venv'
if (-not (Test-Path (Join-Path $venv 'Scripts\python.exe'))) {
    python -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment.' }
}
& (Join-Path $venv 'Scripts\python.exe') -m pip install --disable-pip-version-check -q -e "$project[dev]"
if ($LASTEXITCODE -ne 0) { throw 'Could not install the dependencies.' }
New-Item -Force -ItemType File (Join-Path $env:USERPROFILE '.united\installed') | Out-Null  # start.cmd looks for this
Write-Host "Ready: $venv"
