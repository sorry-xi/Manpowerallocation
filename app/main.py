"""应用入口：启动内置 PostgreSQL → 建库/迁移 → 注册页面 → 启动 NiceGUI。

运行：
    python -m app.main
或双击 start.bat
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nicegui import app, ui  # noqa: E402

from app.core import pg_runtime  # noqa: E402
from app.ui import layout  # noqa: E402
from app.ui.layout import Ctx, Page, current_user, page_route, shell  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("alloc")


def boot_database() -> None:
    log.info("启动内置 PostgreSQL ...")
    pg_runtime.start(wait=60)
    pg_runtime.bootstrap_database()
    from app.ui.login import ensure_default_admin

    ensure_default_admin()
    log.info("数据库就绪，表数量：%s", pg_runtime.table_count())


def register_pages() -> None:
    """从集中注册表加载 18 个页面（按需 import，避免循环依赖）。"""
    from app.ui import pages as page_registry

    existing = {p.key for p in layout.PAGES}
    for p in page_registry.load():
        if p.key not in existing:
            layout.register(p)


def build_routes() -> None:
    @ui.page("/login")
    def _login() -> None:
        from app.ui.login import login_page

        login_page()

    @ui.page("/")
    def _index() -> None:
        if not current_user():
            ui.navigate.to("/login")
            return
        nav = layout.PAGES
        if not nav:
            ui.label("没有可用页面")
            return
        ui.navigate.to(page_route(nav[0]))

    for page in layout.PAGES:
        ui.page(page_route(page))(make_view(page))


def make_view(page: Page):
    def view() -> None:
        user = current_user()
        if not user:
            ui.navigate.to("/login")
            return
        ctx = Ctx(user=user)

        from app.services import period as period_svc

        ctx.version_id = period_svc.current_version_id()
        if ctx.version_id is None:
            vers = period_svc.list_versions()
            ctx.version_id = vers[0]["id"] if vers else None

        def body() -> None:
            if page.needs_version and ctx.version_id is None:
                ui.label("请先在「账期与版本」中创建账期").style("color:#f59e0b")
                return
            if page.needs_version:
                # 让页面内切换版本后能整页刷新
                page.builder(ctx)
            else:
                page.builder(ctx)

        shell(page.key, body, ctx)

    view.__name__ = f"view_{page.key}"
    return view


def main() -> None:
    boot_database()
    register_pages()
    build_routes()
    from app.core.config import APP_PORT

    log.info("界面地址：http://127.0.0.1:%s", APP_PORT)
    ui.run(
        host="127.0.0.1",
        port=APP_PORT,
        title="人力分摊系统",
        storage_secret="alloc-system-local-secret",
        reload=False,
        show=True,
        favicon="💰",
        dark=True,
    )


if __name__ == "__main__":
    main()
