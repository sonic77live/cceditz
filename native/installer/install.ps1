<#
 Installs the packaged CCEditz (dist\CCEditz) for the current user: no administrator rights needed.
   * copies the program to %LOCALAPPDATA%\Programs\CCEditz
   * adds a Start menu shortcut (and a desktop shortcut with -Desktop)
   * registers it in "Installed apps" so Windows can uninstall it
 Your projects, stills and models live in %APPDATA%\CCEditz and are never touched.
#>
param(
    [string]$Source = (Join-Path (Split-Path $PSScriptRoot -Parent) "dist\CCEditz"),
    [string]$Target = (Join-Path $env:LOCALAPPDATA "Programs\CCEditz"),
    [string]$Version = "0.1.0",
    [switch]$Desktop
)
$ErrorActionPreference = "Stop"
if (-not (Test-Path (Join-Path $Source "CCEditz.exe"))) { throw "CCEditz.exe was not found in $Source. Run build.bat first." }

# a running copy would keep its files locked
Get-Process -Name CCEditz -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$Target*" } | Stop-Process -Force
Start-Sleep -Milliseconds 500

if (Test-Path $Target) { Remove-Item $Target -Recurse -Force }
New-Item -ItemType Directory -Path $Target -Force | Out-Null
Copy-Item (Join-Path $Source "*") $Target -Recurse -Force
Copy-Item (Join-Path $PSScriptRoot "uninstall.ps1") $Target -Force

$exe = Join-Path $Target "CCEditz.exe"
$shell = New-Object -ComObject WScript.Shell
function New-Shortcut($path) {
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $exe
    $link.WorkingDirectory = $Target
    $link.IconLocation = "$exe,0"
    $link.Description = "CCEditz video editor"
    $link.Save()
}
$startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
New-Shortcut (Join-Path $startMenu "CCEditz.lnk")
if ($Desktop) { New-Shortcut (Join-Path ([Environment]::GetFolderPath("Desktop")) "CCEditz.lnk") }

$key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\CCEditz"
New-Item -Path $key -Force | Out-Null
$size = [int]((Get-ChildItem $Target -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
$values = @{
    DisplayName     = "CCEditz"
    DisplayVersion  = $Version
    Publisher       = "CCEditz"
    DisplayIcon     = $exe
    InstallLocation = $Target
    UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Target 'uninstall.ps1')`""
}
foreach ($name in $values.Keys) { Set-ItemProperty -Path $key -Name $name -Value $values[$name] }
Set-ItemProperty -Path $key -Name EstimatedSize -Value $size -Type DWord
Set-ItemProperty -Path $key -Name NoModify -Value 1 -Type DWord
Set-ItemProperty -Path $key -Name NoRepair -Value 1 -Type DWord

Write-Host "CCEditz $Version is installed in $Target"
Write-Host "Start it from the Start menu (type CCEditz)."
