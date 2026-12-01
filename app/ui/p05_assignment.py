"""P05 人员分配：导入分摊名单、手工增改、人头覆盖/排除。"""
from __future__ import annotations

from decimal import Decimal

from nicegui import ui

from app.services import assignment as svc
from app.ui.layout import (
    DANGER,
    MUTED,
    MUTED as M,
    OK,
    TEXT,
    WARN,
    Ctx,
    card,
    data_table,
    money,
    muted,
    require_edit,
    stat,
)

CHANGE = {"full": "全月", "join": "本月入职", "leave": "离职", "transfer": "调岗"}


def build(ctx: Ctx) -> None:
    vid = ctx.version_id

    _import_card(ctx, vid)

    rows = svc.summary_detail(vid)
    total = sum(r["calc_headcount"] for r in rows)
    overridden = [r for r in rows if r["override_headcount"] is not None]

    with ui.row().classes("gap-3"):
        stat("分摊行数", f"{len(rows)}")
        stat("总人头", f"{total:.2f}", OK if abs(total - round(total)) < 0.005 else WARN)
        stat("项目部数", f"{len({r['project_id'] for r in rows})}")
        stat("人工覆盖", f"{len(overridden)}", WARN if overridden else MUTED)

    _table_card(ctx, vid, rows)


def _import_card(ctx: Ctx, vid: int) -> None:
    with card("导入分摊名单", "支持「2026.10月分摊名单」横向分块结构；会自动识别入职/离职/调岗备注"):
        with ui.row().classes("items-center gap-3"):
            path = ui.input("Excel 路径", placeholder=r"C:\...\2026年10月云璟汇办公室分摊明细.xlsx") \
                .props("outlined dense dark").style("min-width:520px")
            sheet = ui.input("工作表（留空自动识别）").props("outlined dense dark").style("width:200px")

            def do_import() -> None:
                if not require_edit(ctx.user):
                    return
                if not path.value:
                    ui.notify("请填写 Excel 路径", type="warning")
                    return
                from pathlib import Path

                from app.services.importer import import_roster

                try:
                    res = import_roster(vid, Path(path.value), ctx.user.id, sheet.value or None)
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                ui.notify(f"导入 {res['rows']} 行，新建人员 {len(res['created_persons'])}、"
                          f"项目部 {len(res['created_projects'])}", type="positive")
                ui.navigate.reload()

            ui.button("导入", on_click=do_import).props("unelevated")
            ui.button("下载模板", on_click=_download_template).props("flat")
        muted("导入会整体替换当前版本的分配表；已存档版本不受影响。")


def _download_template() -> None:
    """生成一个最小可用的分摊名单模板，方便用户整理后导入。"""
    from pathlib import Path

    import openpyxl
    from nicegui import app

    from app.core.config import UPLOAD_DIR

    f = UPLOAD_DIR / "分摊名单模板.xlsx"
    if not f.exists():
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "分摊名单"
        ws.append(["项目部", "姓名", "说明", "占比", "公司主体"])
        ws.append(["示例项目部/抖音一组", "张三", "", "1/1", "网狐"])
        ws.append(["示例项目部/抖音一组", "李四", "10.14入职，实际出勤14天", "1/2", "网狐"])
        wb.save(f)
    ui.download(f.read_bytes(), filename="分摊名单模板.xlsx")


def _table_card(ctx: Ctx, vid: int, rows: list[dict]) -> None:
    with card("分配明细", "同一人可分配给多个项目部；占比为分数（如 1/2 表示半个人头）"):
        with ui.row().classes("items-center gap-2 w-full"):
            search = ui.input(placeholder="搜索姓名 / 项目部").props(
                "outlined dense dark clearable").style("width:260px")
            ui.space()
            if require_edit_quiet(ctx):
                ui.button("新增一行", on_click=lambda: _edit_row(ctx, vid, None, rows)).props(
                    "unelevated dense")

        cols = [
            {"name": "person", "label": "姓名", "field": "person", "align": "left", "sortable": True},
            {"name": "project", "label": "项目部", "field": "project", "align": "left", "sortable": True},
            {"name": "company", "label": "主体", "field": "company", "align": "left"},
            {"name": "share_text", "label": "占比", "field": "share_text", "align": "center"},
            {"name": "change_type", "label": "类型", "field": "change_type", "align": "center"},
            {"name": "attendance_days", "label": "出勤", "field": "attendance_days", "align": "right"},
            {"name": "calc_headcount", "label": "人头", "field": "calc_headcount", "align": "right",
             ":format": "v => v.toFixed(4)"},
            {"name": "override_reason", "label": "覆盖原因", "field": "override_reason", "align": "left"},
            {"name": "id", "label": "", "field": "id", "align": "center"},
        ]
        data_rows = []
        for r in rows:
            d = dict(r)
            d["change_type"] = CHANGE.get(r["change_type"], r["change_type"])
            d["attendance_days"] = r["attendance_days"] if r["attendance_days"] is not None else ""
            data_rows.append(d)

        tb = data_table(cols, data_rows, height="52vh")
        tb.add_slot("body-cell-id", """
            <q-td :props="props">
              <q-btn dense flat size="sm" label="编辑" @click="$parent.$emit('edit', props.row)" />
              <q-btn dense flat size="sm" color="orange" label="覆盖" @click="$parent.$emit('ovr', props.row)" />
            </q-td>""")
        tb.on("edit", lambda e: _edit_row(ctx, vid, e.args, rows))
        tb.on("ovr", lambda e: _override_dialog(ctx, vid, e.args))
        search.bind_value_to(tb, "filter")


def require_edit_quiet(ctx: Ctx) -> bool:
    return bool(ctx.user and ctx.user.can_edit)


def _edit_row(ctx: Ctx, vid: int, row: dict | None, all_rows: list[dict]) -> None:
    if not require_edit(ctx.user):
        return
    from app.services import basic as bsvc

    r = row or {}
    persons = dict(bsvc.persons())
    projects = dict(bsvc.projects())
    companies = {0: "不指定"} | dict(bsvc.companies())

    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:460px"):
        ui.label("分摊明细").style("font-size:15px;font-weight:600")
        person = ui.select(persons, value=r.get("person_id"), label="人员",
                           with_input=True).props("outlined dense dark").classes("w-full")
        project = ui.select(projects, value=r.get("project_id"), label="项目部",
                            with_input=True).props("outlined dense dark").classes("w-full")
        company = ui.select(companies, value=r.get("company_id") or 0, label="公司主体").props(
            "outlined dense dark").classes("w-full")
        with ui.row().classes("w-full gap-2"):
            num = ui.number("占比分子", value=(r.get("share_num") if r else 1)).props(
                "outlined dense dark").classes("col")
            den = ui.number("分母", value=(r.get("share_den") if r else 1)).props(
                "outlined dense dark").classes("col")
        change = ui.select(CHANGE, value=r.get("change_type", "full"), label="变更类型").props(
            "outlined dense dark").classes("w-full")
        att = ui.number("实际出勤天数", value=r.get("attendance_days") or 0, format="%.2f").props(
            "outlined dense dark").classes("w-full")
        remark = ui.input("备注", value=r.get("remark") or "").props("outlined dense dark").classes("w-full")

        def save() -> None:
            try:
                svc.upsert_assignment(vid, {
                    "person_id": person.value, "project_id": project.value,
                    "company_id": company.value, "share_num": num.value, "share_den": den.value,
                    "change_type": change.value, "attendance_days": att.value if change.value != "full" else None,
                    "remark": remark.value,
                }, ctx.user.id, r.get("id"))
            except Exception as e:  # noqa: BLE001
                ui.notify(str(e), type="negative")
                return
            d.close()
            ui.navigate.reload()

        with ui.row().classes("w-full justify-between"):
            if r.get("id"):
                ui.button("删除", on_click=lambda: (svc.delete_assignment(vid, r["id"], ctx.user.id),
                                                   d.close(), ui.navigate.reload())) \
                    .props("flat color=negative")
            else:
                ui.element("div")
            with ui.row().classes("gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
    d.open()


def _override_dialog(ctx: Ctx, vid: int, row: dict) -> None:
    """人工覆盖某人某项目的人头（对齐全月验收表口径）。"""
    if not require_edit(ctx.user):
        return

    def clear() -> None:
        svc.override_headcount(vid, row["id"], None, "", ctx.user.id)
        d.close()
        ui.navigate.reload()

    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:420px"):
        ui.label(f"人工覆盖人头 · {row['person']} / {row['project']}").style(
            "font-size:14px;font-weight:600")
        muted(f"计算值 {row['calc_headcount']:.4f} ｜ 占比 {row['share_text']}")
        hv = ui.number("覆盖为人头", value=row["calc_headcount"], format="%.4f").props(
            "outlined dense dark").classes("w-full")
        reason = ui.input("原因（必填）", value=row.get("override_reason") or "",
                          placeholder="如：按 10 月验收表口径 41.5").props(
            "outlined dense dark").classes("w-full")

        def save() -> None:
            try:
                svc.override_headcount(vid, row["id"], hv.value, reason.value, ctx.user.id)
            except Exception as e:  # noqa: BLE001
                ui.notify(str(e), type="negative")
                return
            d.close()
            ui.notify("已覆盖", type="positive")
            ui.navigate.reload()

        with ui.row().classes("w-full justify-between"):
            ui.button("取消覆盖", on_click=clear).props("flat color=warning")
            with ui.row().classes("gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
    d.open()
