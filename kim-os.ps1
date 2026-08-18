[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$KimArgs
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$sourceRoot = Join-Path $repoRoot 'src'

$pythonCommand = $null
$pythonPrefix = @()

if (Get-Command py -ErrorAction SilentlyContinue) {
    try {
        & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
        if ($LASTEXITCODE -eq 0) {
            $pythonCommand = 'py'
            $pythonPrefix = @('-3')
        }
    } catch {
        $pythonCommand = $null
    }
}
if (-not $pythonCommand -and (Get-Command python -ErrorAction SilentlyContinue)) {
    try {
        & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
        if ($LASTEXITCODE -eq 0) {
            $pythonCommand = 'python'
        }
    } catch {
        $pythonCommand = $null
    }
}

if (-not $pythonCommand) {
    Write-Error 'KIM OS kräver Python 3.10 eller senare. Installera Python och försök igen; launchern installerar inget automatiskt.'
    exit 1
}

$previousPythonPath = $env:PYTHONPATH
try {
    if ($previousPythonPath) {
        $env:PYTHONPATH = "$sourceRoot$([IO.Path]::PathSeparator)$previousPythonPath"
    } else {
        $env:PYTHONPATH = $sourceRoot
    }
    & $pythonCommand @pythonPrefix -m kim_os @KimArgs
    exit $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $previousPythonPath
}
