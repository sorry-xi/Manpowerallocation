"""登录、密码、权限。密码用 bcrypt 哈希。"""
from __future__ import annotations

from dataclasses import dataclass

import bcrypt

from app.core.db import session_scope
from app.core.models import AppUser


@dataclass
class CurrentUser:
    id: int
    username: str
    display_name: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def can_edit(self) -> bool:
        return self.role in ("admin", "editor")

    @property
    def role_label(self) -> str:
        return {"admin": "管理员", "editor": "录入员", "viewer": "只读"}.get(self.role, self.role)


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("ascii"))
    except ValueError:
        return False


def authenticate(username: str, password: str) -> CurrentUser | None:
    with session_scope() as s:
        user = (
            s.query(AppUser)
            .filter(AppUser.username == username.strip(), AppUser.is_active.is_(True))
            .one_or_none()
        )
        if user and verify_password(password, user.password_hash):
            return CurrentUser(user.id, user.username, user.display_name, user.role)
    return None


def list_users() -> list[tuple[int, str, str, str, bool]]:
    with session_scope() as s:
        return [
            (u.id, u.username, u.display_name, u.role, u.is_active)
            for u in s.query(AppUser).order_by(AppUser.id)
        ]
