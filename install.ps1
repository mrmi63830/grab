param(
    [string]$InstallDir = "$env:LOCALAPPDATA\grab\bin"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$entry = Join-Path $root "grab.py"

if (-not (Test-Path $entry)) {
    throw "grab.py not found next to install.ps1"
}

$python = (Get-Command python).Source
if (-not $python) { throw "python not found on PATH" }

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
Write-Host "Open a NEW terminal, then run:  grab"
