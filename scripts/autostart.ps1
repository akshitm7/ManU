# Start the app quietly each time you log in to Windows. Undo with: autostart.ps1 -Remove
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'United command centre.lnk'
if ($Remove) {
    if (Test-Path $link) { Remove-Item $link }
    Write-Host 'The app will no longer start at login.'
    return
}
$python = Join-Path $env:USERPROFILE '.united\venv\Scripts\pythonw.exe'
if (-not (Test-Path $python)) { throw 'Run start.cmd once first.' }
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = $python
$shortcut.Arguments = '-m united --no-browser'
$shortcut.WorkingDirectory = Split-Path $PSScriptRoot -Parent
$shortcut.Save()
Write-Host 'The app will start at login. Open http://127.0.0.1:8717 any time.'
