<#
.SYNOPSIS
  Stockroom for Windows: KiCad itself (through winget, if it's missing), KiKit, Interactive HTML BOM, the
  PCBWay template, your Stockroom parts library and its Chrome button, and the kfab / kpart / trace-calc commands.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install.ps1
  powershell -ExecutionPolicy Bypass -File install.ps1 -SkipKiCad --skip libraries
  powershell -ExecutionPolicy Bypass -File install.ps1 --uninstall

  Any argument after the switches goes to setup\install.py (--only, --skip, --uninstall, --dry-run).
#>
[CmdletBinding()]
param(
  [switch]$SkipKiCad,       # don't offer to install KiCad
  [switch]$Yes,             # install KiCad without asking
  [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)
$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $MyInvocation.MyCommand.Path

function Find-KiCad {
  $roots = @()
  if ($env:KICAD_ROOT) { $roots += $env:KICAD_ROOT }
  $base = Join-Path $env:ProgramFiles 'KiCad'
  if (Test-Path $base) {
    # newest first: folders are named 10.0, 9.0, ... (parsed with '.' as the decimal point in any locale)
    $roots += Get-ChildItem $base -Directory |
      Sort-Object {
        $v = 0.0
        [void][double]::TryParse($_.Name, [Globalization.NumberStyles]::Float,
                                 [Globalization.CultureInfo]::InvariantCulture, [ref]$v)
        $v
      } -Descending |
      ForEach-Object FullName
  }
  foreach ($r in $roots) {
    $py = Join-Path $r 'bin\python.exe'
    if ((Test-Path (Join-Path $r 'bin\kicad-cli.exe')) -and (Test-Path $py)) { return $py }
  }
  return $null
}

$py = Find-KiCad
if (-not $py -and -not $SkipKiCad) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw 'KiCad is not installed and winget is not available. Install KiCad from https://www.kicad.org/download/windows/ and run this again.'
  }
  $answer = if ($Yes) { 'y' } else { Read-Host 'KiCad was not found. Install the latest KiCad with winget now? [Y/n]' }
  if ($answer -eq '' -or $answer -match '^[Yy]') {
    winget install --id KiCad.KiCad -e --accept-source-agreements --accept-package-agreements
    $py = Find-KiCad
  }
}
if (-not $py) { throw 'KiCad not found. Install KiCad 8 or newer (10 recommended), or set KICAD_ROOT to its folder.' }
Write-Host "Using KiCad's Python: $py"

& $py (Join-Path $Repo 'setup\install.py') @Rest
$code = $LASTEXITCODE

# put the launchers on the user's PATH (setup\install.py writes them here), and drop the folder this tool
# used when it was called kicad-setup
$bin = Join-Path $env:LOCALAPPDATA 'stockroom\bin'
$oldBin = Join-Path $env:LOCALAPPDATA 'kicad-setup\bin'
if (-not ($Rest -contains '--uninstall') -and (Test-Path $bin)) {
  $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
  $parts = @($userPath -split ';' | Where-Object { $_ -and $_ -ne $oldBin })
  if ($parts -notcontains $bin) { $parts += $bin; Write-Host "Added $bin to your PATH. Open a new terminal to use kfab, kpart, trace-calc, kikit and ibom." }
  $new = $parts -join ';'
  if ($new -ne $userPath) { [Environment]::SetEnvironmentVariable('Path', $new, 'User') }
}
exit $code
