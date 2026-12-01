"""P04 规则设置：费用区分（处理方式）、费用池（加成系数）、人员分摊排除项目部。"""
from __future__ import annotations

from decimal import Decimal

from nicegui import ui

from app.services import basic as svc
from app.ui.layout import Ctx, card, data_table, money, muted, require_edit

HANDLING = {
    "pool": "进池分摊（按人头）",
    "person": "记到个人",
    "project": "记入项目",
    "defer": "暂存待定",
    "none": "不分摊",
    "record_only": "只记录",
}


def build(ctx: Ctx) -> None:
    with card("规则设置", "费用区分决定每条费用怎么处理；费用池的加成系数默认 1.1"):
        tabs = ui.tabs().props("dense dark align=left").style("background:transparent")
        with tabs:
            ui.tab("class", "费用区分")
            ui.tab("pool", "费用池与加成")
            ui.tab("excl", "人员分摊排除项目部")
        panels = ui.tab_panels(tabs, value="class").classes("w-full").style("background:transparent")
        with panels:
            with ui.tab_panel("class"):
                _class_panel(ctx)
            with ui.tab_panel("pool"):
                _pool_panel(ctx)
            with ui.tab_panel("excl"):
                _exclusion_panel(ctx)


def _class_panel(ctx: Ctx) -> None:
    rows = svc.expense_classes()
    for r in rows:
        r["handling_label"] = HANDLING.get(r["handling"], r["handling"])

    def edit(row: dict) -> None:
        if not require_edit(ctx.user):
            return
        with ui.dialog() as d, ui.card().style("background:#171e26;min-width:400px"):
            name = ui.input("名称", value=row["name"]).props("outlined dense dark").classes("w-full")
            h = ui.select(HANDLING, value=row["handling"], label="处理方式").props(
                "outlined dense dark").classes("w-full")
            order = ui.number("排序", value=row.get("sort_order") or 100).props(
                "outlined dense dark").classes("w-full")
            active = ui.switch("启用", value=bool(row.get("is_active", True))).props("dark")

            def save() -> None:
                try:
                    svc.save_expense_class(name.value, h.value, int(order.value or 100),
                                           bool(active.value), ctx.user.id, row["id"])
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                d.close()
                ui.navigate.reload()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
        d.open()

    tb = data_table([
        {"name": "name", "label": "费用区分", "field": "name", "align": "left"},
        {"name": "handling_label", "label": "处理方式", "field": "handling_label", "align": "left"},
        {"name": "is_active", "label": "启用", "field": "is_active"},
        {"name": "id", "label": "", "field": "id", "align": "center"},
    ], rows, height="auto")
    tb.add_slot("body-cell-id", """
        <q-td :props="props">
          <q-btn dense flat size="sm" label="编辑" @click="$parent.$emit('edit', props.row)" />
        </q-td>""")
    tb.on("edit", lambda e: edit(e.args))


def _pool_panel(ctx: Ctx) -> None:
    rows = svc.cost_pools()
    src_label = {"items": "费用明细", "broadband": "宽带账单", "manual": "手工录入", "recurring": "固定摊销"}
    for r in rows:
        r["src"] = src_label.get(r["source_type"], r["source_type"])
        r["markup_f"] = float(r["markup"])

    def edit(row: dict) -> None:
        if not require_edit(ctx.user):
            return
        with ui.dialog() as d, ui.card().style("background:#171e26;min-width:420px"):
            name = ui.input("费用池名称", value=row["name"]).props("outlined dense dark").classes("w-full")
            src = ui.select(src_label, value=row["source_type"], label="金额来源").props(
                "outlined dense dark").classes("w-full")
            mk = ui.number("加成系数", value=float(row["markup"]), format="%.2f").props(
                "outlined dense dark").classes("w-full")
            order = ui.number("排序", value=row.get("sort_order") or 100).props(
                "outlined dense dark").classes("w-full")
            active = ui.switch("启用", value=bool(row.get("is_active", True))).props("dark")

            def save() -> None:
                try:
                    svc.save_cost_pool(name.value, src.value, Decimal(str(mk.value or 1)),
                                       int(order.value or 100), bool(active.value), ctx.user.id, row["id"])
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                d.close()
                ui.navigate.reload()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
        d.open()

    tb = data_table([
        {"name": "name", "label": "费用池", "field": "name", "align": "left", "sortable": True},
        {"name": "src", "label": "来源", "field": "src", "align": "left"},
        {"name": "markup_f", "label": "加成", "field": "markup_f", "align": "right",
         ":format": "v => v.toFixed(2)"},
        {"name": "is_active", "label": "启用", "field": "is_active"},
        {"name": "id", "label": "", "field": "id", "align": "center"},
    ], rows, height="58vh")
    tb.add_slot("body-cell-id", """
        <q-td :props="props">
          <q-btn dense flat size="sm" label="编辑" @click="$parent.$emit('edit', props.row)" />
        </q-td>""")
    tb.on("edit", lambda e: edit(e.args))
    muted("加成系数：池金额 = 明细合计 × 系数。Boss 账号按只乘一次 1.1 的口径设置。")


def _exclusion_panel(ctx: Ctx) -> None:
    """某费用池排除某项目部（如 前台、淑华、Boss 费用部分项目不分摊）。"""
    from app.core.db import session_scope
    from app.core.models import VCostPool, VPoolExclusion, VProject

    vid = ctx.version_id
    pools = []
    with session_scope() as s:
        pools = [(p.pool_id, p.name) for p in s.query(VCostPool)
                 .where(VCostPool.version_id == vid).order_by(VCostPool.sort_order)]
        projects = [(p.project_id, p.name) for p in s.query(VProject)
                    .where(VProject.version_id == vid).order_by(VProject.sort_order)]
        excl = [(x.pool_id, x.project_id, x.person_id, x.reason if hasattr(x, "reason") else "")
                for x in s.query(VPoolExclusion).where(VPoolExclusion.version_id == vid)]

    pn = dict(pools)
    jn = dict(projects)

    with ui.row().classes("items-end gap-3"):
        pool_sel = ui.select(dict(pools), label="费用池").props("outlined dense dark").style("width:220px")
        prj_sel = ui.select(dict(projects), label="排除项目部").props("outlined dense dark").style("width:260px")

        def add() -> None:
            if not require_edit(ctx.user):
                return
            if not pool_sel.value or not prj_sel.value:
                ui.notify("请选择费用池与项目部", type="warning")
                return
            from app.services.repo import write_scope

            with write_scope() as s:
                dup = s.query(VPoolExclusion).filter(
                    VPoolExclusion.version_id == vid,
                    VPoolExclusion.pool_id == pool_sel.value,
                    VPoolExclusion.project_id == prj_sel.value).first()
                if not dup:
                    s.add(VPoolExclusion(version_id=vid, pool_id=pool_sel.value,
                                         project_id=prj_sel.value))
            ui.notify("已添加排除规则", type="positive")
            ui.navigate.reload()

        ui.button("添加排除", on_click=add).props("unelevated")

    rows = [{"id": f"{a}-{b}", "pool": pn.get(a, a), "project": jn.get(b, b)}
            for a, b, _p, _r in excl if b]
    data_table([
        {"name": "pool", "label": "费用池", "field": "pool", "align": "left"},
        {"name": "project", "label": "不分摊项目部", "field": "project", "align": "left"},
    ], rows, height="auto")
    muted("排除后该池的分母会扣掉这些项目部的人头，且这些项目不参与该池分摊。")
