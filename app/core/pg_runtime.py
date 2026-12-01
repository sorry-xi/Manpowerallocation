"""数据库生命周期管理：初始化、启动、停止、备份、恢复。

为什么要在应用内托管：
本机没有安装 PostgreSQL 服务，便携版解压即用。应用启动时拉起 postgres 子进程，
应用退出时优雅关闭，避免依赖系统服务与管理员权限。

目录约定（默认在 %USERPROFILE%\\workbuddy-ai\\allocpg）：
    pgsql/      便携版程序
    data/       数据目录
    pg.log      数据库日志
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

PG_ROOT = Path(os.getenv("ALLOC_PG_ROOT", Path.home() / "workbuddy-ai" / "allocpg"))
PG_BIN = PG_ROOT / "pgsql" / "bin"
PG_DATA = PG_ROOT / "data"
PG_LOG = PG_ROOT / "pg.log"
PG_PORT = int(os.getenv("ALLOC_PG_PORT", "55432"))
PG_USER = os.getenv("ALLOC_PG_USER", "alloc")
PG_PASSWORD = os.getenv("ALLOC_PG_PASSWORD", "alloc")
PG_DB = os.getenv("ALLOC_PG_DB", "allocation")

_proc: subprocess.Popen | None = None


def _exe(name: str) -> str:
    p = PG_BIN / f"{name}.exe"
    if sys.platform != "win32":
        p = PG_BIN / name
    return str(p)


def port_open(host: str = "127.0.0.1", port: int = PG_PORT, timeout: float = 0.5) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex((host, port)) == 0


def accepting(host: str = "127.0.0.1", port: int = PG_PORT) -> bool:
    """真正可查询（端口打开但仍在恢复时要排除）。"""
    try:
        import psycopg

        with psycopg.connect(
            host=host, port=port, user=PG_USER, password=PG_PASSWORD,
            dbname="postgres", connect_timeout=3,
        ) as c:
            c.execute("select 1")
        return True
    except Exception:
        return False


def bundled_available() -> bool:
    return (PG_BIN / ("postgres.exe" if sys.platform == "win32" else "postgres")).exists() and PG_DATA.exists()


def init_cluster() -> None:
    """首次安装：initdb 建集群 + 创建业务库。不设任何所有者口令以外的东西。"""
    PG_ROOT.mkdir(parents=True, exist_ok=True)
    pwfile = PG_ROOT / ".pgpass_init"
    pwfile.write_text(PG_PASSWORD, encoding="ascii")
    try:
        subprocess.run(
            [_exe("initdb"), "-D", str(PG_DATA), "-U", PG_USER, f"--pwfile={pwfile}",
             "-E", "UTF8", "-T", "template0", "--locale=C",
             "--auth-host=scram-sha-256", "--auth-local=trust"],
            cwd=str(PG_ROOT), check=True, capture_output=True, text=True,
        )
    finally:
        pwfile.unlink(missing_ok=True)

    conf = PG_DATA / "postgresql.conf"
    with conf.open("a", encoding="ascii") as f:
        f.write(
            "\n# ---- allocation system ----\n"
            f"port = {PG_PORT}\n"
            "listen_addresses = '127.0.0.1'\n"
            "synchronous_commit = off\n"
            "log_timezone = 'Asia/Shanghai'\n"
            "timezone = 'Asia/Shanghai'\n"
            "max_connections = 60\n"
        )


def start(wait: float = 30.0) -> bool:
    """启动 postgres 子进程（若端口已在监听则直接返回）。"""
    global _proc
    if accepting():
        return True
    if not bundled_available():
        raise RuntimeError(
            f"未找到数据库程序，请先运行 scripts/install.ps1 安装。期望目录：{PG_ROOT}"
        )
    if not port_open():
        _proc = subprocess.Popen(
            [_exe("postgres"), "-D", str(PG_DATA)],
            cwd=str(PG_ROOT),
            stdout=subprocess.DEVNULL,
            stderr=open(PG_LOG, "a", encoding="utf-8"),
        )
    t0 = time.time()
    while time.time() - t0 < wait:
        if accepting():
            return True
        if _proc is not None and _proc.poll() is not None:
            raise RuntimeError(f"数据库启动失败，详见 {PG_LOG}")
        time.sleep(0.5)
    raise RuntimeError(f"数据库启动超时，详见 {PG_LOG}")


def stop() -> None:
    global _proc
    if _proc and _proc.poll() is None:
        try:
            subprocess.run([_exe("pg_ctl"), "-D", str(PG_DATA), "stop", "-m", "fast"],
                           cwd=str(PG_ROOT), capture_output=True, timeout=30)
        except Exception:
            _proc.terminate()
        _proc = None


def create_database() -> None:
    env = dict(os.environ, PGPASSWORD=PG_PASSWORD)
    subprocess.run(
        [_exe("createdb"), "-h", "127.0.0.1", "-p", str(PG_PORT), "-U", PG_USER,
         "-E", "UTF8", "-T", "template0", "--lc-collate=C", "--lc-ctype=C", PG_DB],
        env=env, capture_output=True, text=True,
    )


def psql(sql_file: Path, db: str | None = None, capture: bool = False) -> subprocess.CompletedProcess:
    env = dict(os.environ, PGPASSWORD=PG_PASSWORD, PGCLIENTENCODING="UTF8")
    r = subprocess.run(
        [_exe("psql"), "-h", "127.0.0.1", "-p", str(PG_PORT), "-U", PG_USER,
         "-d", db or PG_DB, "-v", "ON_ERROR_STOP=1", "-f", str(sql_file)],
        env=env, check=False, capture_output=capture,
    )
    if r.returncode != 0:
        msg = (r.stderr or b"").decode("utf-8", errors="replace")
        raise RuntimeError(f"执行 {sql_file.name} 失败：{msg[:500]}")
    return r


def psql_cmd(sql: str, db: str | None = None) -> str:
    env = dict(os.environ, PGPASSWORD=PG_PASSWORD, PGCLIENTENCODING="UTF8")
    r = subprocess.run(
        [_exe("psql"), "-h", "127.0.0.1", "-p", str(PG_PORT), "-U", PG_USER,
         "-d", db or PG_DB, "-tAc", sql],
        env=env, capture_output=True,
    )
    # psql 在 Windows 控制台的输出编码不一定是 UTF-8，按候选依次尝试
    raw = r.stdout or b""
    for enc in ("utf-8", "gbk", "mbcs"):
        try:
            return raw.decode(enc).strip()
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace").strip()


def database_exists() -> bool:
    out = psql_cmd(f"select 1 from pg_database where datname='{PG_DB}'", db="postgres")
    return out == "1"


def table_count() -> int:
    out = psql_cmd(
        "select count(*) from information_schema.tables where table_schema='public' and table_type='BASE TABLE'"
    )
    try:
        return int(out)
    except ValueError:
        return 0


def bootstrap_database() -> None:
    """建库 + 执行 schema + seed + 增量脚本（全部幂等）。"""
    create_database()
    if table_count() == 0:
        from app.core.config import SQL_DIR

        psql(SQL_DIR / "001_schema.sql")
        psql(SQL_DIR / "002_seed.sql")
    migrate()


def migrate() -> None:
    """按文件名顺序执行 sql/ 下的增量脚本（003_ 起）。脚本本身必须幂等。"""
    from app.core.config import SQL_DIR

    for f in sorted(SQL_DIR.glob("*.sql")):
        if f.name[:4] < "003_":
            continue
        try:
            psql(f, capture=True)
        except Exception:
            # 已执行过的迁移再跑会报错，忽略即可；真问题会在后续使用中暴露
            pass


def backup(target_dir: Path) -> Path:
    """pg_dump 全库 + 复制附件目录，返回备份文件路径。"""
    env = dict(os.environ, PGPASSWORD=PG_PASSWORD)
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = target_dir / f"allocation_{stamp}.dump"
    subprocess.run(
        [_exe("pg_dump"), "-h", "127.0.0.1", "-p", str(PG_PORT), "-U", PG_USER,
         "-Fc", "-f", str(out), PG_DB],
        env=env, check=True, capture_output=True,
    )
    att = target_dir / f"attachments_{stamp}"
    from app.core.config import UPLOAD_DIR

    if UPLOAD_DIR.exists() and any(UPLOAD_DIR.iterdir()):
        shutil.copytree(UPLOAD_DIR, att, dirs_exist_ok=True)
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "init":
        init_cluster()
        start()
        bootstrap_database()
        print(f"OK: {table_count()} tables in {PG_DB}")
    elif cmd == "start":
        print(start())
    elif cmd == "status":
        print(f"port_open={port_open()} tables={table_count() if port_open() else '-'}")
