@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem --------- 优先使用托管 Python（含项目依赖） ---------
set "PY=C:\Users\%USERNAME%\.workbuddy-ai\binaries\python\envs\default\Scripts\python.exe"
if not exist "%PY%" (
    set "PY=python"
)

echo ============================================
echo   人力分摊系统 - 启动中
echo   Python: %PY%
echo ============================================
echo.

rem 依赖自检
"%PY%" -c "import nicegui, sqlalchemy, psycopg, openpyxl" 2>nul
if errorlevel 1 (
    echo [1/2] 首次运行，安装依赖...
    "%PY%" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    if errorlevel 1 (
        echo 依赖安装失败，请检查网络或手动执行：
        echo   %PY% -m pip install -r requirements.txt
        pause
        exit /b 1
    )
) else (
    echo [1/2] 依赖已就绪
)

echo [2/2] 启动应用（浏览器会自动打开 http://127.0.0.1:8080）
echo       关闭此窗口即停止应用与数据库。
echo.
"%PY%" -m app.main

pause
