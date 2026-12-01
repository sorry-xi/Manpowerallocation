"""P07 导入中心：集中处理各类 Excel 导入，显示导入结果与未识别项。"""
from __future__ import annotations

from pathlib import Path

from nicegui import ui

from app.ui.layout import DANGER, MUTED, OK, WARN, Ctx, card, data_table, muted, require_edit

IMPORTS = [
    ("roster", "分摊名单", "人员对应项目部的占比关系"),
    ("expense", "费用明细", "费用区分、分摊类别、金额（池金额来源）"),
    ("broadband", "宽带账单", "按地址核对宽带费用，可指定进哪个池"),
    ("advance", "代付账单", "各公司主体本月代付金额，用于抵扣"),
    ("recurring", "每月固定支出", "Boss 账号等长期摊销，按月自动带入"),
    ("dingtalk", "钉钉流水", "付款单/报销单/备用金，进入待归类"),
]


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    with card("导入中心", "支持整个 Excel 文件一次导入多张表；也可分表单独导入"):
        path = ui.input("Excel 文件路径", placeholder=r"C:\Users\...\2026年10月云璟汇办公室分摊明细.xlsx") \
            .props("outlined dense dark").classes("w-full")
        result = ui.column().classes("w-full gap-1")

        def do_all() -> None:
            if not require_edit(ctx.user):
                return
            p = Path(path.value or "")
            if not p.exists():
                ui.notify("文件不存在", type="negative")
                return
            result.clear()
            from app.services import excel_import as xi

            sheets = xi.sheet_names(p)
            _log(result, f"工作表：{sheets}", MUTED)
            for kind, label, _desc in IMPORTS:
                try:
                    r = _run_import(kind, vid, p, ctx.user.id, sheets)
                except Exception as e:  # noqa: BLE001
                    _log(result, f"{label}：失败 - {e}", DANGER)
                    continue
                _log(result, f"{label}：{r}", OK if "失败" not in str(r) else DANGER)

        ui.button("一键导入全部", on_click=do_all).props("unelevated")

    for kind, label, desc in IMPORTS:
        with card(label, desc):
            with ui.row().classes("items-center gap-3 w-full"):
                sheet = ui.input("指定工作表（可留空）").props("outlined dense dark").style("width:240px")

                def one(kind=kind, sheet=sheet) -> None:
                    if not require_edit(ctx.user):
                        return
                    p = Path(path.value or "")
                    if not p.exists():
                        ui.notify("请先在上方填写 Excel 路径", type="warning")
                        return
                    try:
                        r = _run_import(kind, vid, p, ctx.user.id,
                                        [sheet.value] if sheet.value else None)
                    except Exception as e:  # noqa: BLE001
                        ui.notify(str(e), type="negative")
                        return
                    ui.notify(f"{label} 导入完成：{r}", type="positive")

                ui.button(f"导入{label}", on_click=one).props("flat dense")
                muted("重复导入同一文件会被拦截，避免重复计费")


def _log(box, text: str, color: str) -> None:
    import json

    msg = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False, default=str)
    with box:
        ui.label(msg).style(f"color:{color};font-size:12px")


def _run_import(kind: str, vid: int, p: Path, uid: int, sheets: list[str] | None) -> dict:
    from app.services import excel_import as xi
    from app.services import importer as imp

    names = sheets or xi.sheet_names(p)
    sheet = None
    if kind == "expense":
        sheet = next((s for s in names if "费用明细" in s), None)
    elif kind == "roster":
        sheet = next((s for s in names if "分摊名单" in s), None)
    elif kind == "broadband":
        sheet = next((s for s in names if "宽带" in s), None)
    elif kind == "advance":
        sheet = next((s for s in names if "应付账单" in s), None)
    elif kind == "recurring":
        sheet = next((s for s in names if "固定支出" in s), None)

    if kind == "roster":
        r = imp.import_roster(vid, p, uid, sheet)
        return {"rows": r["rows"], "新建人员": len(r.get("created_persons", [])),
                "新建项目部": len(r.get("created_projects", []))}
    if kind == "expense":
        r = imp.import_expense(vid, p, uid, sheet)
        return {"rows": r["rows"], "未识别区分": r["unknown_class"],
                "未识别池": r["unknown_pool"], "缺对象": r["missing_target"]}
    if kind == "broadband":
        r = imp.import_broadband(vid, p, uid, sheet)
        return {"rows": r["rows"], "按地址": r["by_address"]}
    if kind == "advance":
        r = imp.import_advance(vid, p, uid, sheet)
        return {"rows": r["rows"], "未识别主体": r["unknown_company"]}
    if kind == "recurring":
        r1 = imp.import_recurring(vid, p, uid, sheet)
        r2 = imp.generate_recurring(vid, uid)
        return {"登记模板": r1, "生成明细": r2}
    if kind == "dingtalk":
        total, detail = 0, {}
        for s in names:
            if "付款" in s or "报销" in s or "备用金" in s:
                r = imp.import_dingtalk(vid, p, uid, s)
                detail[s] = r["rows"]
                total += r["rows"]
        return {"合计": total, "分表": detail}
    raise ValueError(kind)
