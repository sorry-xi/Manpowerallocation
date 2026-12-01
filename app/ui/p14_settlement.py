"""P14 项目部结算：池分摊 + 直接费用 − 代付抵扣 = 应分摊净额。"""
from __future__ import annotations

from nicegui import ui

from app.services import calc as calc_svc
from app.ui.layout import (
    MUTED,
    OK,
    TEXT,
    WARN,
    Ctx,
    card,
    data_table,
    money,
    muted,
    stat,
)


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    rows = calc_svc.settlement_rows(vid)
    if not rows:
        with card("尚未计算", "请先到「计算前检查」执行计算"):
            ui.button("去计算", on_click=lambda: ui.navigate.to("/p/p12")).props("unelevated")
        return

    pool_total = sum(r["pool_amount"] for r in rows)
    direct_total = sum(r["direct_amount"] for r in rows)
    adv_total = sum(r["advance_offset"] for r in rows)
    net_total = sum(r["net_amount"] for r in rows)

    with ui.row().classes("gap-3"):
        stat("池分摊合计", money(pool_total), TEXT)
        stat("直接费用", money(direct_total), TEXT)
        stat("代付抵扣", money(adv_total), WARN)
        stat("净额合计", money(net_total), OK)

    with card("项目部结算", "净额 = 池分摊 + 直接费用 − 代付抵扣；按净额绝对值排序"):
        cols = [
            {"name": "project", "label": "项目部", "field": "project", "align": "left",
             "sortable": True, "style": "min-width:240px"},
            {"name": "headcount", "label": "人头", "field": "headcount", "align": "right",
             ":format": "v => v.toFixed(2)", "sortable": True},
            {"name": "pool_amount", "label": "池分摊", "field": "pool_amount", "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})",
             "sortable": True},
            {"name": "direct_amount", "label": "直接费用", "field": "direct_amount", "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})"},
            {"name": "advance_offset", "label": "代付抵扣", "field": "advance_offset",
             "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})"},
            {"name": "net_amount", "label": "应分摊净额", "field": "net_amount", "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})",
             "sortable": True},
        ]
        v = sum(r["headcount"] for r in rows)
        footnote = f"合计：人头 {v:.2f}｜池分摊 {money(pool_total)}｜直接 {money(direct_total)}｜" \
                   f"抵扣 {money(adv_total)}｜净额 {money(net_total)}"
        muted(footnote)
        data_table(cols, rows, height="62vh")
        with ui.row().classes("gap-2"):
            ui.button("导出 Excel", on_click=lambda: _export(rows)).props("flat dense")


def _export(rows: list[dict]) -> None:
    import io

    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "项目部结算"
    hdr = ["项目部", "人头", "池分摊", "直接费用", "代付抵扣", "应分摊净额"]
    ws.append(hdr)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F5597")
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append([r["project"], round(r["headcount"], 4), round(r["pool_amount"], 2),
                   round(r["direct_amount"], 2), round(r["advance_offset"], 2),
                   round(r["net_amount"], 2)])
    ws.append([])
    ws.append(["合计", round(sum(r["headcount"] for r in rows), 2),
               round(sum(r["pool_amount"] for r in rows), 2),
               round(sum(r["direct_amount"] for r in rows), 2),
               round(sum(r["advance_offset"] for r in rows), 2),
               round(sum(r["net_amount"] for r in rows), 2)])
    ws.column_dimensions["A"].width = 36
    for col in "BCDEF":
        ws.column_dimensions[col].width = 16
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    ui.download(buf.getvalue(), filename="项目部结算.xlsx")
