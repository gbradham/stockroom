# One-line setup for a new Windows computer (PowerShell):
#
#   irm https://raw.githubusercontent.com/gbradham/kicad-setup/main/bootstrap.ps1 | iex
#
# Clones (or updates) this repo into %USERPROFILE%\kicad-setup, installing Git with winget if needed,
# then runs install.ps1. Run the same line again later to update everything.
$ErrorActionPreference = 'Stop'
$url = 'https://github.com/gbradham/kicad-setup.git'
$dest = if ($env:KICAD_SETUP_DIR) { $env:KICAD_SETUP_DIR } else { Join-Path $env:USERPROFILE 'kicad-setup' }

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw 'Install Git (https://git-scm.com) and run this again.' }
  winget install --id Git.Git -e --accept-source-agreements --accept-package-agreements
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
if (Test-Path (Join-Path $dest '.git')) {
  git -C $dest pull --ff-only
} else {
  git clone $url $dest
}
powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dest 'install.ps1')
