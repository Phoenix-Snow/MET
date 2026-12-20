param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Missing bundled Python: $python"
}
& $python -X utf8 (Join-Path $PSScriptRoot 'build_installer.py') @ExtraArgs
exit $LASTEXITCODE
