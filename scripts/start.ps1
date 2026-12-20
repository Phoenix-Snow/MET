# 启动独立运行的气象数智协作系统（Windows PowerShell）
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

$venvPy = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPy)) {
    $sysPy = Get-Command python -ErrorAction SilentlyContinue
    if (-not $sysPy) {
        Write-Host '未找到 Python。请先安装 Python 3.10+（推荐 3.12），再运行本脚本。' -ForegroundColor Red
        exit 1
    }
    Write-Host '首次运行：创建虚拟环境 .venv ...'
    & $sysPy.Source -m venv .venv
    if ($LASTEXITCODE -ne 0) { Write-Host '创建虚拟环境失败。' -ForegroundColor Red; exit 1 }
}

# 依赖是否齐全（避免每次启动都联网检查）
& $venvPy -c "import fastapi, uvicorn, duckdb, xarray, cfgrib" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host '安装依赖（首次或依赖缺失时，需要联网）...'
    & $venvPy -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { Write-Host '依赖安装失败，请检查网络或人工执行：pip install -r scripts\requirements.txt' -ForegroundColor Red; exit 1 }
}

$env:PYTHONIOENCODING = 'utf-8'
Write-Host ''
Write-Host '气象数智协作系统已启动：' -ForegroundColor Cyan
Write-Host '  http://127.0.0.1:8765' -ForegroundColor Cyan
Write-Host '按 Ctrl+C 停止；关闭窗口也会停止服务。'
Write-Host ''
& $venvPy -X utf8 -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8765
