$ErrorActionPreference = "Stop"
$root = "C:\Users\ADMIUN\workbuddy-ai\人力分摊系统"
$pg = "$root\.pg"
$bin = "$pg\pgsql\bin"
$data = "$pg\data"

# 1) 关闭 fsync 相关开销，避免每次启动做漫长同步
$conf = "$data\postgresql.conf"
$override = @"

# ---- alloc project overrides ----
port = 55432
listen_addresses = '127.0.0.1'
fsync = off
synchronous_commit = off
full_page_writes = off
shared_buffers = 256MB
log_timezone = 'Asia/Shanghai'
timezone = 'Asia/Shanghai'
"@
if (-not (Select-String -Path $conf -Pattern "alloc project overrides" -Quiet)) {
    Add-Content -Path $conf -Value $override -Encoding UTF8
}

# 2) 注册计划任务，登录即自动启动（等价于常驻服务）
$taskName = "AllocPostgreSQL"
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) { Unregister-ScheduledTask -TaskName $taskName -Confirm:$false }

$action = New-ScheduledTaskAction -Execute "$bin\postgres.exe" -Argument "-D `"$data`"" -WorkingDirectory $pg
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -RunLevel Limited -Description "人力分摊系统 PostgreSQL 数据库 (端口 55432)" | Out-Null

Start-ScheduledTask -TaskName $taskName
$ok = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    & "$bin\pg_isready.exe" -h 127.0.0.1 -p 55432 -q
    if ($LASTEXITCODE -eq 0) { $ok = $true; break }
}
if ($ok) { "STARTED OK on port 55432" } else { "FAILED to start" }
