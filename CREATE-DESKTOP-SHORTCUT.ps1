# Valfritt: skapar en skrivbordsgenvag till KIM OS Command Center.
# Kors manuellt av agaren: hogerklicka -> Kor med PowerShell, eller
#   powershell -ExecutionPolicy Bypass -File CREATE-DESKTOP-SHORTCUT.ps1
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$desktop = [Environment]::GetFolderPath('Desktop')
$shortcutPath = Join-Path $desktop 'KIM OS.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)

# Helt fonsterfri start: pythonw + .pyw visar aldrig nagot konsolfonster.
$pyw = Join-Path $repoRoot 'START-KIM-OS.pyw'
$pythonw = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
if ($pythonw -and (Test-Path $pyw)) {
    $shortcut.TargetPath = $pythonw
    $shortcut.Arguments = '"' + $pyw + '"'
} else {
    $shortcut.TargetPath = Join-Path $repoRoot 'START-KIM-OS.cmd'
    $shortcut.WindowStyle = 7  # minimized console flash fallback
}
$shortcut.WorkingDirectory = $repoRoot
$shortcut.Description = 'KIM / CADCAM AGENTIC OS - Command Center'
$icon = Join-Path $repoRoot 'assets\kim-os.ico'
if (Test-Path $icon) {
    $shortcut.IconLocation = "$icon,0"
}
$shortcut.Save()
Write-Host "Genvag skapad: $shortcutPath"
