"""P02 账期与版本。"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from nicegui import ui

from app.services import period as svc
from app.ui.layout import (
    Ctx,
    card,
    data_table,
    money,
    muted,
    require_admin,
    require_edit,
    shell,
    stat,
    status_chip,
)


def build(ctx: Ctx) -> None:
    user = ctx.user

    def refresh() -> None:
        ui.navigate.reload()

    # ---------------- 新建月份
    with card("新建账期 / 月份", "每月一个账期，默认生成 v1 草稿版本"):
        with ui.row().classes("items-end gap-3"):
            month = ui.input("账期月份", value=f"{date.today():%Y-%m}", placeholder="2026-11").props(
                "outlined dense dark").style("width:160px")
            days = ui.number("本月应出勤天数", value=22, format="%.2f").props(
                "outlined dense dark").style("width:160px")

            from app.services.period import list_versions

            vers = list_versions()
            copy_opts = {0: "不复制"} | {v["id"]: v["label"] for v in vers}
            copy_from = ui.select(copy_opts, value=0, label="复制上期人员分配").props(
                "outlined dense dark").style("width:220px")

            def do_create() -> None:
                if not require_edit(user):
                    return
                try:
                    y, m = [int(x) for x in (month.value or "").split("-")]
                except ValueError:
                    ui.notify("月份格式应为 YYYY-MM", type="negative")
                    return
                try:
                    vid = svc.create_period_month(
                        date(y, m, 1), Decimal(str(days.value or 22)), user.id,
                        int(copy_from.value) or None,
                    )
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                ui.notify(f"已创建账期并生成版本 #{vid}", type="positive")
                ctx.set_version(vid)
                refresh()

            ui.button("创建账期", on_click=do_create).props("unelevated")

    # ---------------- 版本列表
    periods = svc.list_periods()
    with card("账期与版本", "存档版本只读；同一账期可保留多版以便对比"):
        if not periods:
            muted("还没有任何账期，先在上方新建。")
            return

        for p in periods:
            with ui.row().classes("w-full items-center gap-3").style(
                f"border-left:3px solid {ACCENT_LINE};padding-left:10px;margin-top:12px"
            ):
                ui.label(f"{p['month']:%Y年%m月}").style("font-size:14px;font-weight:600")
                muted(f"{len(p['versions'])} 个版本")

            for v in p["versions"]:
                cur = "（当前生效）" if v["is_current"] else ""
                with ui.row().classes("w-full items-center gap-3").style(
                    f"background:{PANEL_ROW};border:1px solid {ACCENT_LINE};"
                    "border-radius:10px;padding:8px 12px;margin:4px 0"
                ):
                    ui.label(f"v{v['version_no']}{cur}").style("font-size:13px;width:110px")
                    status_chip(v["status"])
                    muted(f"应出勤 {v['required_days']:g} 天")
                    ui.label(v["change_reason"] or "").style("font-size:12px;color:#8b9bad")
                    ui.space()

                    if not v["is_current"] and v["status"] != "archived":
                        ui.button("设为生效", on_click=lambda v=v: _set_current(ctx, v["id"])).props(
                            "flat dense").style("font-size:12px")

                    if v["status"] != "archived":
                        def edit_days(v=v) -> None:
                            _days_dialog(ctx, v)

                        ui.button("应出勤", on_click=edit_days).props("flat dense").style(
                            "font-size:12px")
                        ui.button("入职折算", on_click=lambda v=v: _prorate_dialog(ctx, v)).props(
                            "flat dense").style("font-size:12px")
                        ui.button("存档", on_click=lambda v=v: _archive(ctx, v["id"])).props(
                            "flat dense color=orange").style("font-size:12px")


ACCENT_LINE = "#2a3644"
PANEL_ROW = "#1e2731"


def _set_current(ctx: Ctx, vid: int) -> None:
    if not require_edit(ctx.user):
        return
    svc.set_current(vid, ctx.user.id)
    ctx.set_version(vid)
    ui.notify("已设为当前生效版本", type="positive")
    ui.navigate.reload()


def _archive(ctx: Ctx, vid: int) -> None:
    if not require_admin(ctx.user):
        return
    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:340px"):
        ui.label("确认存档？").style("font-size:15px;font-weight:600")
        muted("存档后该版本数据不可再修改，用于对外出具结果。")
        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=d.close).props("flat")
            ui.button("确认存档", on_click=lambda: (svc.archive(vid, ctx.user.id),
                                                   d.close(),
                                                   ui.notify("已存档", type="positive"),
                                                   ui.navigate.reload())).props("unelevated color=orange")
    d.open()


def _days_dialog(ctx: Ctx, v: dict) -> None:
    if not require_edit(ctx.user):
        return
    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:320px"):
        ui.label("调整应出勤天数").style("font-size:15px;font-weight:600")
        muted("修改后会按新天数重算入离职/调岗人员人头。")
        n = ui.number("应出勤天数", value=v["required_days"], format="%.2f").props(
            "outlined dense dark").classes("w-full")

        def save() -> None:
            try:
                svc.update_required_days(v["id"], Decimal(str(n.value or 0)), ctx.user.id)
            except Exception as e:  # noqa: BLE001
                ui.notify(str(e), type="negative")
                return
            d.close()
            ui.notify("已重算人头", type="positive")
            ui.navigate.reload()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=d.close).props("flat")
            ui.button("保存", on_click=save).props("unelevated")
    d.open()


def _prorate_dialog(ctx: Ctx, v: dict) -> None:
    """入职折算开关：默认按出勤折算，关闭则全部按名单占比直取。"""
    if not require_edit(ctx.user):
        return
    from app.core.db import session_scope
    from app.core.models import PeriodVersion

    with session_scope() as s:
        cur = bool(s.get(PeriodVersion, v["id"]).prorate_joiners)

    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:380px"):
        ui.label("入职折算口径").style("font-size:15px;font-weight:600")
        muted("开启：本月入职/离职/调岗按（实际出勤 ÷ 应出勤）× 占比 计算人头。")
        muted("关闭：一律取名单占比，用于与历史手工表口径对齐。")
        sw = ui.switch("按出勤折算人头", value=cur).props("dark")

        def save() -> None:
            n = svc.set_prorate_joiners(v["id"], bool(sw.value), ctx.user.id)
            d.close()
            ui.notify(f"已切换口径，重算 {n} 行", type="positive")
            ui.navigate.reload()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=d.close).props("flat")
            ui.button("保存并重算", on_click=save).props("unelevated")
    d.open()
