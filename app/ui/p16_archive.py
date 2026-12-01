"""P16 存档与版本：存档、版本列表、版本差异对比。"""
from __future__ import annotations

from nicegui import ui

from app.services import period as period_svc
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
    require_admin,
    stat,
    status_chip,
)


def build(ctx: Ctx) -> None:
    periods = period_svc.list_periods()
    versions = [v for p in periods for v in p["versions"]]
    archived = sum(1 for v in versions if v["status"] == "archived")
    draft = sum(1 for v in versions if v["status"] != "archived")

    with ui.row().classes("gap-3"):
        stat("账期", f"{len(periods)}")
        stat("版本", f"{len(versions)}")
        stat("已存档", f"{archived}", OK)
        stat("进行中", f"{draft}", WARN if draft else MUTED)

    with card("版本清单", "存档后该版本数据永久只读，后续调整只能在新版本中进行"):
        for p in periods:
            with ui.row().classes("w-full items-center gap-2").style(
                    f"margin-top:10px;border-bottom:1px solid #2a3644;padding-bottom:4px"):
                ui.icon("calendar_month").style(f"color:{MUTED};font-size:16px")
                ui.label(f"{p['month']:%Y 年 %m 月}").style(
                    f"color:{TEXT};font-size:14px;font-weight:600")
            cols = [
                {"name": "version_no", "label": "版本", "field": "version_no", "align": "center"},
                {"name": "status", "label": "状态", "field": "status", "align": "center"},
                {"name": "required_days", "label": "应出勤", "field": "required_days", "align": "right"},
                {"name": "reason", "label": "变更原因", "field": "reason", "align": "left"},
                {"name": "created", "label": "创建", "field": "created", "align": "left"},
                {"name": "archived", "label": "存档", "field": "archived", "align": "left"},
                {"name": "id", "label": "操作", "field": "id", "align": "center"},
            ]
            rows = []
            for v in p["versions"]:
                rows.append({
                    "id": v["id"],
                    "version_no": f"v{v['version_no']}" + ("　生效" if v["is_current"] else ""),
                    "status": v["status"],
                    "required_days": v["required_days"],
                    "reason": v["change_reason"] or "",
                    "created": v["created_at"].strftime("%Y-%m-%d %H:%M") if v["created_at"] else "",
                    "archived": v["archived_at"].strftime("%Y-%m-%d %H:%M") if v["archived_at"] else "",
                })
            tb = data_table(cols, rows, height="auto", pagination=0)
            tb.add_slot("body-cell-status", """
                <q-td :props="props">
                  <q-badge :color="props.value==='archived' ? 'orange'
                    : (props.value==='calculated' ? 'green' : 'grey')"
                    :label="props.value==='archived' ? '已存档'
                    : (props.value==='calculated' ? '已计算' : '草稿')" />
                </q-td>""")
            tb.add_slot("body-cell-id", """
                <q-td :props="props">
                  <q-btn dense flat size="sm" label="查看" @click="$parent.$emit('view', props.row)" />
                  <q-btn dense flat size="sm" color="orange" label="存档"
                    :disable="props.row.status==='archived'"
                    @click="$parent.$emit('arch', props.row)" />
                </q-td>""")
            tb.on("view", lambda e: _view(ctx, int(e.args["id"])))
            tb.on("arch", lambda e: _archive(ctx, int(e.args["id"])))

    _compare(ctx, versions)


def _archive(ctx: Ctx, version_id: int) -> None:
    if not require_admin(ctx.user):
        return
    v = period_svc.get_version(version_id)
    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:460px"):
        ui.label(f"存档 {v['month']:%Y-%m} v{v['version_no']}").style(
            f"color:{TEXT};font-size:15px;font-weight:600")
        ui.label("存档后该版本所有数据（含分配、费用、计算结果、附件）永久只读，"
                 "后续调整只能在本账期新建版本。").style(f"color:{WARN};font-size:12px")
        if v["status"] != "calculated":
            ui.label("当前版本尚未计算，请先到「计算前检查」执行计算。").style(
                f"color:{DANGER};font-size:12px")

        def do() -> None:
            try:
                period_svc.archive(version_id, ctx.user.id)
            except Exception as e:  # noqa: BLE001
                ui.notify(str(e), type="negative")
                return
            d.close()
            ui.notify("已存档", type="positive")
            ui.navigate.reload()

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=d.close).props("flat")
            ui.button("确认存档", on_click=do).props(
                "unelevated color=warning", disable=v["status"] != "calculated")
    d.open()


def _view(ctx: Ctx, version_id: int) -> None:
    v = period_svc.get_version(version_id)
    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:420px"):
        ui.label(f"{v['month']:%Y-%m} v{v['version_no']}").style(
            f"color:{TEXT};font-size:15px;font-weight:600")
        with ui.column().classes("gap-1"):
            for k, val in [
                ("状态", {"draft": "草稿", "calculated": "已计算", "archived": "已存档"}[v["status"]]),
                ("是否生效", "是" if v["is_current"] else "否"),
                ("应出勤天数", f"{v['required_days']:.0f}"),
                ("变更原因", v["change_reason"] or "-"),
                ("创建时间", v["created_at"].strftime("%Y-%m-%d %H:%M") if v["created_at"] else "-"),
                ("计算时间", v["calculated_at"].strftime("%Y-%m-%d %H:%M") if v["calculated_at"] else "-"),
                ("存档时间", v["archived_at"].strftime("%Y-%m-%d %H:%M") if v["archived_at"] else "-"),
            ]:
                with ui.row().classes("w-full justify-between"):
                    ui.label(k).style(f"color:{MUTED};font-size:12px")
                    ui.label(str(val)).style(f"color:{TEXT};font-size:12px")
        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("切到该版本", on_click=lambda: (ctx.set_version(version_id), d.close(),
                                                     ui.navigate.reload())).props("flat")
            ui.button("关闭", on_click=d.close).props("flat")
    d.open()


def _compare(ctx: Ctx, versions: list[dict]) -> None:
    opts = {v["id"]: f"{v['created_at']:%Y-%m-%d} v{v['version_no']}" if v["created_at"]
            else f"v{v['version_no']}" for v in versions}
    if len(opts) < 2:
        with card("版本对比", "至少需要两个版本才能对比"):
            muted("当前版本数量不足。")
        return

    with card("版本对比", "对比两个版本的人头与分摊金额差异"):
        with ui.row().classes("items-center gap-3"):
            keys = list(opts.keys())
            a = ui.select(opts, value=keys[0], label="基线版本").props(
                "outlined dense dark").style("width:220px")
            b = ui.select(opts, value=keys[1], label="对比版本").props(
                "outlined dense dark").style("width:220px")
            box = ui.column().classes("w-full gap-2")

        def run() -> None:
            box.clear()
            if a.value == b.value:
                with box:
                    ui.label("请选择两个不同版本").style(f"color:{WARN};font-size:12px")
                return
            res = period_svc.compare_versions(a.value, b.value)
            hc, amt = res["headcount"], res["amount"]
            with box:
                ui.label(f"人头差异 {len(hc)} 处｜金额差异 {len(amt)} 处").style(
                    f"color:{TEXT};font-size:13px;font-weight:600")
                if hc:
                    ui.label("人头差异").style(f"color:{MUTED};font-size:12px")
                    data_table([
                        {"name": "person", "label": "人员", "field": "person", "align": "left"},
                        {"name": "project", "label": "项目部", "field": "project", "align": "left"},
                        {"name": "a", "label": "基线", "field": "a", "align": "right",
                         ":format": "v => v.toFixed(4)"},
                        {"name": "b", "label": "对比", "field": "b", "align": "right",
                         ":format": "v => v.toFixed(4)"},
                        {"name": "diff", "label": "差额", "field": "diff", "align": "right",
                         ":format": "v => (v>0?'+':'') + v.toFixed(4)"},
                    ], [{"id": f"{i}-{r['person']}", **r} for i, r in enumerate(hc)],
                        height="30vh")
                if amt:
                    ui.label("金额差异").style(f"color:{MUTED};font-size:12px")
                    data_table([
                        {"name": "pool", "label": "费用池", "field": "pool", "align": "left"},
                        {"name": "project", "label": "项目部", "field": "project", "align": "left"},
                        {"name": "a", "label": "基线", "field": "a", "align": "right",
                         ":format": "v => v.toFixed(2)"},
                        {"name": "b", "label": "对比", "field": "b", "align": "right",
                         ":format": "v => v.toFixed(2)"},
                        {"name": "diff", "label": "差额", "field": "diff", "align": "right",
                         ":format": "v => (v>0?'+':'') + v.toFixed(2)"},
                    ], [{"id": f"{i}-{r['pool']}", **r} for i, r in enumerate(amt)],
                        height="30vh")

        ui.button("开始对比", on_click=run).props("unelevated dense")
