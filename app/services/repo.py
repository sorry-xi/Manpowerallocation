"""写入辅助：统一处理「存档后只读」的数据库异常与操作日志。"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.models import AuditLog


class ArchivedError(Exception):
    """版本已存档，禁止修改。"""


class BusinessError(Exception):
    """可直接展示给用户的业务错误。"""


def _translate(exc: DBAPIError) -> Exception:
    msg = str(getattr(exc, "orig", exc))
    if "已存档" in msg or "55000" in msg:
        return ArchivedError("该版本已存档，数据只读。请从该存档版本新建版本后再修改。")
    return exc


@contextmanager
def write_scope() -> Iterator[Session]:
    """写事务。遇到触发器抛出的「已存档」自动转成中文提示。

    注意：内部直接管理 Session，不能再嵌套 session_scope()，
    否则 with 拿到的会是生成器上下文而不是 Session。
    """
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except DBAPIError as exc:
        s.rollback()
        raise _translate(exc) from exc
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def audit(version_id: int | None, action: str, entity: str, entity_id: int | None = None,
          detail: dict | None = None, user_id: int | None = None) -> None:
    """写操作日志（独立事务，避免被业务回滚带走）。"""
    try:
        s = SessionLocal()
        try:
            s.add(AuditLog(version_id=version_id, action=action, entity=entity,
                           entity_id=entity_id, detail=detail or {}, user_id=user_id))
            s.commit()
        finally:
            s.close()
    except Exception:
        pass
