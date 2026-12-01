"""P10 代付账单：各公司主体本月代付明细，按主体汇总并指定抵扣范围。"""
from __future__ import annotations

from nicegui import ui
from sqlalchemy import select

from app.core.models import AdvancePayment, VCompany, VProject
from app.services import importer as imp
from app.services.repo import audit, write_scope
from app.ui.layout import (
    MUTED,
    OK,
    TEXT,
    Ctx,
    card,
    data_table,
    money,
    muted,
    require_edit,
    stat,
)

SCOPES = {"office": "办公室整体（按流程抵扣）", "project": "抵消指定项目部"}


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    rows = _list(vid)
    total = sum(r["amount"] for r in rows)
    by_comp = imp.advance_summary(vid)

    with ui.row().classes("gap-3"):
        stat("代付笔数", f"{len(rows)} 条")
        stat("代付合计", money(total), TEXT)
        stat("涉及主体", f"{len({r['company'] for r in rows})}")

    with card("代付账单导入", "「乾宇收款应付账单」等，按公司主体记录本月代付金额"):
        with ui.row().classes("items-center gap-3"):
            path = ui.input("Excel 路径").props("outlined dense dark").style("min-width:460px")
            sheet = ui.input("工作表（留空自动识别）").props("outlined dense dark").style("width:220px")

            def do_import() -> None:
                if not require_edit(ctx.user):
                    return
                from pathlib import Path

                p = Path(path.value or "")
                if not p.exists():
                    ui.notify("文件不存在", type="warning")
                    return
                try:
                    r = imp.import_advance(vid, p, ctx.user.id, sheet.value or None)
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                if r["unknown_company"]:
                    ui.notify(f"导入 {r['rows']} 行；未识别主体：{r['unknown_company']}",
                              type="warning", multi_line=True)
                else:
                    ui.notify(f"导入 {r['rows']} 行", type="positive")
                ui.navigate.reload()

            ui.button("导入", on_click=do_import).props("unelevated")
        muted("未识别主体请先到「基础数据 → 公司主体/别名」补充，再重新导入。")

    if by_comp:
        with card("按主体汇总", "用于核对本期各品牌/公司的代付总额"):
            cols = [
                {"name": "company", "label": "公司主体", "field": "company", "align": "left"},
                {"name": "items", "label": "笔数", "field": "items", "align": "right"},
                {"name": "amount", "label": "金额", "field": "amount", "align": "right",
                 ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})"},
            ]
            data_table(cols, by_comp, height="auto", pagination=0)

    with card("代付明细", "offset_scope=project 时，该笔金额会抵扣指定项目部的应分摊额"):
        cols = [
            {"name": "company", "label": "主体", "field": "company", "align": "left"},
            {"name": "description", "label": "事项", "field": "description", "align": "left"},
            {"name": "amount", "label": "金额", "field": "amount", "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})"},
            {"name": "scope", "label": "抵扣范围", "field": "scope", "align": "left"},
            {"name": "project", "label": "抵扣项目部", "field": "project", "align": "left"},
            {"name": "id", "label": "", "field": "id", "align": "center"},
        ]
        for r in rows:
            r["scope"] = SCOPES.get(r["offset_scope"], r["offset_scope"])
        tb = data_table(cols, rows, height="46vh")
        tb.add_slot("body-cell-id", """
            <q-td :props="props">
              <q-btn dense flat size="sm" label="设置抵扣" @click="$parent.$emit('scope', props.row)" />
            </q-td>""")
        tb.on("scope", lambda e: _scope_dialog(ctx, vid, e.args))


def _list(vid: int) -> list[dict]:
    with write_scope() as s:
        rows = s.scalars(select(AdvancePayment).where(
            AdvancePayment.version_id == vid).order_by(AdvancePayment.id)).all()
        comps = {c.company_id: c.name for c in s.query(VCompany).where(VCompany.version_id == vid)}
        projs = {p.project_id: p.name for p in s.query(VProject).where(VProject.version_id == vid)}
        return [{
            "id": a.id,
            "company": comps.get(a.company_id, str(a.company_id)),
            "description": a.description or "",
            "amount": float(a.amount or 0),
            "offset_scope": a.offset_scope,
            "project": projs.get(a.offset_project_id, "") if a.offset_project_id else "",
            "project_id": a.offset_project_id,
        } for a in rows]


def _scope_dialog(ctx: Ctx, vid: int, row: dict) -> None:
    if not require_edit(ctx.user):
        return
    with write_scope() as s:
        projs = {p.project_id: p.name for p in s.query(VProject).where(VProject.version_id == vid)}

    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:440px"):
        ui.label(f"{row['company']} · {row['description']}").style(
            f"color:{TEXT};font-size:14px;font-weight:600")
        muted(f"金额 {money(row['amount'])}")
        scope = ui.select(SCOPES, value=row["offset_scope"], label="抵扣范围").props(
            "outlined dense dark").classes("w-full")
        proj = ui.select(projs, value=row["project_id"], label="抵扣项目部").props(
            "outlined dense dark clearable").classes("w-full")
        proj.set_visibility(row["offset_scope"] == "project")
        scope.on_value_change(lambda e: proj.set_visibility(e.value == "project"))

        def save() -> None:
            with write_scope() as s:
                a = s.get(AdvancePayment, row["id"])
                if not a or a.version_id != vid:
                    ui.notify("记录不存在", type="negative")
                    return
                a.offset_scope = scope.value
                a.offset_project_id = proj.value if scope.value == "project" else None
            audit(vid, "set_advance_scope", "advance_payment", row["id"],
                  {"scope": scope.value, "project": proj.value}, ctx.user.id)
            d.close()
            ui.notify("已更新", type="positive")
            ui.navigate.reload()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=d.close).props("flat")
            ui.button("保存", on_click=save).props("unelevated")
    d.open()
