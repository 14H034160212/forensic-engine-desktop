; NSIS installer hooks for Forensic Engine (Tauri v2).
;
; Problem these fix: the app ships a background sidecar, engine-server.exe. If it is still running when an
; upgrade installs, it locks its own files and the uninstall of the previous version fails with
; "can't uninstall the old program", leaving the user stuck on the old version. Tauri's template closes the
; main app window but does not stop the sidecar. So we force-stop the sidecar before install and before
; uninstall. (This runs in the version that CONTAINS the hook, so it fixes upgrades FROM v0.7.1 onward; an
; upgrade from an older build still needs a one-time manual uninstall.)
;
; taskkill returns non-zero if the process is not running; we ignore that so a clean machine installs fine.

!macro NSIS_HOOK_PREINSTALL
  nsExec::Exec 'taskkill /F /IM engine-server.exe /T'
  Pop $0
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  nsExec::Exec 'taskkill /F /IM engine-server.exe /T'
  Pop $0
!macroend
