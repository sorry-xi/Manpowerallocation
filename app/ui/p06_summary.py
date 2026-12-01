"""P06 名单汇总：项目部 × 人数/人头，可导出 Excel。"""
from __future__ import annotations

from nicegui import ui

from app.services import assignment as svc
from app.ui.layout import MUTED, OK, Ctx, card, data_table, muted, stat


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    rows = svc.summary_by_project(vid)
    detail = svc.summary_detail(vid)
    total_person = len({r["person_id"] for r in detail})
    total_hc = sum(r["headcount"] for r in rows)

    with ui.row().classes("gap-3"):
        stat("参与人数", f"{total_person}")
        stat("项目部", f"{len(rows)}")
        stat("人头合计", f"{total_hc:.2f}", OK)

    with card("项目部人头汇总", "由分摊名单自动生成，不需要手工维护"):
        with ui.row().classes("w-full items-center"):
            ui.space()
            ui.button("导出 Excel", on_click=lambda: _export(vid, rows)).props("unelevated dense")

        cols = [
            {"name": "project", "label": "项目部", "field": "project", "align": "left", "sortable": True},
            {"name": "persons", "label": "人数", "field": "persons", "align": "right", "sortable": True},
            {"name": "headcount", "label": "人头", "field": "headcount", "align": "right",
             ":format": "v => v.toFixed(4)", "sortable": True},
        ]
        tb = data_table(cols, [dict(r, id=r["project_id"]) for r in rows], height="50vh")
        tb.add_slot("top-right", """
            <q-input v-model="filter" dense outlined dark debounce="300" placeholder="搜索项目部"
                     style="width:200px" clearable />""")

    with card("逐人明细"):
        cols2 = [
            {"name": "person", "label": "姓名", "field": "person", "align": "left"},
            {"name": "project", "label": "项目部", "field": "project", "align": "left"},
            {"name": "share_text", "label": "占比", "field": "share_text", "align": "center"},
            {"name": "calc_headcount", "label": "人头", "field": "calc_headcount", "align": "right",
             ":format": "v => v.toFixed(4)"},
            {"name": "remark", "label": "备注", "field": "remark", "align": "left"},
        ]
        data_table(cols2, detail, height="42vh", pagination=100)


def _export(vid: int, rows: list[dict]) -> None:
    import io

    import openpyxl
    from nicegui import ui as _ui

    from app.services import period as period_svc

    v = period_svc.get_version(vid)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "名单汇总"
    ws.append(["项目部", "人数", "人头"])
    for r in rows:
        ws.append([r["project"], r["persons"], round(r["headcount"], 4)])
    ws2 = wb.create_sheet("逐人明细")
    ws2.append(["姓名", "项目部", "占比", "人头", "类型", "出勤天数", "覆盖原因", "备注"])
    for r in svc.summary_detail(vid):
        ws2.append([r["person"], r["project"], r["share_text"], round(r["calc_headcount"], 4),
                    r["change_type"], r["attendance_days"], r["override_reason"], r["remark"]])
    buf = io.BytesIO()
    wb.save(buf)
    _ui.download(buf.getvalue(), filename=f"名单汇总_{v['month']:%Y-%m}_v{v['version_no']}.xlsx")
