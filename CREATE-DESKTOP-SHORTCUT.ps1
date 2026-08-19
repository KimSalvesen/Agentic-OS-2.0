# Valfritt: skapar en skrivbordsgenvag till KIM OS Command Center.
# Kors manuellt av agaren: hogerklicka -> Kor med PowerShell, eller
#   powershell -ExecutionPolicy Bypass -File CREATE-DESKTOP-SHORTCUT.ps1
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = Join-Path $repoRoot 'START-KIM-OS.cmd'
if (-not (Test-Path $target)) {
    Write-Error "Hittar inte START-KIM-OS.cmd i $repoRoot"
    exit 1
}
$desktop = [Environment]::GetFolderPath('Desktop')
$shortcutPath = Join-Path $desktop 'KIM OS.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $target
$shortcut.WorkingDirectory = $repoRoot
$shortcut.Description = 'KIM / CADCAM AGENTIC OS - Command Center'
$shortcut.WindowStyle = 7  # minimized console flash
$icon = Join-Path $repoRoot 'assets\kim-os.ico'
if (Test-Path $icon) {
    $shortcut.IconLocation = "$icon,0"
}
$shortcut.Save()
Write-Host "Genvag skapad: $shortcutPath"
