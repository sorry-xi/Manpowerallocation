"""P15 个人费用汇总：按「人员 × 费用区分」汇总直接记到个人的费用（工资/社保等）。"""
from __future__ import annotations

from nicegui import ui

from app.services import calc as calc_svc
from app.ui.layout import (
    MUTED,
    OK,
    TEXT,
    Ctx,
    card,
    data_table,
    money,
    muted,
    stat,
)


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    rows = calc_svc.person_charges(vid)
    if not rows:
        with card("暂无个人费用", "费用明细中费用区分为「记到个人」的条目会汇总在这里"):
            muted("请先导入费用明细并执行计算。")
        return

    persons = {r["person"] for r in rows}
    total = sum(r["amount"] for r in rows)

    with ui.row().classes("gap-3"):
        stat("涉及人员", f"{len(persons)}")
        stat("费用条目", f"{len(rows)}")
        stat("合计金额", money(total), TEXT)

    # 透视：人员 × 费用区分
    classes = sorted({r["class"] for r in rows})
    pivot: dict[str, dict] = {}
    for r in rows:
        p = pivot.setdefault(r["person"], {"id": r["person"], "person": r["person"], "total": 0.0})
        p[r["class"]] = round(p.get(r["class"], 0) + r["amount"], 2)
        p["total"] = round(p["total"] + r["amount"], 2)

    with card("按人员透视", "行=人员，列=费用区分"):
        cols = [{"name": "person", "label": "人员", "field": "person", "align": "left",
                 "sortable": True, "style": "min-width:130px"}]
        for c in classes:
            cols.append({"name": c, "label": c, "field": c, "align": "right"})
        cols.append({"name": "total", "label": "合计", "field": "total", "align": "right"})
        rows_p = sorted(pivot.values(), key=lambda x: -x["total"])
        for r in rows_p:
            for c in classes:
                r.setdefault(c, 0)
        data_table(cols, rows_p, height="46vh")

    with card("明细分条", ""):
        cols = [
            {"name": "person", "label": "人员", "field": "person", "align": "left",
             "sortable": True},
            {"name": "class", "label": "费用区分", "field": "class", "align": "left"},
            {"name": "amount", "label": "金额", "field": "amount", "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})",
             "sortable": True},
        ]
        flat = [{"id": f"{r['person']}-{r['class']}", **r} for r in rows]
        data_table(cols, flat, height="40vh")
        ui.button("导出 Excel", on_click=lambda: _export(rows, classes)).props("flat dense")


def _export(rows: list[dict], classes: list[str]) -> None:
    import io

    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "个人费用汇总"
    hdr = ["人员"] + classes + ["合计"]
    ws.append(hdr)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F5597")

    pivot: dict[str, dict] = {}
    for r in rows:
        p = pivot.setdefault(r["person"], {})
        p[r["class"]] = p.get(r["class"], 0) + r["amount"]
    for person, d in sorted(pivot.items(), key=lambda kv: -sum(kv[1].values())):
        ws.append([person] + [round(d.get(c, 0), 2) for c in classes]
                  + [round(sum(d.values()), 2)])
    ws.column_dimensions["A"].width = 16
    for i in range(2, len(hdr) + 1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = 16
    ws.freeze_panes = "B2"
    buf = io.BytesIO()
    wb.save(buf)
    ui.download(buf.getvalue(), filename="个人费用汇总.xlsx")
