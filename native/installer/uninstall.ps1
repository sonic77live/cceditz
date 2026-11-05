<#
 Removes CCEditz for the current user (program files, shortcuts, "Installed apps" entry).
 Your projects, stills and models in %APPDATA%\CCEditz are kept unless you pass -RemoveData.
#>
param([switch]$RemoveData)
$ErrorActionPreference = "SilentlyContinue"
$Target = $PSScriptRoot
Get-Process -Name CCEditz | Where-Object { $_.Path -like "$Target*" } | Stop-Process -Force
Remove-Item (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\CCEditz.lnk") -Force
Remove-Item (Join-Path ([Environment]::GetFolderPath("Desktop")) "CCEditz.lnk") -Force
Remove-Item "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\CCEditz" -Recurse -Force
if ($RemoveData) { Remove-Item (Join-Path $env:APPDATA "CCEditz") -Recurse -Force }
# this script lives inside the folder it deletes: let a separate process do it once we are gone
Start-Process cmd.exe -ArgumentList "/c ping 127.0.0.1 -n 3 >nul & rmdir /s /q `"$Target`"" -WindowStyle Hidden
Write-Host "CCEditz was removed."
