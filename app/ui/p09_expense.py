"""P09 费用明细：查看/新增/修改费用，多选人员-品牌-项目部，附件凭证。"""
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

SPLIT_LABEL = {"equal": "平均拆分", "full": "各记全额"}


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    st = esvc.item_stats(vid)

    with ui.row().classes("gap-3"):
        stat("有效明细", f"{st['count']} 条")
        stat("有效金额", money(st["amount"]), TEXT)
        stat("其中进池", money(st["pool_amount"]), OK)
        stat("不分摊", f"{st['excluded']} 条", MUTED)
        stat("缺对象", f"{st['no_target']} 条", DANGER if st["no_target"] else OK)

    _list(ctx, vid)


def _list(ctx: Ctx, vid: int) -> None:
    d0 = esvc.version_dicts(vid)
    classes = {k: v["name"] for k, v in d0["classes"].items()}

    with card("费用明细", "金额默认不含 1.1 加成；费用池会在计算时统一加成"):
        with ui.row().classes("items-center gap-3 w-full"):
            kw = ui.input(placeholder="搜索事项 / 审批编号").props(
                "outlined dense dark clearable").style("width:260px")
            cls = ui.select({0: "全部费用区分"} | classes, value=0, label="费用区分").props(
                "outlined dense dark").style("width:200px")
            only_ex = ui.checkbox("只看不分摊").props("dense dark")
            ui.space()
            if ctx.user and ctx.user.can_edit:
                ui.button("新增费用", on_click=lambda: _edit_dialog(ctx, vid, None)).props(
                    "unelevated dense")

        cols = [
            {"name": "paid_date", "label": "日期", "field": "paid_date", "align": "left"},
            {"name": "description", "label": "事项", "field": "description", "align": "left"},
            {"name": "class", "label": "费用区分", "field": "class", "align": "left"},
            {"name": "pool", "label": "费用池", "field": "pool", "align": "left"},
            {"name": "targets_text", "label": "分摊对象", "field": "targets_text", "align": "left"},
            {"name": "share_amount", "label": "金额", "field": "share_amount", "align": "right",
             ":format": "v => v.toLocaleString('zh-CN',{minimumFractionDigits:2})"},
            {"name": "source", "label": "来源", "field": "source", "align": "center"},
            {"name": "flag", "label": "标记", "field": "flag", "align": "center"},
            {"name": "id", "label": "操作", "field": "id", "align": "center"},
        ]

        def load_rows() -> list[dict]:
            rows = esvc.list_items(vid, kw.value or "",
                                   (cls.value or None),
                                   bool(only_ex.value))
            for r in rows:
                r["targets_text"] = "、".join(r["targets"]) or ("—" if not r["is_excluded"] else "")
                r["flag"] = "不分摊" if r["is_excluded"] else ("有附件" if r["has_attachment"] else "")
            return rows

        with ui.column().classes("w-full"):
            table = data_table(cols, load_rows(), height="52vh", pagination=0)
        table.add_slot("body-cell-id", """
            <q-td :props="props">
              <q-btn dense flat size="sm" label="编辑" @click="$parent.$emit('edit', props.row)" />
              <q-btn dense flat size="sm" color="blue" label="附件" @click="$parent.$emit('att', props.row)" />
            </q-td>""")
        table.on("edit", lambda e: _edit_dialog(ctx, vid, int(e.args["id"])))
        table.on("att", lambda e: _attachment_dialog(ctx, vid, int(e.args["id"])))
        kw.on_value_change(lambda _: (setattr(table, "rows", load_rows()), table.update()))
        cls.on_value_change(lambda _: (setattr(table, "rows", load_rows()), table.update()))
        only_ex.on_value_change(lambda _: (setattr(table, "rows", load_rows()), table.update()))


def _edit_dialog(ctx: Ctx, vid: int, item_id: int | None) -> None:
    if not require_edit(ctx.user):
        return
    detail = esvc.item_detail(vid, item_id) if item_id else None
    d0 = (detail or {}).get("dicts") or esvc.version_dicts(vid)
    classes = {k: v["name"] for k, v in d0["classes"].items()}
    r = detail or {}

    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:680px;max-width:820px"):
        ui.label("编辑费用明细" if item_id else "新增费用明细").style(
            f"color:{TEXT};font-size:15px;font-weight:600")

        with ui.row().classes("w-full gap-3"):
            paid = ui.input("发生日期").props("outlined dense dark mask='####-##-##'").classes("col")
            paid.value = r.get("paid_date").isoformat() if r.get("paid_date") else ""
            approval = ui.input("审批编号", value=r.get("approval_no") or "").props(
                "outlined dense dark").classes("col")
        desc = ui.input("事项说明", value=r.get("description") or "").props(
            "outlined dense dark").classes("w-full")

        with ui.row().classes("w-full gap-3"):
            cls = ui.select(classes, value=r.get("class_id"), label="费用区分",
                            with_input=True).props("outlined dense dark").classes("col")
            pool = ui.select(d0["pools"], value=r.get("pool_id"), label="费用池").props(
                "outlined dense dark clearable").classes("col")

        handling_hint = ui.label("").style(f"color:{MUTED};font-size:12px")

        def refresh_hint() -> None:
            info = d0["classes"].get(cls.value) or {}
            h = info.get("handling", "")
            handling_hint.text = {
                "pool": "进池分摊：金额会按项目部人头分摊（含 1.1 加成）",
                "person": "记到个人：请在下方选人员",
                "project": "记入项目：请在下方选项目部",
                "none": "不分摊：只做记录，不参与分配",
                "record_only": "只记录：不参与分配",
                "defer": "暂存：计算时忽略，后续再处理",
            }.get(h, "")
            if h != "pool":
                pool.set_value(None)
                pool.set_visibility(False)
            else:
                pool.set_visibility(True)
        cls.on_value_change(lambda _: refresh_hint())
        refresh_hint()

        with ui.row().classes("w-full gap-3"):
            paid_amt = ui.number("付款金额", value=r.get("paid_amount") or 0, format="%.2f").props(
                "outlined dense dark").classes("col")
            share_amt = ui.number("分摊金额", value=r.get("share_amount") or 0, format="%.2f").props(
                "outlined dense dark").classes("col")
            markup = ui.checkbox("金额已含 1.1", value=bool(r.get("markup_included"))).props(
                "dense dark").classes("col")

        ui.separator().style("background:#2a3644;margin:6px 0")
        ui.label("分摊对象（可多选，人员/品牌/项目部任选组合）").style(
            f"color:{MUTED};font-size:12px")
        persons = ui.select(d0["persons"], value=r.get("person_ids") or [], multiple=True,
                            label="人员", with_input=True).props(
            "outlined dense dark").classes("w-full")
        brands = ui.select(d0["brands"], value=r.get("brand_ids") or [], multiple=True,
                           label="品牌", with_input=True).props(
            "outlined dense dark").classes("w-full")
        projects = ui.select(d0["projects"], value=r.get("project_ids") or [], multiple=True,
                             label="项目部", with_input=True).props(
            "outlined dense dark").classes("w-full")
        split = ui.select(SPLIT_LABEL, value=r.get("split_method") or "equal",
                          label="拆分方式").props("outlined dense dark").classes("w-full")

        ui.separator().style("background:#2a3644;margin:6px 0")
        with ui.row().classes("w-full items-center gap-3"):
            excluded = ui.checkbox("不分摊", value=bool(r.get("is_excluded"))).props("dense dark")
            ex_reason = ui.input("不分摊原因", value=r.get("exclude_reason") or "").props(
                "outlined dense dark").classes("col")

        def save() -> None:
            try:
                esvc.save_item(vid, {
                    "paid_date": paid.value or None,
                    "approval_no": approval.value,
                    "description": desc.value,
                    "class_id": cls.value,
                    "pool_id": pool.value,
                    "paid_amount": paid_amt.value,
                    "share_amount": share_amt.value,
                    "markup_included": markup.value,
                    "person_ids": persons.value or [],
                    "brand_ids": brands.value or [],
                    "project_ids": projects.value or [],
                    "split_method": split.value,
                    "is_excluded": excluded.value,
                    "exclude_reason": ex_reason.value,
                }, ctx.user.id, item_id)
            except Exception as e:  # noqa: BLE001
                ui.notify(str(e), type="negative")
                return
            d.close()
            ui.notify("已保存", type="positive")
            ui.navigate.reload()

        with ui.row().classes("w-full justify-between"):
            if item_id:
                ui.button("删除", on_click=lambda: _do_delete(ctx, vid, item_id, d)).props(
                    "flat color=negative")
            else:
                ui.element("div")
            with ui.row().classes("gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
    d.open()


def _do_delete(ctx: Ctx, vid: int, item_id: int, d) -> None:
    try:
        esvc.delete_item(vid, item_id, ctx.user.id)
    except Exception as e:  # noqa: BLE001
        ui.notify(str(e), type="negative")
        return
    d.close()
    ui.notify("已删除", type="positive")
    ui.navigate.reload()


def _attachment_dialog(ctx: Ctx, vid: int, item_id: int) -> None:
    """附件凭证：按费用明细挂 PDF/图片，存档时一并保留。"""
    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:560px"):
        ui.label("附件凭证").style(f"color:{TEXT};font-size:15px;font-weight:600")
        box = ui.column().classes("w-full gap-1")

        def refresh() -> None:
            box.clear()
            files = esvc.attachments(vid, item_id)
            if not files:
                with box:
                    muted("暂无附件")
            for f in files:
                with box:
                    with ui.row().classes("w-full items-center gap-2").style(
                            "border:1px solid #2a3644;border-radius:8px;padding:6px 10px"):
                        ui.icon("attach_file").style(f"color:{MUTED};font-size:16px")
                        ui.label(f["file_name"]).style(f"color:{TEXT};font-size:12px")
                        ui.label(f"{f['size'] / 1024:.0f} KB").style(
                            f"color:{MUTED};font-size:11px")
                        ui.space()
                        ui.button("下载", on_click=lambda p=f["path"], n=f["file_name"]:
                                  ui.download(open(p, "rb").read(), filename=n)) \
                            .props("flat dense size=sm")
                        if ctx.user and ctx.user.can_edit:
                            ui.button(icon="delete", on_click=lambda a=f["id"]: (
                                esvc.delete_attachment(vid, a, ctx.user.id), refresh())) \
                                .props("flat dense round size=sm color=negative")

        refresh()

        async def on_upload(e) -> None:
            if not require_edit(ctx.user):
                return
            content = await e.file.read()
            esvc.add_attachment(vid, item_id, e.file.name, content, ctx.user.id)
            ui.notify(f"已上传 {e.file.name}", type="positive")
            refresh()

        if ctx.user and ctx.user.can_edit:
            ui.upload(on_upload=on_upload, auto_upload=True, multiple=True,
                      max_file_size=30 * 1024 * 1024).props(
                'flat dense label="上传凭证（PDF/图片/Excel，≤30MB）"').classes("w-full")

        with ui.row().classes("w-full justify-end"):
            ui.button("关闭", on_click=d.close).props("flat")
    d.open()
