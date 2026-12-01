"""界面外壳：深色主题、侧边栏导航、版本上下文、通用组件。

设计要点：
- 页面模块只需暴露 `render(user)` 或 `render(user, version_id)`，注册到 PAGES 即可被导航。
- 版本上下文由顶栏选择器统一维护，页面通过 `ctx.version_id` 读取。
- 所有写操作前用 `require_edit(user)` 校验权限，避免只读用户误触。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from nicegui import app, ui

from app.services.auth import CurrentUser

# ------------------------------------------------------------ 配色（深色）
BG = "#0f1419"
PANEL = "#171e26"
PANEL_2 = "#1e2731"
LINE = "#2a3644"
TEXT = "#e6edf3"
MUTED = "#8b9bad"
ACCENT = "#3b82f6"
OK = "#22c55e"
WARN = "#f59e0b"
DANGER = "#ef4444"


@dataclass
class Page:
    key: str
    title: str
    icon: str
    group: str
    builder: Callable
    needs_version: bool = True


@dataclass
class Ctx:
    """当前会话上下文：登录用户 + 当前选中的账期版本。"""

    user: CurrentUser | None = None
    version_id: int | None = None
    listeners: list[Callable] = field(default_factory=list)

    def set_version(self, vid: int | None) -> None:
        self.version_id = vid
        for fn in self.listeners:
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass


def current_user() -> CurrentUser | None:
    u = app.storage.user.get("user")
    if not u:
        return None
    return CurrentUser(u["id"], u["username"], u["display_name"], u["role"])


def login_user(u: CurrentUser) -> None:
    app.storage.user["user"] = {
        "id": u.id, "username": u.username,
        "display_name": u.display_name, "role": u.role,
    }


def logout_user() -> None:
    app.storage.user.pop("user", None)


def require_edit(user: CurrentUser | None) -> bool:
    if not user or not user.can_edit:
        ui.notify("当前账号无编辑权限", type="negative")
        return False
    return True


def require_admin(user: CurrentUser | None) -> bool:
    if not user or not user.is_admin:
        ui.notify("仅管理员可操作", type="negative")
        return False
    return True


# ------------------------------------------------------------ 页面注册表
PAGES: list[Page] = []


def register(page: Page) -> None:
    PAGES.append(page)


def page_route(page: Page) -> str:
    return f"/p/{page.key}"


# ------------------------------------------------------------ 通用组件
def card(title: str = "", subtitle: str = "") -> ui.card:
    c = ui.card().classes("w-full").style(
        f"background:{PANEL};border:1px solid {LINE};border-radius:12px;padding:16px;"
    )
    if title:
        with c:
            ui.label(title).style(f"color:{TEXT};font-size:15px;font-weight:600")
            if subtitle:
                ui.label(subtitle).style(f"color:{MUTED};font-size:12px;margin-top:-4px")
    return c


def muted(text: str):
    return ui.label(text).style(f"color:{MUTED};font-size:12px")


def stat(label: str, value: str, color: str = TEXT) -> None:
    with ui.column().classes("gap-0").style(
        f"background:{PANEL_2};border:1px solid {LINE};border-radius:10px;padding:10px 16px;min-width:130px"
    ):
        ui.label(label).style(f"color:{MUTED};font-size:12px")
        ui.label(value).style(f"color:{color};font-size:20px;font-weight:600")


def status_chip(status: str):
    text = {"draft": "草稿", "calculated": "已计算", "archived": "已存档"}.get(status, status)
    color = {"draft": MUTED, "calculated": OK, "archived": WARN}.get(status, MUTED)
    return ui.label(text).style(
        f"color:{color};border:1px solid {color}55;background:{color}18;"
        "border-radius:999px;padding:1px 8px;font-size:11px"
    )


def money(x) -> str:
    try:
        return f"{float(x):,.2f}"
    except (TypeError, ValueError):
        return "-"


def data_table(columns: list[dict], rows: list[dict], *, height: str = "60vh",
               pagination: int = 50) -> ui.table:
    t = ui.table(columns=columns, rows=rows, row_key="id",
                 pagination=pagination).classes("w-full").style(
        f"background:{PANEL};color:{TEXT};font-size:12px"
    )
    t.props(f"flat dense dark separator=cell wrap-cells")
    t.style(f"height:{height}")
    return t


# ------------------------------------------------------------ 主外壳
def shell(page_key: str, body: Callable, ctx: Ctx) -> None:
    """统一的页面外壳。body() 在内容区内渲染。"""
    user = ctx.user
    from app.services import period as period_svc

    ui.colors(primary=ACCENT)
    ui.dark_mode().enable()

    ui.add_head_html(f"""
    <style>
      body {{ background:{BG} !important; color:{TEXT}; }}
      .q-field__label, .q-field__native, .q-table tbody td {{ color:{TEXT} !important; }}
      .q-table thead th {{ color:{MUTED} !important; font-weight:600; background:{PANEL_2} !important; }}
      .q-table tbody tr:hover {{ background:{PANEL_2} !important; }}
      .q-card {{ box-shadow:none !important; }}
      .nav-item.active {{ background:{ACCENT}22 !important; color:{ACCENT} !important; }}
    </style>
    """)

    with ui.left_drawer(value=True, bordered=True).style(
        f"background:{PANEL};border-right:1px solid {LINE};width:210px"
    ).classes("p-0"):
        with ui.column().classes("w-full gap-1 p-3"):
            ui.label("人力分摊系统").style(f"color:{TEXT};font-size:15px;font-weight:700")
            muted("Cloudview Allocation")
            ui.separator().style(f"background:{LINE};margin:8px 0")

            groups: dict[str, list[Page]] = {}
            for p in PAGES:
                groups.setdefault(p.group, []).append(p)
            for gname, items in groups.items():
                ui.label(gname).style(f"color:{MUTED};font-size:11px;margin-top:8px;margin-left:6px")
                for p in items:
                    active = p.key == page_key
                    with ui.row().classes("w-full items-center gap-2 cursor-pointer nav-item").style(
                        f"border-radius:8px;padding:6px 8px;margin:1px 0;"
                        f"color:{ACCENT if active else TEXT};"
                        f"{'background:' + ACCENT + '22' if active else ''}"
                    ).on("click", lambda p=p: ui.navigate.to(page_route(p))):
                        ui.icon(p.icon).style("font-size:17px")
                        ui.label(p.title).style("font-size:13px")

    with ui.header().style(f"background:{PANEL};border-bottom:1px solid {LINE};height:56px"):
        with ui.row().classes("w-full items-center gap-4"):
            ui.label(next((p.title for p in PAGES if p.key == page_key), "")).style(
                f"color:{TEXT};font-size:15px;font-weight:600"
            )
            ui.space()

            versions = period_svc.list_versions()
            opts = {v["id"]: v["label"] for v in versions}
            sel = ui.select(opts, value=ctx.version_id, label="当前账期版本").props(
                "dense outlined dark options-dense"
            ).style("min-width:230px;font-size:12px")
            sel.on_value_change(lambda e: ctx.set_version(e.value))
            if ctx.version_id is None and versions:
                ctx.version_id = versions[0]["id"]
                sel.value = ctx.version_id

            if user:
                ui.label(f"{user.display_name}（{user.role_label}）").style(
                    f"color:{MUTED};font-size:12px"
                )
                ui.button("退出", on_click=lambda: (logout_user(), ui.navigate.to("/login"))) \
                    .props("flat dense").style(f"color:{MUTED}")
            ui.button(icon="refresh", on_click=lambda: ui.navigate.reload()) \
                .props("flat dense round").style(f"color:{MUTED}")

    with ui.column().classes("w-full p-4 gap-4").style(f"background:{BG}"):
        if not user:
            ui.navigate.to("/login")
            return
        body()
