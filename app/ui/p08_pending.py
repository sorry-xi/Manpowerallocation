"""P08 待归类：钉钉流水（付款单/报销/备用金）逐条或批量归类到人员/品牌/项目。"""
from __future__ import annotations

from nicegui import ui

from app.services import expense as esvc
from app.ui.layout import (
    DANGER,
    MUTED,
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

HANDLING_HINT = {
    "pool": "按人头分摊到各项目部（需选费用池）",
    "person": "记到指定人员（需选人员对象）",
    "project": "直接记入指定项目部",
    "defer": "暂存，计算时忽略",
    "none": "不分摊，仅记录",
    "record_only": "只记录，不影响分摊",
}


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    stats = esvc.pending_stats(vid)
    pend = stats.get("pending", {"count": 0, "amount": 0})
    cls_n = stats.get("classified", {"count": 0, "amount": 0})
    exc_n = stats.get("excluded", {"count": 0, "amount": 0})

    with ui.row().classes("gap-3"):
        stat("待归类", f"{pend['count']} 条", WARN if pend["count"] else OK)
        stat("待归类金额", money(pend["amount"]), TEXT)
        stat("已归类", f"{cls_n['count']} 条", OK)
        stat("不纳入", f"{exc_n['count']} 条", MUTED)

    _main(ctx, vid)


def _main(ctx: Ctx, vid: int) -> None:
    with card("待归类流水", "勾选多行后可批量归类；审批编号重复的会标红提醒（可能是重复付款）"):
        with ui.row().classes("items-center gap-3 w-full"):
            kw = ui.input(placeholder="搜索摘要 / 项目 / 审批编号").props(
                "outlined dense dark clearable").style("width:280px")
            show_all = ui.checkbox("显示已处理").props("dense dark")
            ui.space()
            ui.button("归类所选", on_click=lambda: _classify_dialog(ctx, vid, table)).props(
                "unelevated dense")
            ui.button("不纳入", on_click=lambda: _exclude_dialog(ctx, vid, table)).props(
                "flat dense color=warning")
            ui.button("撤销处理", on_click=lambda: _revert(ctx, vid, table)).props(
                "flat dense")

        state = {"rows": []}
        cols = [
            {"name": "sel", "label": "", "field": "sel", "align": "center"},
            {"name": "doc_date", "label": "日期", "field": "doc_date", "align": "left"},
            {"name": "approval_no", "label": "审批编号", "field": "approval_no", "align": "left"},
            {"name": "project_text", "label": "项目", "field": "project_text", "align": "left"},
            {"name": "description", "label": "摘要", "field": "description", "align": "left"},
            {"name": "amount", "label": "金额", "field": "amount", "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})"},
            {"name": "status", "label": "状态", "field": "status", "align": "center"},
            {"name": "id", "label": "", "field": "id", "align": "center"},
        ]

        def reload() -> None:
            rows = esvc.pending_rows(vid, kw.value or "", only_pending=not show_all.value)
            state["rows"] = rows
            for r in rows:
                r["sel"] = False
                r["status"] = {"pending": "待归类", "classified": "已归类",
                               "excluded": "不纳入"}.get(r["status"], r["status"])
            table.rows = rows
            table.update()

        with ui.column().classes("w-full"):
            table = data_table(cols, [], height="58vh", pagination=0)
        table.props("selection=multiple")
        table.add_slot("body-cell-id", """
            <q-td :props="props">
              <q-badge v-if="props.row.is_dup" color="red" label="编号重复" />
            </q-td>""")
        kw.on_value_change(lambda _: reload())
        show_all.on_value_change(lambda _: reload())
        reload()


def _picked(table) -> list[dict]:
    return list(table.selected or [])


def _classify_dialog(ctx: Ctx, vid: int, table) -> None:
    if not require_edit(ctx.user):
        return
    picked = _picked(table)
    if not picked:
        ui.notify("请先勾选待归类流水", type="warning")
        return
    d0 = esvc.version_dicts(vid)
    classes = {k: v["name"] for k, v in d0["classes"].items()}
    pools = d0["pools"]

    total = sum(float(r["amount"] or 0) for r in picked)
    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:620px;max-width:760px"):
        ui.label(f"归类 {len(picked)} 条 · 合计 {money(total)}").style(
            f"color:{TEXT};font-size:15px;font-weight:600")
        muted("被勾选的流水会合并成一条费用明细（金额合计），并按下方对象拆分。")

        cls = ui.select(classes, label="费用区分", with_input=True).props(
            "outlined dense dark").classes("w-full")
        hint = ui.label("").style(f"color:{MUTED};font-size:12px")
        pool = ui.select(pools, label="费用池（费用区分为进池时分摊用）").props(
            "outlined dense dark clearable").classes("w-full")

        def on_cls(e) -> None:
            info = d0["classes"].get(e.value) or {}
            h = info.get("handling", "")
            hint.text = HANDLING_HINT.get(h, "")
            pool.set_visibility(h == "pool")
        cls.on_value_change(on_cls)
        pool.set_visibility(False)

        persons = ui.select(d0["persons"], label="分摊到人员（可多选）", multiple=True,
                            with_input=True).props("outlined dense dark").classes("w-full")
        brands = ui.select(d0["brands"], label="分摊到品牌（可多选）", multiple=True,
                           with_input=True).props("outlined dense dark").classes("w-full")
        projects = ui.select(d0["projects"], label="分摊到项目部（可多选）", multiple=True,
                             with_input=True).props("outlined dense dark").classes("w-full")
        split = ui.select({"equal": "平均拆分给每个对象", "full": "每个对象各记全额"},
                          value="equal", label="拆分方式").props(
            "outlined dense dark").classes("w-full")
        desc = ui.input("统一改摘要（留空沿用原摘要）").props(
            "outlined dense dark").classes("w-full")

        def save() -> None:
            try:
                r = esvc.classify_rows(
                    vid, [x["id"] for x in picked], class_id=cls.value,
                    pool_id=pool.value, person_ids=persons.value or [],
                    brand_ids=brands.value or [], project_ids=projects.value or [],
                    split_method=split.value, description_override=desc.value or None,
                    user_id=ctx.user.id)
            except Exception as e:  # noqa: BLE001
                ui.notify(str(e), type="negative")
                return
            d.close()
            ui.notify(f"已归类 {r['rows']} 条", type="positive")
            ui.navigate.reload()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=d.close).props("flat")
            ui.button("确认归类", on_click=save).props("unelevated")
    d.open()


def _exclude_dialog(ctx: Ctx, vid: int, table) -> None:
    if not require_edit(ctx.user):
        return
    picked = _picked(table)
    if not picked:
        ui.notify("请先勾选流水", type="warning")
        return
    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:460px"):
        ui.label(f"不纳入分摊 · {len(picked)} 条").style(
            f"color:{TEXT};font-size:15px;font-weight:600")
        muted("例如：非本公司费用、已作废、由他人代付等。原因会写入审计日志。")
        reason = ui.input("原因（必填）", placeholder="如：非本账期费用，已在 9 月入账").props(
            "outlined dense dark").classes("w-full")

        def save() -> None:
            try:
                r = esvc.exclude_rows(vid, [x["id"] for x in picked], reason.value or "",
                                      ctx.user.id)
            except Exception as e:  # noqa: BLE001
                ui.notify(str(e), type="negative")
                return
            d.close()
            ui.notify(f"已标记 {r['rows']} 条不纳入", type="positive")
            ui.navigate.reload()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=d.close).props("flat")
            ui.button("确认", on_click=save).props("unelevated color=warning")
    d.open()


def _revert(ctx: Ctx, vid: int, table) -> None:
    if not require_edit(ctx.user):
        return
    picked = _picked(table)
    if not picked:
        ui.notify("请先勾选流水", type="warning")
        return
    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:420px"):
        ui.label(f"撤销 {len(picked)} 条的处理结果？").style(
            f"color:{TEXT};font-size:15px;font-weight:600")
        muted("已归类的会删除对应费用明细，流水回到待归类；已排除的清空原因。")
        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=d.close).props("flat")
            ui.button("确认撤销", on_click=lambda: _do_revert(ctx, vid, d, picked)).props(
                "unelevated color=negative")
    d.open()


def _do_revert(ctx: Ctx, vid: int, d, picked: list[dict]) -> None:
    try:
        r = esvc.revert_rows(vid, [x["id"] for x in picked], ctx.user.id)
    except Exception as e:  # noqa: BLE001
        ui.notify(str(e), type="negative")
        return
    d.close()
    ui.notify(f"已撤销 {r['rows']} 条，删除明细 {r['deleted_items']} 条", type="positive")
    ui.navigate.reload()
