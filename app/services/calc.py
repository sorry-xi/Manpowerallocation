"""计算编排：把数据库里的数据喂给 engine，再写回计算结果。

流程：
1. 重算人头
2. 汇总明细 → 费用池（含宽带给池金额）
3. 按池排除规则扣减分母
4. 项目专属 / 个人费用汇总
5. 代付抵扣
6. 写 pool_result / allocation_line / settlement / charge_summary
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import delete, select

from app.core.models import (
    AdvancePayment,
    AllocationLine,
    Assignment,
    BroadbandLine,
    ChargeSummary,
    ExpenseItem,
    ExpenseTarget,
    PeriodVersion,
    PoolResult,
    Settlement,
    VCompany,
    VCostPool,
    VExpenseClass,
    VPerson,
    VPoolExclusion,
    VProject,
)
from app.services.engine import (
    ExclusionDef,
    ExpenseRow,
    PoolDef,
    compute_direct_charges,
    compute_pools,
    compute_settlement,
    q2,
)
from app.services.repo import BusinessError, audit, write_scope


def _load_inputs(s, version_id: int):
    v = s.get(PeriodVersion, version_id)
    if not v:
        raise BusinessError("版本不存在")
    assignments = s.query(Assignment).filter(Assignment.version_id == version_id).all()
    classes = {c.class_id: c for c in s.query(VExpenseClass).where(VExpenseClass.version_id == version_id)}
    items = s.query(ExpenseItem).filter(ExpenseItem.version_id == version_id).all()
    targets: dict[int, list[ExpenseTarget]] = {}
    for t in s.query(ExpenseTarget).filter(ExpenseTarget.version_id == version_id):
        targets.setdefault(t.item_id, []).append(t)
    pools = [PoolDef(p.pool_id, p.name, Decimal(p.markup), p.source_type)
             for p in s.query(VCostPool).where(VCostPool.version_id == version_id)
             .order_by(VCostPool.sort_order)]
    exclusions = [
        ExclusionDef(x.pool_id, x.project_id, x.person_id)
        for x in s.query(VPoolExclusion).where(VPoolExclusion.version_id == version_id)
    ]
    project_headcount: dict[int, Decimal] = {}
    for a in assignments:
        project_headcount[a.project_id] = project_headcount.get(a.project_id, Decimal(0)) + Decimal(
            a.calc_headcount or 0
        )
    return v, assignments, classes, items, targets, pools, exclusions, project_headcount


def calculate(version_id: int, user_id: int | None = None) -> dict:
    with write_scope() as s:
        v, assignments, classes, items, targets, pools, exclusions, project_headcount = _load_inputs(s, version_id)

        # 1) 人头
        for a in assignments:
            pass  # 已由 assignment 服务写入 calc_headcount
        project_headcount = {k: Decimal(str(x)) for k, x in project_headcount.items()}
        total_hc = sum(project_headcount.values(), Decimal(0))

        # 宽带：source_type=broadband 的池，金额以「费用明细」为准（明细里本来就是按地址汇总后的付款），
        # broadband_line 只作为按地址核对的凭据，不重复进池。
        # 若明细里没有该池的金额，则在检查页提示，由用户决定是否改用宽带账单合计。
        bb_addr_total: dict[int, Decimal] = {}
        for line in s.query(BroadbandLine).filter(BroadbandLine.version_id == version_id):
            if line.pool_id:
                bb_addr_total[line.pool_id] = bb_addr_total.get(line.pool_id, Decimal(0)) + Decimal(line.amount)

        # 3) 明细 → engine 输入
        rows: list[ExpenseRow] = []
        for it in items:
            cls = classes.get(it.class_id)
            handling = cls.handling if cls else "none"
            ts = targets.get(it.id, [])
            rows.append(
                ExpenseRow(
                    item_id=it.id,
                    class_handling=handling,
                    pool_id=it.pool_id,
                    share_amount=Decimal(it.share_amount),
                    markup_included=it.markup_included,
                    is_excluded=it.is_excluded,
                    target_projects=[t.project_id for t in ts if t.project_id],
                    target_persons=[t.person_id for t in ts if t.person_id],
                )
            )
        # 宽带池兜底：明细里完全没有该池金额时，才用宽带账单合计
        pools_with_items = {r.pool_id for r in rows if r.class_handling == "pool" and r.pool_id}
        for pid, amt in bb_addr_total.items():
            if pid not in pools_with_items and amt != 0:
                rows.append(ExpenseRow(item_id=-pid, class_handling="pool", pool_id=pid,
                                       share_amount=amt, markup_included=False))

        # 4) 按人排除：把该人从分母与分子中剔除（需逐项目扣减）
        person_exclusions = [x for x in exclusions if x.person_id]
        hc_after_person = dict(project_headcount)
        if person_exclusions:
            per_person = {}
            for a in assignments:
                per_person.setdefault(a.person_id, []).append(a)
            for x in person_exclusions:
                for a in per_person.get(x.person_id, []):
                    hc_after_person[a.project_id] = hc_after_person.get(a.project_id, Decimal(0)) - Decimal(
                        a.calc_headcount or 0
                    )

        pool_results = compute_pools(rows, pools, exclusions, hc_after_person)
        direct_by_project, by_person = compute_direct_charges(rows)

        # 5) 代付抵扣：按公司主体默认抵扣项目部
        comps = {c.company_id: c for c in s.query(VCompany).where(VCompany.version_id == version_id)}
        advance_offsets: dict[int, Decimal] = {}
        for pay in s.query(AdvancePayment).filter(
            AdvancePayment.version_id == version_id, AdvancePayment.offset_scope == "office"
        ):
            pid = pay.offset_project_id or (comps[pay.company_id].offset_project_id
                                            if pay.company_id in comps else None)
            if pid:
                advance_offsets[pid] = advance_offsets.get(pid, Decimal(0)) + Decimal(pay.amount)

        settlements = compute_settlement(project_headcount, pool_results, direct_by_project, advance_offsets)

        # 6) 落库
        s.execute(delete(AllocationLine).where(AllocationLine.version_id == version_id))
        s.execute(delete(PoolResult).where(PoolResult.version_id == version_id))
        s.execute(delete(Settlement).where(Settlement.version_id == version_id))
        s.execute(delete(ChargeSummary).where(ChargeSummary.version_id == version_id))

        for pid, pc in pool_results.items():
            s.add(PoolResult(
                version_id=version_id, pool_id=pid,
                base_amount=pc.base_amount, pool_amount=pc.pool_amount,
                total_headcount=pc.total_headcount, excluded_headcount=pc.excluded_headcount,
                denominator=pc.denominator,
            ))
        # allocation_line 对 pool_result 有复合外键，必须先落库再写分摊行
        s.flush()

        for pid, pc in pool_results.items():
            for projid, amt in pc.amounts.items():
                if amt == 0 and pc.by_project.get(projid, Decimal(0)) == 0:
                    continue
                s.add(AllocationLine(
                    version_id=version_id, pool_id=pid, project_id=projid,
                    headcount=pc.by_project.get(projid, Decimal(0)), amount=amt,
                    rounding_adjust=Decimal(0),
                ))
        s.flush()

        for row in settlements:
            s.add(Settlement(
                version_id=version_id, project_id=row.project_id,
                headcount=row.headcount, pool_amount=row.pool_amount,
                direct_amount=row.direct_amount, advance_offset=row.advance_offset,
            ))

        # 个人/品牌费用汇总（同一人 × 费用区分 → 累加一行）
        person_acc: dict[tuple[int, int], Decimal] = {}
        for it in items:
            cls = classes.get(it.class_id)
            if not cls or cls.handling != "person":
                continue
            ts = targets.get(it.id, [])
            if not ts:
                continue
            per = (Decimal(it.share_amount) / Decimal(len(ts))).quantize(Decimal("0.01"))
            for t in ts:
                if t.person_id:
                    key = (t.person_id, it.class_id)
                    person_acc[key] = person_acc.get(key, Decimal(0)) + per
        for (person_id, class_id), amt in person_acc.items():
            s.add(ChargeSummary(version_id=version_id, person_id=person_id,
                                class_id=class_id, amount=q2(amt)))

        v.status = "calculated"
        from sqlalchemy import func

        v.calculated_at = func.now()

        summary = {
            "total_headcount": float(total_hc),
            "pool_count": len([x for x in pool_results.values() if x.pool_amount != 0]),
            "pool_total": float(sum((x.pool_amount for x in pool_results.values()), Decimal(0))),
            "direct_total": float(sum(direct_by_project.values(), Decimal(0))),
            "advance_total": float(sum(advance_offsets.values(), Decimal(0))),
            "net_total": float(sum((r.net_amount for r in settlements), Decimal(0))),
        }
    audit(version_id, "calculate", "period_version", version_id, summary, user_id)
    return summary


# ------------------------------------------------------------ 查询结果
def result_matrix(version_id: int) -> dict:
    """场地分摊矩阵：项目 × 费用池。"""
    with write_scope() as s:
        pools = (
            s.query(VCostPool).where(VCostPool.version_id == version_id)
            .order_by(VCostPool.sort_order).all()
        )
        projects = (
            s.query(VProject).where(VProject.version_id == version_id)
            .order_by(VProject.sort_order, VProject.name).all()
        )
        pool_res = {p.pool_id: p for p in s.query(PoolResult).where(PoolResult.version_id == version_id)}
        alloc: dict[tuple[int, int], Decimal] = {}
        hc_map: dict[tuple[int, int], Decimal] = {}
        for line in s.query(AllocationLine).where(AllocationLine.version_id == version_id):
            alloc[(line.pool_id, line.project_id)] = Decimal(line.amount)
            hc_map[(line.pool_id, line.project_id)] = Decimal(line.headcount)

        used_pools = [p for p in pools if pool_res.get(p.pool_id) and pool_res[p.pool_id].pool_amount != 0]
        rows = []
        for prj in projects:
            cells = {p.pool_id: alloc.get((p.pool_id, prj.project_id), Decimal(0)) for p in used_pools}
            if not any(cells.values()):
                continue
            rows.append({
                "project_id": prj.project_id,
                "project": prj.name,
                "headcount": float(hc_map.get((used_pools[0].pool_id, prj.project_id), 0)) if used_pools else 0,
                "cells": {k: float(v) for k, v in cells.items()},
                "total": float(sum(cells.values(), Decimal(0))),
            })
        headers = [
            {
                "pool_id": p.pool_id,
                "name": p.name,
                "base": float(pool_res[p.pool_id].base_amount),
                "amount": float(pool_res[p.pool_id].pool_amount),
                "denominator": float(pool_res[p.pool_id].denominator),
                "total_hc": float(pool_res[p.pool_id].total_headcount),
                "excluded": float(pool_res[p.pool_id].excluded_headcount),
            }
            for p in used_pools
        ]
        return {"headers": headers, "rows": rows}


def settlement_rows(version_id: int) -> list[dict]:
    with write_scope() as s:
        pn = {p.project_id: p.name for p in s.query(VProject).where(VProject.version_id == version_id)}
        out = []
        for st in s.query(Settlement).where(Settlement.version_id == version_id):
            pool_amt = Decimal(st.pool_amount)
            direct = Decimal(st.direct_amount)
            adv = Decimal(st.advance_offset)
            out.append({
                "project_id": st.project_id,
                "project": pn.get(st.project_id, str(st.project_id)),
                "headcount": float(st.headcount),
                "pool_amount": float(pool_amt),
                "direct_amount": float(direct),
                "advance_offset": float(adv),
                "net_amount": float(q2(pool_amt + direct - adv)),
            })
        out.sort(key=lambda x: -abs(x["net_amount"]))
        return out


def person_charges(version_id: int) -> list[dict]:
    with write_scope() as s:
        pn = {p.person_id: p.name for p in s.query(VPerson).where(VPerson.version_id == version_id)}
        cn = {c.class_id: c.name for c in s.query(VExpenseClass).where(VExpenseClass.version_id == version_id)}
        agg: dict[tuple[int, int], Decimal] = {}
        for c in s.query(ChargeSummary).where(ChargeSummary.version_id == version_id):
            key = (c.person_id, c.class_id)
            agg[key] = agg.get(key, Decimal(0)) + Decimal(c.amount)
        rows = [
            {"person": pn.get(p, str(p)), "class": cn.get(cid, ""), "amount": float(v)}
            for (p, cid), v in agg.items()
        ]
        rows.sort(key=lambda x: (-x["amount"], x["person"]))
        return rows


def round2(x) -> float:
    return float(q2(Decimal(str(x))))
