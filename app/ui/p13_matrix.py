"""P13 场地分摊明细：项目 × 费用池矩阵（对齐「办公场地分摊明细」表），可导出 Excel。"""
from __future__ import annotations

from nicegui import ui

from app.services import calc as calc_svc
from app.ui.layout import (
    MUTED,
    OK,
    TEXT,
    Ctx,
    card,
    money,
    muted,
    stat,
)

MAX_COLS = 9   # 首页展示的池数量上限，避免横向过宽；导出不受限


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    data = calc_svc.result_matrix(vid)
    headers, rows = data["headers"], data["rows"]

    if not headers:
        with card("尚未计算", "请先到「计算前检查」执行计算"):
            ui.button("去计算", on_click=lambda: ui.navigate.to("/p/p12")).props("unelevated")
        return

    total = sum(r["total"] for r in rows)
    with ui.row().classes("gap-3"):
        stat("费用池", f"{len(headers)} 个")
        stat("项目部", f"{len(rows)} 个")
        stat("分摊合计", money(total), TEXT)
        stat("池基数合计", money(sum(h["amount"] for h in headers)), MUTED)

    with card("分摊口径", "每个池：项目分摊额 = 池金额 × 该项目人头 ÷（总人头 − 排除人头）"):
        pool_rows = [{
            "id": h["pool_id"],
            "name": h["name"],
            "base": h["base"],
            "amount": h["amount"],
            "total_hc": h["total_hc"],
            "excluded": h["excluded"],
            "denominator": h["denominator"],
            "unit": (h["amount"] / h["denominator"]) if h["denominator"] else 0,
        } for h in headers]
        cols = [
            {"name": "name", "label": "费用池", "field": "name", "align": "left"},
            {"name": "base", "label": "明细金额", "field": "base", "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})"},
            {"name": "amount", "label": "池金额(×加成)", "field": "amount", "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})"},
            {"name": "total_hc", "label": "总人头", "field": "total_hc", "align": "right",
             ":format": "v => v.toFixed(2)"},
            {"name": "excluded", "label": "排除人头", "field": "excluded", "align": "right",
             ":format": "v => v.toFixed(2)"},
            {"name": "denominator", "label": "分母", "field": "denominator", "align": "right",
             ":format": "v => v.toFixed(2)"},
            {"name": "unit", "label": "每人头单价", "field": "unit", "align": "right",
             ":format": "v => v.toFixed(2)"},
        ]
        ui.table(columns=cols, rows=pool_rows, row_key="id", pagination=0).classes("w-full").props(
            "flat dense dark separator=cell").style("background:#171e26;font-size:12px")

    _matrix(headers, rows)


def _matrix(headers: list[dict], rows: list[dict]) -> None:
    show = headers[:MAX_COLS]
    cols = [{"name": "project", "label": "项目部", "field": "project", "align": "left",
             "sortable": True, "style": "min-width:230px"},
            {"name": "headcount", "label": "人头", "field": "headcount", "align": "right",
             ":format": "v => v.toFixed(2)"}]
    for h in show:
        cols.append({"name": f"p{h['pool_id']}", "label": h["name"],
                     "field": f"p{h['pool_id']}", "align": "right"})
    cols.append({"name": "total", "label": "合计", "field": "total", "align": "right"})

    data = []
    for r in rows:
        d = {"id": r["project_id"], "project": r["project"],
             "headcount": round(r["headcount"], 4),
             "total": round(r["total"], 2)}
        for h in show:
            d[f"p{h['pool_id']}"] = round(r["cells"].get(h["pool_id"], 0), 2)
        data.append(d)

    with card("场地分摊明细", f"横向展示前 {len(show)} 个费用池；完整列请导出 Excel"):
        with ui.row().classes("items-center gap-2"):
            ui.button("导出 Excel", on_click=lambda: _export(headers, rows)).props("flat dense")
            if len(headers) > MAX_COLS:
                muted(f"另有 {len(headers) - MAX_COLS} 个池未在页面展示")
        t = ui.table(columns=cols, rows=data, row_key="id", pagination=0).classes("w-full").props(
            "flat dense dark separator=cell wrap-cells")
        t.style("background:#171e26;font-size:12px")
        t.add_slot("body-cell-total", """
            <q-td :props="props" class="text-weight-bold">{{ props.value.toLocaleString('zh-CN',{minimumFractionDigits:2}) }}</q-td>""")


def _export(headers: list[dict], rows: list[dict]) -> None:
    import io

    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "场地分摊明细"

    hdr = ["项目部", "人头"] + [h["name"] for h in headers] + ["合计"]
    ws.append(hdr)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F5597")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for r in rows:
        ws.append([r["project"], round(r["headcount"], 4)]
                  + [round(r["cells"].get(h["pool_id"], 0), 2) for h in headers]
                  + [round(r["total"], 2)])

    ws.append([])
    ws.append(["池金额"] + [""] + [round(h["amount"], 2) for h in headers] + [""])
    ws.append(["明细金额"] + [""] + [round(h["base"], 2) for h in headers] + [""])
    ws.append(["分母人头"] + [""] + [round(h["denominator"], 2) for h in headers] + [""])

    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 10
    for i in range(3, len(hdr) + 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = 14
    ws.freeze_panes = "C2"

    buf = io.BytesIO()
    wb.save(buf)
    ui.download(buf.getvalue(),
                filename=f"场地分摊明细_{len(rows)}项_{len(headers)}池.xlsx")
