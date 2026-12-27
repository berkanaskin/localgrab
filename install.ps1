# Sets up localgrab for the current user. No administrator rights needed.
# Run it again at any time to update yt-dlp and restart localgrab.
param([switch]$NoStart)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$server = Join-Path $root 'server\localgrab.py'
$venv = Join-Path $root '.venv'

function Find-Python {
    $ErrorActionPreference = 'Continue'  # a launcher that only prints an error must not stop the search
    foreach ($try in @(@('py', '-3'), @('python'), @('python3'))) {
        if (-not (Get-Command $try[0] -ErrorAction SilentlyContinue)) { continue }
        $rest = @($try | Select-Object -Skip 1)
        $path = (& $try[0] @rest -c 'import sys; print(sys.executable if sys.version_info >= (3, 10) else 0)' 2>$null | Out-String).Trim()
        if ($path -and $path -ne '0' -and (Test-Path $path)) { return $path }
    }
    throw 'Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/ and run this again.'
}

function Stop-Localgrab {
    Get-CimInstance Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" |
        Where-Object { "$($_.CommandLine)".Contains($server) -or "$($_.ExecutablePath)".StartsWith("$venv\", 'OrdinalIgnoreCase') } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

Stop-Localgrab
$python = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $python)) {
    $base = Find-Python
    Write-Host 'Creating the Python environment...'
    & $base -m venv $venv
    if ($LASTEXITCODE) { throw 'The Python environment could not be created.' }
}
Write-Host 'Installing yt-dlp...'
& $python -m pip install --quiet --disable-pip-version-check --upgrade -r (Join-Path $root 'requirements.txt')
if ($LASTEXITCODE) { throw 'yt-dlp could not be installed.' }

$pythonw = Join-Path $venv 'Scripts\pythonw.exe'
if (-not $NoStart) {
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut(
        (Join-Path ([Environment]::GetFolderPath('Startup')) 'localgrab.lnk'))
    $link.TargetPath = $pythonw
    $link.Arguments = "`"$server`""
    $link.WorkingDirectory = $root
    $link.Save()
    Start-Process $pythonw -ArgumentList "`"$server`"" -WorkingDirectory $root
}
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Warning 'ffmpeg was not found. Install it (winget install Gyan.FFmpeg), then run this script again.'
}
if (-not (Get-Command deno -ErrorAction SilentlyContinue) -and -not (Test-Path "$HOME\.deno\bin\deno.exe")) {
    Write-Host 'Some sites also need Deno, which was not found: winget install DenoLand.Deno'
}
Write-Host ''
Write-Host 'localgrab is installed and will start when you sign in. Keep this folder where it is.'
Write-Host 'Last step, once: open chrome://extensions, turn on Developer mode, choose "Load unpacked" and pick'
Write-Host "  $(Join-Path $root 'extension')"
