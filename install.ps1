param(
    [string]$InstallDir = "$env:LOCALAPPDATA\grab\bin"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$entry = Join-Path $root "grab.py"
$ograb = Join-Path $root "ograb.py"

if (-not (Test-Path $entry)) {
    throw "grab.py not found next to install.ps1"
}

$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if ($python) {
    $verdict = & $python -c "import sys; print(int(sys.version_info >= (3, 10)))" 2>$null
    if ($verdict -ne "1") { $python = $null }
}
if (-not $python) {
    Write-Host "Python 3.10+ not found - installing Python 3.12 with winget ..."
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget) {
        & winget install --id Python.Python.3.12 -e --accept-source-agreements --accept-package-agreements --silent
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
        $python = (Get-Command python -ErrorAction SilentlyContinue).Source
        if ($python) {
            $verdict = & $python -c "import sys; print(int(sys.version_info >= (3, 10)))" 2>$null
            if ($verdict -ne "1") { $python = $null }
        }
    }
}
if (-not $python) {
    throw "python not found - install Python 3.10+ from https://www.python.org/downloads/ and run this again"
}

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

$cmd = @"
@echo off
"$python" "$entry" %*
"@
Set-Content -Path (Join-Path $InstallDir "grab.cmd") -Value $cmd -Encoding ASCII

$ps = @"
#!/usr/bin/env pwsh
& "$python" "$entry" @args
"@
Set-Content -Path (Join-Path $InstallDir "grab.ps1") -Value $ps -Encoding ASCII

if (Test-Path $ograb) {
    $cmd2 = @"
@echo off
"$python" "$ograb" %*
"@
    Set-Content -Path (Join-Path $InstallDir "ograb.cmd") -Value $cmd2 -Encoding ASCII

    $ps2 = @"
#!/usr/bin/env pwsh
& "$python" "$ograb" @args
"@
    Set-Content -Path (Join-Path $InstallDir "ograb.ps1") -Value $ps2 -Encoding ASCII
}

# add to user PATH if missing
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
$parts = @()
if ($userPath) { $parts = $userPath.Split(";") | Where-Object { $_ } }
if ($parts -notcontains $InstallDir) {
    $newPath = (@($parts) + $InstallDir) -join ";"
    [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
    Write-Host "Added to user PATH: $InstallDir"
}

Write-Host "Installed: $InstallDir\grab.cmd"
if (Test-Path $ograb) { Write-Host "Installed: $InstallDir\ograb.cmd" }

Write-Host ""
Write-Host "Checking yt-dlp and ffmpeg ..."
& "$python" "$entry" setup --yes
if ($LASTEXITCODE -ne 0) {
    Write-Host "Setup did not finish - run 'grab setup' to continue."
}

Write-Host "Open a NEW terminal, then run:  grab   or   ograb"
