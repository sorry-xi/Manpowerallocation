# 人力分摊系统 · 启动脚本（PowerShell 版）
# 用法：右键 → 使用 PowerShell 运行，或在终端执行 .\start.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$py = "$env:USERPROFILE\.workbuddy-ai\binaries\python\envs\default\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  人力分摊系统 - 启动中" -ForegroundColor Cyan
Write-Host "  Python: $py" -ForegroundColor DarkGray
Write-Host "============================================" -ForegroundColor Cyan

& $py -c "import nicegui, sqlalchemy, psycopg, openpyxl" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "[1/2] 首次运行，安装依赖..." -ForegroundColor Yellow
    & $py -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    if ($LASTEXITCODE -ne 0) {
        Write-Host "依赖安装失败，请手动执行：$py -m pip install -r requirements.txt" -ForegroundColor Red
        Read-Host "按回车退出"
        exit 1
    }
} else {
    Write-Host "[1/2] 依赖已就绪" -ForegroundColor Green
}

Write-Host "[2/2] 启动应用：http://127.0.0.1:8080" -ForegroundColor Green
Write-Host "      关闭窗口即停止应用与数据库。" -ForegroundColor DarkGray
Write-Host ""

& $py -m app.main

Read-Host "按回车退出"
