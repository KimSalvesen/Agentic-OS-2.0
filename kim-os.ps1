[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$KimArgs
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$sourceRoot = Join-Path $repoRoot 'src'

$utf8 = [System.Text.UTF8Encoding]::new($false, $true)
$previousConsoleInputEncoding = [Console]::InputEncoding
$previousConsoleOutputEncoding = [Console]::OutputEncoding
$previousOutputEncoding = $OutputEncoding
$previousPythonUtf8 = $env:PYTHONUTF8
$previousPythonIoEncoding = $env:PYTHONIOENCODING
$previousPythonPath = $env:PYTHONPATH

try {
    # Process-local only: make launcher I/O deterministic without changing Windows globally.
    [Console]::InputEncoding = $utf8
    [Console]::OutputEncoding = $utf8
    $OutputEncoding = $utf8
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8:strict'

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

    if ($previousPythonPath) {
        $env:PYTHONPATH = "$sourceRoot$([IO.Path]::PathSeparator)$previousPythonPath"
    } else {
        $env:PYTHONPATH = $sourceRoot
    }
    & $pythonCommand @pythonPrefix -m kim_os @KimArgs
    exit $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $previousPythonPath
    $env:PYTHONUTF8 = $previousPythonUtf8
    $env:PYTHONIOENCODING = $previousPythonIoEncoding
    $OutputEncoding = $previousOutputEncoding
    [Console]::InputEncoding = $previousConsoleInputEncoding
    [Console]::OutputEncoding = $previousConsoleOutputEncoding
}
