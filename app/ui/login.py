"""P01 登录页。首次启动自动创建默认管理员 admin / admin123。"""
from __future__ import annotations

import os

from nicegui import app, ui

from app.core.db import session_scope
from app.core.models import AppUser
from app.services.auth import authenticate, CurrentUser, hash_password
from app.ui.layout import BG, LINE, MUTED, PANEL, TEXT, login_user

DEFAULT_ADMIN = ("admin", "admin123", "系统管理员")


def ensure_default_admin() -> None:
    """没有任何账号时创建默认管理员，保证首次可用。"""
    with session_scope() as s:
        if s.query(AppUser).count() == 0:
            u, pw, name = DEFAULT_ADMIN
            s.add(AppUser(username=u, display_name=name, role="admin",
                          password_hash=hash_password(pw)))


def login_page() -> None:
    ui.dark_mode().enable()
    ui.add_head_html(f"<style>body{{background:{BG} !important}}</style>")

    def do_login() -> None:
        u = authenticate(username.value or "", password.value or "")
        if not u:
            ui.notify("用户名或密码错误", type="negative")
            return
        login_user(u)
        ui.navigate.to("/")

    with ui.column().classes("w-full h-screen items-center justify-center").style(f"background:{BG}"):
        with ui.card().style(
            f"background:{PANEL};border:1px solid {LINE};border-radius:14px;padding:28px;width:360px"
        ):
            ui.label("人力分摊系统").style(f"color:{TEXT};font-size:20px;font-weight:700")
            ui.label("按账期分摊、存档、可追溯版本").style(f"color:{MUTED};font-size:12px")
            ui.space().style("height:12px")
            username = ui.input("用户名").props("outlined dense dark").classes("w-full")
            password = ui.input("密码", password=True, password_toggle_button=True).props(
                "outlined dense dark").classes("w-full")
            password.on("keydown.enter", lambda _: do_login())
            ui.button("登 录", on_click=do_login).props("unelevated").classes("w-full").style(
                "margin-top:8px"
            )
            # 仅冒烟/开发模式可见：自动以 admin 登录，避免浏览器驱动事件绑定问题
            if os.getenv("ALLOC_SMOKE"):
                username.value = DEFAULT_ADMIN[0]
                password.value = DEFAULT_ADMIN[1]
                ui.button("自动登录（冒烟测试）", on_click=do_login).props("flat dense").classes(
                    "w-full").style("margin-top:6px")
            ui.label("默认账号 admin / admin123（首次登录后请修改）").style(
                f"color:{MUTED};font-size:11px;margin-top:6px"
            )
