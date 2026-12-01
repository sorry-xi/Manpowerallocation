@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."

if "%~1"=="" (
    echo 用法: restore.bat ^<备份文件路径.dump^>
    echo 例:   restore.bat backups\allocation_20261201_153000.dump
    exit /b 1
)

set "DUMP=%~1"
if not exist "%DUMP%" (
    echo 找不到备份文件: %DUMP%
    exit /b 1
)

set "PGBIN=%USERPROFILE%\workbuddy-ai\allocpg\pgsql\bin"
set "PGPORT=55432"
set "PGUSER=alloc"
set "PGPASSWORD=alloc"
set "PGDB=allocation"

echo ============================================
echo   恢复数据库: %DUMP%
echo   注意：请先关闭应用窗口！
echo ============================================
echo.
pause

echo [1/3] 备份当前库（保险）...
"%PGBIN%\pg_dump.exe" -h 127.0.0.1 -p %PGPORT% -U %PGUSER% -Fc ^
  -f "backups\before_restore_%RANDOM%.dump" %PGDB%
if errorlevel 1 (
    echo 当前库备份失败（可能数据库未运行）。请先启动一次应用再关闭，然后重试。
    pause
    exit /b 1
)

echo [2/3] 清空并重建库...
"%PGBIN%\psql.exe" -h 127.0.0.1 -p %PGPORT% -U %PGUSER% -d postgres ^
  -c "DROP DATABASE IF EXISTS %PGDB% WITH (FORCE);"
"%PGBIN%\createdb.exe" -h 127.0.0.1 -p %PGPORT% -U %PGUSER% -E UTF8 -T template0 %PGDB%
if errorlevel 1 (
    echo 重建数据库失败
    pause
    exit /b 1
)

echo [3/3] 导入备份...
"%PGBIN%\pg_restore.exe" -h 127.0.0.1 -p %PGPORT% -U %PGUSER% -d %PGDB% ^
  --no-owner --no-privileges "%DUMP%"
if errorlevel 1 (
    echo 恢复过程中有警告或错误，请检查上方输出。
)

echo.
echo 完成。附件目录请从同名 attachments_* 目录复制回 uploads\。
echo 请重新启动应用。
pause
