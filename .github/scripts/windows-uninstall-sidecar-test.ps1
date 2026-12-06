<#
Verifies the NSIS sidecar-lock fix on a real Windows runner.

The bug: the app ships a background sidecar (engine-server.exe). Tauri's uninstaller closes the MAIN app
but not the sidecar, so if it is running its file can't be deleted and an upgrade fails with
"can't uninstall the old program". The fix is an NSIS PREUNINSTALL hook that taskkills engine-server first.

This test: install the given build silently, start the sidecar so it locks its own file, run the uninstaller
silently, then check the sidecar process is gone AND its file was removed.
  -ExpectClean $true  (a build WITH the hook, e.g. v0.7.1): must end clean, else the job fails.
  -ExpectClean $false (a build WITHOUT the hook, e.g. v0.7.0 control): never fails the job; just reports
                       whether the bug reproduced (sidecar/file left behind).
#>
param(
  [Parameter(Mandatory = $true)][string]$Installer,
  [bool]$ExpectClean = $true
)
$ErrorActionPreference = "Stop"

function Get-InstallDir {
  # NOTE: use a foreach STATEMENT (not ForEach-Object) so `return` actually exits the function and we get a
  # single path, not a pipeline of every match plus the trailing $null.
  foreach ($root in @("HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                      "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")) {
    foreach ($k in (Get-ChildItem $root -ErrorAction SilentlyContinue)) {
      $p = Get-ItemProperty $k.PSPath -ErrorAction SilentlyContinue
      if ($p.DisplayName -like "Forensic Engine*") {
        # registry values can carry surrounding quotes and/or spaces — strip them before using as a path
        if ($p.InstallLocation) { return ($p.InstallLocation.Trim(' "')).TrimEnd('\') }
        if ($p.UninstallString) { return (Split-Path ($p.UninstallString.Trim(' "')) -Parent) }
      }
    }
  }
  return $null
}

Write-Host "== Install (silent): $Installer =="
Start-Process -FilePath $Installer -ArgumentList "/S" -Wait
Start-Sleep -Seconds 6

$dir = Get-InstallDir
if (-not $dir) { throw "Install directory not found in the uninstall registry after install" }
Write-Host "Installed to: $dir"
$sidecar = Join-Path $dir "engine-server.exe"
$uninst  = Join-Path $dir "uninstall.exe"
if (-not (Test-Path $sidecar)) { throw "engine-server.exe not found at $sidecar" }
if (-not (Test-Path $uninst))  { throw "uninstall.exe not found at $uninst" }

Write-Host "== Start the sidecar so it locks its own file =="
Start-Process -FilePath $sidecar | Out-Null
Start-Sleep -Seconds 8
$before = Get-Process -Name engine-server -ErrorAction SilentlyContinue
if ($before) { Write-Host "engine-server is running (PID(s): $($before.Id -join ','))" }
else { Write-Host "WARN: engine-server did not stay running; the lock may not be exercised (test is weaker)" }

Write-Host "== Uninstall (silent) =="
Start-Process -FilePath $uninst -ArgumentList "/S" -Wait
Start-Sleep -Seconds 8

$sidecarAlive = [bool](Get-Process -Name engine-server -ErrorAction SilentlyContinue)
$fileRemains  = Test-Path $sidecar
Write-Host "After uninstall -> sidecar process alive: $sidecarAlive ; sidecar file remains: $fileRemains"
$clean = (-not $sidecarAlive) -and (-not $fileRemains)

# always clean up a stray process so the runner is left tidy
if ($sidecarAlive) { Stop-Process -Name engine-server -Force -ErrorAction SilentlyContinue }

if ($ExpectClean) {
  if ($clean) { Write-Host "PASS: fix works - sidecar was killed and files removed on uninstall"; exit 0 }
  else { Write-Error "FAIL: sidecar/file survived the uninstall - the fix did NOT work"; exit 1 }
} else {
  if ($clean) { Write-Host "CONTROL: uninstalled cleanly anyway (sidecar likely self-exited; inconclusive control)" }
  else { Write-Host "CONTROL: reproduced the bug - sidecar/file left behind without the fix (as expected)" }
  exit 0
}
