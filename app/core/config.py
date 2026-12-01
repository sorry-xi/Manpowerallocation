"""全局配置。所有可调项集中在这里，便于部署时改。"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]   # app/core/config.py -> 项目根目录

# ---------------- 数据库 ----------------
PG_HOST = os.getenv("ALLOC_PG_HOST", "127.0.0.1")
PG_PORT = int(os.getenv("ALLOC_PG_PORT", "55432"))
PG_USER = os.getenv("ALLOC_PG_USER", "alloc")
PG_PASSWORD = os.getenv("ALLOC_PG_PASSWORD", "alloc")
PG_DB = os.getenv("ALLOC_PG_DB", "allocation")

DATABASE_URL = os.getenv(
    "ALLOC_DATABASE_URL",
    f"postgresql+psycopg://{PG_USER}:{PG_PASSWORD}@{PG_HOST}:{PG_PORT}/{PG_DB}",
)

# ---------------- 文件 ----------------
UPLOAD_DIR = Path(os.getenv("ALLOC_UPLOAD_DIR", BASE_DIR / "uploads"))
BACKUP_DIR = Path(os.getenv("ALLOC_BACKUP_DIR", BASE_DIR / "backups"))
SQL_DIR = BASE_DIR / "sql"

# 单次上传限制（字节）
MAX_UPLOAD_BYTES = int(os.getenv("ALLOC_MAX_UPLOAD", 80 * 1024 * 1024))

# ---------------- 服务 ----------------
HOST = os.getenv("ALLOC_HOST", "0.0.0.0")
PORT = int(os.getenv("ALLOC_PORT", "8080"))
APP_HOST = os.getenv("ALLOC_APP_HOST", "127.0.0.1")
APP_PORT = int(os.getenv("ALLOC_APP_PORT", "8080"))
STORAGE_SECRET = os.getenv("ALLOC_STORAGE_SECRET", "change-me-in-production-alloc-2026")

# ---------------- 业务默认值 ----------------
DEFAULT_MARKUP = 1.1
# 分摊结果保留小数位
MONEY_SCALE = 2

# 角色
ROLE_ADMIN = "admin"
ROLE_EDITOR = "editor"
ROLE_VIEWER = "viewer"
ROLE_LABELS = {"admin": "管理员", "editor": "录入员", "viewer": "只读"}

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
