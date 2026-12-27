# Stops localgrab and removes everything install.ps1 added. The folder itself is yours to delete.
$ErrorActionPreference = 'Stop'
$server = Join-Path $PSScriptRoot 'server\localgrab.py'
$venv = Join-Path $PSScriptRoot '.venv'
Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" |
    Where-Object { "$($_.CommandLine)".Contains($server) -or "$($_.ExecutablePath)".StartsWith("$venv\", 'OrdinalIgnoreCase') } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 500
$paths = (Join-Path ([Environment]::GetFolderPath('Startup')) 'localgrab.lnk'),
         $venv,
         (Join-Path $env:LOCALAPPDATA 'localgrab')
foreach ($path in $paths) {
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Recurse -Force }
}
Write-Host 'localgrab is removed. Remove the extension at chrome://extensions, then delete this folder.'
