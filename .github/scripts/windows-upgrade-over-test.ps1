<#
Faithfully reproduces the END USER's upgrade path (the one Kerry hit): install an OLD build, LAUNCH it so
the main app AND the engine-server sidecar are running and locking their files, then run the NEW installer
OVER it (silent). This exercises the installer's reinstall/upgrade flow (PageLeaveReinstall runs the OLD
uninstaller) — the exact path that can abort with "can't uninstall the old program".

Reports (does not hard-fail) so we learn the real behaviour:
  - old version installed, new installer exit code, version in registry after the upgrade attempt,
  - whether the upgrade actually succeeded (new version present).
Pass/annotate is decided by the workflow from these facts.
#>
param(
  [Parameter(Mandatory = $true)][string]$OldInstaller,
  [Parameter(Mandatory = $true)][string]$NewInstaller
)
$ErrorActionPreference = "Stop"

function Get-AppReg {
  foreach ($root in @("HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                      "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")) {
    foreach ($k in (Get-ChildItem $root -ErrorAction SilentlyContinue)) {
      $p = Get-ItemProperty $k.PSPath -ErrorAction SilentlyContinue
      if ($p.DisplayName -like "Forensic Engine*") { return $p }
    }
  }
  return $null
}
function Get-Dir($p) {
  if ($p.InstallLocation) { return ($p.InstallLocation.Trim(' "')).TrimEnd('\') }
  if ($p.UninstallString) { return (Split-Path ($p.UninstallString.Trim(' "')) -Parent) }
  return $null
}

Write-Host "== Install OLD (silent): $OldInstaller =="
Start-Process -FilePath $OldInstaller -ArgumentList "/S" -Wait
Start-Sleep -Seconds 6
$old = Get-AppReg
if (-not $old) { throw "OLD install not found in registry" }
$dir = Get-Dir $old
$oldVer = $old.DisplayVersion
Write-Host "OLD installed: version=$oldVer dir=$dir"

$main    = Join-Path $dir "Forensic Engine.exe"
$sidecar = Join-Path $dir "engine-server.exe"

Write-Host "== Launch the app so main + sidecar run and lock their files =="
if (Test-Path $main)    { Start-Process -FilePath $main | Out-Null }
if (Test-Path $sidecar) { Start-Process -FilePath $sidecar | Out-Null }
Start-Sleep -Seconds 10
$mainRun = [bool](Get-Process -Name "Forensic Engine" -ErrorAction SilentlyContinue)
$scRun   = [bool](Get-Process -Name "engine-server"   -ErrorAction SilentlyContinue)
Write-Host "Running before upgrade -> main app: $mainRun ; sidecar: $scRun"

# Headless CI often can't keep the GUI main app alive, but Kerry had it OPEN. To test THAT case
# deterministically, hold an exclusive handle on the main .exe so its file cannot be deleted - the same
# "file is locked" condition a running app creates, which is what makes the old uninstaller fail.
$lock = $null
if (-not $mainRun -and (Test-Path $main)) {
  try {
    $lock = [System.IO.File]::Open($main, 'Open', 'Read', 'None')
    Write-Host "Held an exclusive lock on the main exe to simulate the app being open."
  } catch { Write-Host "Could not lock main exe: $_" }
}

Write-Host "== Run NEW installer OVER the old one (silent) — this is the upgrade path the user hits =="
$proc = Start-Process -FilePath $NewInstaller -ArgumentList "/S" -PassThru -Wait
$exit = $proc.ExitCode
Start-Sleep -Seconds 8
if ($lock) { $lock.Close(); $lock.Dispose(); Write-Host "Released the main-exe lock." }

$after = Get-AppReg
$newVer = if ($after) { $after.DisplayVersion } else { "(none - app not registered)" }
$leftoverMain = Test-Path $main
Write-Host "---------------------------------------------"
Write-Host "RESULT: old=$oldVer  ->  new installer exit=$exit  ->  version now=$newVer"
Write-Host "        (main exe still present at old path: $leftoverMain)"

# cleanup any stray processes
Stop-Process -Name "Forensic Engine","engine-server" -Force -ErrorAction SilentlyContinue

$upgraded = ($exit -eq 0) -and ($after -ne $null) -and ($newVer -ne $oldVer)
if ($upgraded) {
  Write-Host "OUTCOME: UPGRADE SUCCEEDED over a running app ($oldVer -> $newVer). User would NOT be blocked."
} else {
  Write-Host "OUTCOME: UPGRADE DID NOT COMPLETE (exit=$exit, version=$newVer). Reproduces the user's block — a manual uninstall is needed from this old version."
}
# emit a machine-readable line the workflow can grep
Write-Host "UPGRADE_OVER_RESULT upgraded=$upgraded exit=$exit old=$oldVer new=$newVer"
exit 0
