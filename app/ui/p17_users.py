"""P17 用户与日志：账号管理（管理员）+ 操作审计日志。"""
from __future__ import annotations

from sqlalchemy import select

from nicegui import ui

from app.core.models import AppUser, AuditLog
from app.services.auth import hash_password
from app.services.repo import BusinessError, write_scope
from app.ui.layout import (
    DANGER,
    MUTED,
    OK,
    TEXT,
    WARN,
    Ctx,
    card,
    data_table,
    muted,
    require_admin,
    stat,
)

ROLES = {"admin": "管理员", "editor": "录入员", "viewer": "只读"}


def build(ctx: Ctx) -> None:
    if not ctx.user or not ctx.user.is_admin:
        with card("权限不足", "仅管理员可访问用户管理"):
            muted("请联系管理员开通权限。")
        return

    users = []
    with write_scope() as s:
        for u in s.query(AppUser).order_by(AppUser.id):
            users.append({"id": u.id, "username": u.username, "display_name": u.display_name,
                          "role": u.role, "role_label": ROLES.get(u.role, u.role),
                          "active": u.is_active})

    with ui.row().classes("gap-3"):
        stat("账号数", f"{len(users)}")
        stat("管理员", f"{sum(1 for u in users if u['role'] == 'admin')}")
        stat("停用", f"{sum(1 for u in users if not u['active'])}", MUTED)

    with card("账号管理", "管理员可维护账号；录入员可编辑业务数据；只读只能查看"):
        with ui.row().classes("w-full justify-end"):
            ui.button("新增账号", on_click=lambda: _edit_dialog(ctx, None)).props("unelevated dense")
        cols = [
            {"name": "username", "label": "登录名", "field": "username", "align": "left"},
            {"name": "display_name", "label": "姓名", "field": "display_name", "align": "left"},
            {"name": "role_label", "label": "角色", "field": "role_label", "align": "center"},
            {"name": "active_text", "label": "状态", "field": "active_text", "align": "center"},
            {"name": "id", "label": "", "field": "id", "align": "center"},
        ]
        rows = [{**u, "active_text": "启用" if u["active"] else "停用",
                 "id_text": u["id"]} for u in users]
        tb = data_table(cols, [{**r, "id": r["id"]} for r in rows], height="auto", pagination=0)
        tb.add_slot("body-cell-id", """
            <q-td :props="props">
              <q-btn dense flat size="sm" label="编辑" @click="$parent.$emit('edit', props.row)" />
            </q-td>""")
        tb.on("edit", lambda e: _edit_dialog(ctx, int(e.args["id"])))

    _logs()


def _edit_dialog(ctx: Ctx, user_id: int | None) -> None:
    if not require_admin(ctx.user):
        return
    r: dict = {}
    if user_id:
        with write_scope() as s:
            u = s.get(AppUser, user_id)
            if u:
                r = {"username": u.username, "display_name": u.display_name,
                     "role": u.role, "active": u.is_active}

    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:440px"):
        ui.label("编辑账号" if user_id else "新增账号").style(
            f"color:{TEXT};font-size:15px;font-weight:600")
        username = ui.input("登录名", value=r.get("username", "")).props(
            "outlined dense dark").classes("w-full")
        display = ui.input("姓名", value=r.get("display_name", "")).props(
            "outlined dense dark").classes("w-full")
        role = ui.select(ROLES, value=r.get("role", "editor"), label="角色").props(
            "outlined dense dark").classes("w-full")
        password = ui.input("密码" + ("（留空不修改）" if user_id else ""),
                            password=True, password_toggle_button=True).props(
            "outlined dense dark").classes("w-full")
        active = ui.checkbox("启用", value=r.get("active", True)).props("dense dark")

        def save() -> None:
            try:
                if not (username.value or "").strip():
                    raise BusinessError("登录名不能为空")
                if not (display.value or "").strip():
                    raise BusinessError("姓名不能为空")
                if not user_id and not (password.value or "").strip():
                    raise BusinessError("新账号必须设置密码")
                with write_scope() as s:
                    if user_id:
                        u = s.get(AppUser, user_id)
                        if not u:
                            raise BusinessError("账号不存在")
                    else:
                        exists = s.scalar(select(AppUser).where(
                            AppUser.username == username.value.strip()))
                        if exists:
                            raise BusinessError("登录名已存在")
                        u = AppUser(username=username.value.strip(), password_hash="")
                        s.add(u)
                    u.username = username.value.strip()
                    u.display_name = display.value.strip()
                    u.role = role.value
                    u.is_active = bool(active.value)
                    if password.value:
                        u.password_hash = hash_password(password.value)
            except Exception as e:  # noqa: BLE001
                ui.notify(str(e), type="negative")
                return
            d.close()
            ui.notify("已保存", type="positive")
            ui.navigate.reload()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=d.close).props("flat")
            ui.button("保存", on_click=save).props("unelevated")
    d.open()


def _logs() -> None:
    with write_scope() as s:
        rows = s.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(500)).all()
        unames = {u.id: u.display_name for u in s.query(AppUser)}
        data = [{
            "id": a.id,
            "time": a.created_at.strftime("%Y-%m-%d %H:%M:%S") if a.created_at else "",
            "user": unames.get(a.user_id, "系统") if a.user_id else "系统",
            "action": a.action,
            "entity": a.entity,
            "version_id": a.version_id or "",
            "detail": str(a.detail)[:120] if a.detail else "",
        } for a in rows]

    with card("操作日志", "最近 500 条；含存档、计算、导入、人工覆盖等关键动作"):
        cols = [
            {"name": "time", "label": "时间", "field": "time", "align": "left"},
            {"name": "user", "label": "操作人", "field": "user", "align": "left"},
            {"name": "action", "label": "动作", "field": "action", "align": "left"},
            {"name": "entity", "label": "对象", "field": "entity", "align": "left"},
            {"name": "version_id", "label": "版本", "field": "version_id", "align": "center"},
            {"name": "detail", "label": "详情", "field": "detail", "align": "left"},
        ]
        data_table(cols, data, height="46vh")
