"""P12 计算前检查：把所有会导致结果不准确的问题列出来，一键计算。"""
from __future__ import annotations

from nicegui import ui
from sqlalchemy import func, select

from app.core.models import (
    Assignment,
    BroadbandLine,
    ExpenseItem,
    ExpenseTarget,
    PeriodVersion,
    RawRow,
    VCostPool,
    VExpenseClass,
    VPoolExclusion,
)
from app.services import calc as calc_svc
from app.services.repo import write_scope
from app.ui.layout import (
    DANGER,
    MUTED,
    OK,
    TEXT,
    WARN,
    Ctx,
    card,
    money,
    muted,
    require_edit,
    stat,
)


def _checks(vid: int) -> list[dict]:
    out: list[dict] = []
    with write_scope() as s:
        v = s.get(PeriodVersion, vid)
        # 1 分配
        n_assign = s.scalar(select(func.count()).where(Assignment.version_id == vid)) or 0
        no_hc = s.scalar(select(func.count()).where(
            Assignment.version_id == vid,
            (Assignment.calc_headcount.is_(None)) | (Assignment.calc_headcount == 0)))
        if n_assign == 0:
            out.append({"level": "error", "title": "分摊名单为空",
                        "detail": "请先在「人员分配」导入 2026.10 分摊名单"})
        if no_hc:
            out.append({"level": "warn", "title": f"{no_hc} 行人头为 0",
                        "detail": "可能是占比 0/1 或有人员未匹配，请检查人员分配页"})

        # 2 待归类
        pend = s.scalar(select(func.count()).where(
            RawRow.version_id == vid, RawRow.status == "pending")) or 0
        if pend:
            out.append({"level": "warn", "title": f"{pend} 条钉钉流水待归类",
                        "detail": "这些金额不会参与本期分摊，请确认是否有遗漏"})

        # 3 费用池金额为 0
        pools = {p.pool_id: p.name for p in s.query(VCostPool).where(VCostPool.version_id == vid)}
        amounts = dict(s.execute(
            select(ExpenseItem.pool_id, func.sum(ExpenseItem.share_amount))
            .where(ExpenseItem.version_id == vid,
                   ExpenseItem.is_excluded.is_(False),
                   ExpenseItem.pool_id.is_not(None))
            .group_by(ExpenseItem.pool_id)).all())
        bb = dict(s.execute(
            select(BroadbandLine.pool_id, func.sum(BroadbandLine.amount))
            .where(BroadbandLine.version_id == vid, BroadbandLine.pool_id.is_not(None))
            .group_by(BroadbandLine.pool_id)).all())
        empty = [pools[p] for p in pools if not amounts.get(p) and not bb.get(p)]
        if empty:
            out.append({"level": "info", "title": f"{len(empty)} 个费用池本期无金额",
                        "detail": "、".join(empty[:8]) + ("…" if len(empty) > 8 else "")})

        # 4 进池明细缺池
        miss_pool = s.scalar(
            select(func.count()).select_from(ExpenseItem).where(
                ExpenseItem.version_id == vid,
                ExpenseItem.is_excluded.is_(False),
                ExpenseItem.pool_id.is_(None))) or 0
        if miss_pool:
            out.append({"level": "warn", "title": f"{miss_pool} 条明细未指定费用池",
                        "detail": "若非「人员/项目专属费用」则不会被分摊，请在费用明细页补齐"})

        # 5 缺对象（只看「记到个人/记入项目」这两类，其他类型本来不需要对象）
        has_target = select(ExpenseTarget.id).where(ExpenseTarget.item_id == ExpenseItem.id).exists()
        need_cls = select(VExpenseClass.class_id).where(
            VExpenseClass.version_id == vid,
            VExpenseClass.handling.in_(("person", "project")))
        no_target = s.scalar(
            select(func.count()).select_from(ExpenseItem).where(
                ExpenseItem.version_id == vid,
                ExpenseItem.is_excluded.is_(False),
                ExpenseItem.class_id.in_(need_cls),
                ~has_target)) or 0
        if no_target:
            out.append({"level": "error", "title": f"{no_target} 条明细没有分摊对象",
                        "detail": "「记到个人」缺人员、「记入项目」缺项目，费用无法归集，请在费用明细页补充"})

        # 6 排除规则
        ex = s.scalar(select(func.count()).where(VPoolExclusion.version_id == vid)) or 0

        # 7 总收入人头
        total_hc = s.scalar(select(func.sum(Assignment.calc_headcount)).where(
            Assignment.version_id == vid)) or 0

        status = v.status if v else "draft"

    if not any(x["level"] == "error" for x in out):
        out.append({"level": "ok", "title": "未发现阻断性问题", "detail": "可以直接计算"})
    out.append({"level": "info", "title": f"排除规则 {ex} 条",
                "detail": "用于「前台/淑华/Boss」等只让部分项目分摊的费用池"})
    out.append({"level": "info", "title": f"当前总人头 {float(total_hc):.2f}",
                "detail": f"版本状态：{status}"})
    return out


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    checks = _checks(vid)
    errs = sum(1 for c in checks if c["level"] == "error")
    warns = sum(1 for c in checks if c["level"] == "warn")

    with ui.row().classes("gap-3"):
        stat("阻断问题", f"{errs}", DANGER if errs else OK)
        stat("提醒", f"{warns}", WARN if warns else OK)
        stat("检查项", f"{len(checks)}")

    with card("计算前检查", "红=必须处理；黄=建议确认；蓝=信息"):
        color = {"error": DANGER, "warn": WARN, "ok": OK, "info": MUTED}
        icon = {"error": "error", "warn": "warning", "ok": "check_circle", "info": "info"}
        for c in checks:
            with ui.row().classes("w-full items-start gap-3").style(
                    f"border-left:3px solid {color[c['level']]};padding:6px 10px;"
                    "background:#1e2731;border-radius:6px;margin:3px 0"):
                ui.icon(icon[c["level"]]).style(
                    f"color:{color[c['level']]};font-size:18px;margin-top:2px")
                with ui.column().classes("gap-0"):
                    ui.label(c["title"]).style(f"color:{TEXT};font-size:13px;font-weight:600")
                    ui.label(c["detail"]).style(f"color:{MUTED};font-size:12px")

    with card("执行计算", "会重新计算人头 → 汇总费用池 → 按人头分摊 → 生成项目结算"):
        res_box = ui.column().classes("w-full gap-1")

        def run() -> None:
            if not require_edit(ctx.user):
                return
            res_box.clear()
            try:
                r = calc_svc.calculate(vid, ctx.user.id)
            except Exception as e:  # noqa: BLE001
                with res_box:
                    ui.label(f"计算失败：{e}").style(f"color:{DANGER};font-size:12px")
                return
            with res_box:
                ui.label(
                    f"总人头 {r['total_headcount']:.2f} ｜ 费用池 {r['pool_count']} 个，"
                    f"合计 {money(r['pool_total'])} ｜ 直接费用 {money(r['direct_total'])} ｜ "
                    f"代付抵扣 {money(r['advance_total'])} ｜ 应分摊净额 {money(r['net_total'])}"
                ).style(f"color:{OK};font-size:13px")
            ui.notify("计算完成", type="positive")

        with ui.row().classes("items-center gap-3"):
            ui.button("开始计算", on_click=run).props("unelevated")
            ui.button("查看分摊矩阵", on_click=lambda: ui.navigate.to("/p/p13")).props("flat")
        muted("计算可反复执行，每次都会整体覆盖本版本的计算结果（不影响存档版本）。")
