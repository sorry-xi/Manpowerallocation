"""账期与版本：新建月份、复制快照、计算、存档、版本对比、回滚。

版本生命周期：
    draft（可编辑） -> calculated（计算结果已生成，仍可改数据，改后自动回 draft） -> archived（只读）
每个账期同时最多一个未存档版本（数据库唯一索引保证）。
"""
from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, func, select

from app.core.models import (
    AllocationLine,
    Assignment,
    BroadbandLine,
    ChargeSummary,
    Company,
    CostPool,
    ExpenseClass,
    ExpenseItem,
    ExpenseTarget,
    PoolResult,
    Period,
    PeriodVersion,
    Person,
    Project,
    Settlement,
    VBrand,
    VCompany,
    VCostPool,
    VExpenseClass,
    VPerson,
    VPoolExclusion,
    VProject,
)
from app.services.repo import BusinessError, audit, write_scope


# ------------------------------------------------------------ 查询
def list_periods() -> list[dict]:
    with write_scope() as s:
        rows = (
            s.query(Period, PeriodVersion)
            .outerjoin(PeriodVersion, PeriodVersion.period_id == Period.id)
            .order_by(Period.month.desc(), PeriodVersion.version_no.desc())
            .all()
        )
        out: dict[int, dict] = {}
        for p, v in rows:
            item = out.setdefault(
                p.id,
                {"period_id": p.id, "month": p.month, "versions": [], "current_id": None},
            )
            if v is not None:
                item["versions"].append(
                    {
                        "id": v.id,
                        "version_no": v.version_no,
                        "status": v.status,
                        "is_current": v.is_current,
                        "required_days": float(v.required_days),
                        "change_reason": v.change_reason,
                        "created_at": v.created_at,
                        "calculated_at": v.calculated_at,
                        "archived_at": v.archived_at,
                    }
                )
                if v.is_current:
                    item["current_id"] = v.id
        return sorted(out.values(), key=lambda x: x["month"], reverse=True)


def list_versions() -> list[dict]:
    """所有版本，供下拉选择。"""
    with write_scope() as s:
        rows = (
            s.query(PeriodVersion, Period)
            .join(Period, Period.id == PeriodVersion.period_id)
            .order_by(Period.month.desc(), PeriodVersion.version_no.desc())
            .all()
        )
        return [
            {
                "id": v.id,
                "label": f"{p.month:%Y-%m} v{v.version_no}"
                + ("（生效）" if v.is_current else "")
                + ("（存档）" if v.status == "archived" else ""),
                "month": p.month,
                "status": v.status,
            }
            for v, p in rows
        ]


def get_version(version_id: int) -> dict:
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            raise BusinessError("版本不存在")
        p = s.get(Period, v.period_id)
        return {
            "id": v.id,
            "period_id": v.period_id,
            "month": p.month,
            "version_no": v.version_no,
            "status": v.status,
            "is_current": v.is_current,
            "required_days": float(v.required_days),
            "change_reason": v.change_reason,
            "created_at": v.created_at,
            "calculated_at": v.calculated_at,
            "archived_at": v.archived_at,
            "editable": v.status != "archived",
        }


def current_version_id() -> int | None:
    with write_scope() as s:
        return s.scalar(select(PeriodVersion.id).where(PeriodVersion.is_current.is_(True)).limit(1))


# ------------------------------------------------------------ 新建 / 复制
def create_period_month(month: date, required_days: Decimal, user_id: int | None,
                        copy_from_version_id: int | None = None) -> int:
    """新建一个账期及其 v1 草稿版本。可从上月版本复制人员分配与排除规则。"""
    month = month.replace(day=1)
    with write_scope() as s:
        period = s.scalar(select(Period).where(Period.month == month))
        if period is None:
            period = Period(month=month)
            s.add(period)
            s.flush()
        exists = s.scalar(select(func.count()).where(PeriodVersion.period_id == period.id))
        if exists:
            raise BusinessError(f"{month:%Y-%m} 已存在版本，请使用「新建版本」")

        v = PeriodVersion(
            period_id=period.id,
            version_no=1,
            status="draft",
            is_current=False,
            required_days=required_days,
            change_reason="新建月份",
            created_by=user_id,
        )
        s.add(v)
        s.flush()
        _copy_snapshots(s, v.id)
        s.flush()

        if copy_from_version_id:
            _copy_assignments(s, copy_from_version_id, v.id)
            _copy_exclusions(s, copy_from_version_id, v.id)
        # 若该账期尚无生效版本，设为生效
        has_current = s.scalar(
            select(func.count()).where(PeriodVersion.period_id == period.id, PeriodVersion.is_current.is_(True))
        )
        new_id = v.id
    audit(new_id, "create_period", "period_version", new_id,
          {"month": str(month), "required_days": str(required_days)}, user_id)
    if not has_current:
        set_current(new_id, user_id)
    return new_id


def create_new_version(period_id: int, reason: str, user_id: int | None,
                       required_days: Decimal | None = None) -> int:
    """在同一账期内新建下一个版本（从当前最新版本复制全部数据）。"""
    with write_scope() as s:
        p = s.get(Period, period_id)
        if not p:
            raise BusinessError("账期不存在")
        editing = s.scalar(
            select(PeriodVersion).where(PeriodVersion.period_id == period_id, PeriodVersion.status != "archived")
        )
        if editing is not None:
            raise BusinessError(
                f"该账期仍有未存档版本 v{editing.version_no}，请先存档再新建版本"
            )
        last_no = s.scalar(select(func.max(PeriodVersion.version_no)).where(PeriodVersion.period_id == period_id)) or 0
        source = s.scalar(
            select(PeriodVersion)
            .where(PeriodVersion.period_id == period_id)
            .order_by(PeriodVersion.version_no.desc())
            .limit(1)
        )
        v = PeriodVersion(
            period_id=period_id,
            version_no=last_no + 1,
            status="draft",
            is_current=False,
            required_days=required_days or (source.required_days if source else Decimal("22")),
            source_version_id=source.id if source else None,
            change_reason=reason,
            created_by=user_id,
        )
        s.add(v)
        s.flush()
        _copy_snapshots(s, v.id)
        s.flush()
        if source:
            _copy_full(s, source.id, v.id)
        new_id = v.id
    audit(new_id, "create_version", "period_version", new_id, {"reason": reason}, user_id)
    return new_id


def _copy_snapshots(s, version_id: int) -> None:
    """按当前基础数据补齐快照：已存在的跳过，新对象补进来。

    注意：不能因为 v_company 已有记录就整体跳过——导入分摊名单会自动新建
    人员和项目部，这些新对象必须同步进快照，否则复合外键会拒绝写入。
    """
    from app.core.models import Brand

    have_company = {c.company_id for c in s.query(VCompany).where(VCompany.version_id == version_id)}
    for c in s.query(Company).filter(Company.is_active.is_(True)):
        if c.id not in have_company:
            s.add(VCompany(version_id=version_id, company_id=c.id, name=c.name,
                           offset_project_id=c.offset_project_id))
    s.flush()

    have_brand = {b.brand_id for b in s.query(VBrand).where(VBrand.version_id == version_id)}
    for b in s.query(Brand).filter(Brand.is_active.is_(True)):
        if b.id not in have_brand:
            s.add(VBrand(version_id=version_id, brand_id=b.id, name=b.name))
    s.flush()

    have_project = {p.project_id for p in s.query(VProject).where(VProject.version_id == version_id)}
    for p in s.query(Project).filter(Project.is_active.is_(True)):
        if p.id not in have_project:
            s.add(VProject(version_id=version_id, project_id=p.id, name=p.name, parent_id=p.parent_id,
                           brand_id=p.brand_id, company_id=p.company_id, sort_order=p.sort_order))
    have_person = {p.person_id for p in s.query(VPerson).where(VPerson.version_id == version_id)}
    for p in s.query(Person).filter(Person.is_active.is_(True)):
        if p.id not in have_person:
            s.add(VPerson(version_id=version_id, person_id=p.id, name=p.name,
                          default_company_id=p.default_company_id))
    have_class = {c.class_id for c in s.query(VExpenseClass).where(VExpenseClass.version_id == version_id)}
    for c in s.query(ExpenseClass).filter(ExpenseClass.is_active.is_(True)):
        if c.id not in have_class:
            s.add(VExpenseClass(version_id=version_id, class_id=c.id, name=c.name, handling=c.handling))
    have_pool = {p.pool_id for p in s.query(VCostPool).where(VCostPool.version_id == version_id)}
    for p in s.query(CostPool).filter(CostPool.is_active.is_(True)):
        if p.id not in have_pool:
            s.add(VCostPool(version_id=version_id, pool_id=p.id, name=p.name, source_type=p.source_type,
                            markup=p.markup, sort_order=p.sort_order))
    s.flush()


def refresh_snapshots(version_id: int, user_id: int | None = None) -> None:
    """基础数据有新增时，把新对象补进本版本快照（不删除已有）。"""
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v or v.status == "archived":
            raise BusinessError("版本已存档，不能刷新快照")
        _copy_snapshots(s, version_id)


def _copy_assignments(s, from_version: int, to_version: int) -> None:
    for a in s.query(Assignment).where(Assignment.version_id == from_version):
        s.add(Assignment(
            version_id=to_version, person_id=a.person_id, project_id=a.project_id,
            company_id=a.company_id, share_num=a.share_num, share_den=a.share_den,
            change_type="full", attendance_days=None,
            override_headcount=a.override_headcount, override_reason=a.override_reason,
            calc_headcount=a.calc_headcount, remark=a.remark,
        ))


def _copy_exclusions(s, from_version: int, to_version: int) -> None:
    for x in s.query(VPoolExclusion).where(VPoolExclusion.version_id == from_version):
        s.add(VPoolExclusion(version_id=to_version, pool_id=x.pool_id,
                             project_id=x.project_id, person_id=x.person_id, reason=x.reason))


def _copy_full(s, from_version: int, to_version: int) -> None:
    """整版复制：分配、排除、原始行之外的业务数据。导入批次与原始行不复制（每版独立导入）。"""
    _copy_assignments(s, from_version, to_version)
    _copy_exclusions(s, from_version, to_version)
    for b in s.query(BroadbandLine).where(BroadbandLine.version_id == from_version):
        s.add(BroadbandLine(version_id=to_version, owner_name=b.owner_name, person_id=b.person_id,
                            main_card=b.main_card, amount=b.amount, category=b.category,
                            address=b.address, pool_id=b.pool_id, is_adjustment=b.is_adjustment,
                            note=b.note))
    # 费用明细连带对象
    for it in s.query(ExpenseItem).where(ExpenseItem.version_id == from_version):
        new = ExpenseItem(
            version_id=to_version, raw_row_id=None, recurring_id=it.recurring_id, source=it.source,
            paid_date=it.paid_date, belong_month=it.belong_month, description=it.description,
            paid_amount=it.paid_amount, share_amount=it.share_amount, class_id=it.class_id,
            pool_id=it.pool_id, markup_included=it.markup_included, is_excluded=it.is_excluded,
            exclude_reason=it.exclude_reason, approval_no=it.approval_no,
        )
        s.add(new)
        s.flush()
        for t in it.targets:
            s.add(ExpenseTarget(version_id=to_version, item_id=new.id, person_id=t.person_id,
                                brand_id=t.brand_id, project_id=t.project_id,
                                split_method=t.split_method, split_value=t.split_value,
                                allocated_amount=t.allocated_amount))
    from app.core.models import AdvancePayment

    for a in s.query(AdvancePayment).where(AdvancePayment.version_id == from_version):
        s.add(AdvancePayment(version_id=to_version, company_id=a.company_id, description=a.description,
                             amount=a.amount, offset_scope=a.offset_scope,
                             offset_project_id=a.offset_project_id, remark=a.remark))


# ------------------------------------------------------------ 状态流转
def mark_dirty(version_id: int) -> None:
    """数据变更后：已计算版本退回草稿并清空计算结果。"""
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v or v.status == "archived":
            return
        if v.status == "calculated":
            v.status = "draft"
            v.calculated_at = None
        _clear_results(s, version_id)


def _clear_results(s, version_id: int) -> None:
    s.execute(delete(AllocationLine).where(AllocationLine.version_id == version_id))
    s.execute(delete(PoolResult).where(PoolResult.version_id == version_id))
    s.execute(delete(Settlement).where(Settlement.version_id == version_id))
    s.execute(delete(ChargeSummary).where(ChargeSummary.version_id == version_id))


def set_current(version_id: int, user_id: int | None = None) -> None:
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            raise BusinessError("版本不存在")
        s.query(PeriodVersion).filter(
            PeriodVersion.period_id == v.period_id, PeriodVersion.is_current.is_(True)
        ).update({"is_current": False})
        v.is_current = True
    audit(version_id, "set_current", "period_version", version_id, {}, user_id)


def archive(version_id: int, user_id: int | None) -> None:
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            raise BusinessError("版本不存在")
        if v.status == "archived":
            raise BusinessError("该版本已存档")
        if v.status != "calculated":
            raise BusinessError("请先完成计算再存档")
        v.status = "archived"
        v.archived_at = func.now()
        v.archived_by = user_id
        v.is_current = True
        s.query(PeriodVersion).filter(
            PeriodVersion.period_id == v.period_id,
            PeriodVersion.id != v.id,
            PeriodVersion.is_current.is_(True),
        ).update({"is_current": False})
    audit(version_id, "archive", "period_version", version_id, {}, user_id)


def update_required_days(version_id: int, days: Decimal, user_id: int | None = None) -> None:
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            raise BusinessError("版本不存在")
        v.required_days = days
    mark_dirty(version_id)
    audit(version_id, "update_required_days", "period_version", version_id, {"days": str(days)}, user_id)


def set_prorate_joiners(version_id: int, enabled: bool, user_id: int | None = None) -> int:
    """切换「入职折算」口径，并立即重算全部人头。返回受影响行数。"""
    from app.services.assignment import recalc_headcounts

    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            raise BusinessError("版本不存在")
        if v.status == "archived":
            raise BusinessError("已存档版本不可修改")
        v.prorate_joiners = bool(enabled)
    mark_dirty(version_id)
    n = recalc_headcounts(version_id)
    audit(version_id, "set_prorate_joiners", "period_version", version_id,
          {"enabled": bool(enabled), "recalculated": n}, user_id)
    return n


# ------------------------------------------------------------ 版本对比
def compare_versions(a_id: int, b_id: int) -> dict:
    """对比两个版本的分配人头与分摊结果。"""

    def load(vid: int):
        with write_scope() as s:
            hc = {}
            for a in s.query(Assignment).where(Assignment.version_id == vid):
                key = (a.person_id, a.project_id)
                hc[key] = float(a.calc_headcount or 0)
            pn = {p.person_id: p.name for p in s.query(VPerson).where(VPerson.version_id == vid)}
            pj = {p.project_id: p.name for p in s.query(VProject).where(VProject.version_id == vid)}
            alloc = {}
            for line in s.query(AllocationLine).where(AllocationLine.version_id == vid):
                alloc[(line.pool_id, line.project_id)] = float(line.amount)
            pool_names = {p.pool_id: p.name for p in s.query(VCostPool).where(VCostPool.version_id == vid)}
            return hc, pn, pj, alloc, pool_names

    hc_a, pn_a, pj_a, al_a, pl_a = load(a_id)
    hc_b, pn_b, pj_b, al_b, pl_b = load(b_id)

    hc_diff = []
    for key in set(hc_a) | set(hc_b):
        va, vb = hc_a.get(key, 0.0), hc_b.get(key, 0.0)
        if abs(va - vb) > 1e-9:
            hc_diff.append(
                {
                    "person": pn_a.get(key[0]) or pn_b.get(key[0]) or str(key[0]),
                    "project": pj_a.get(key[1]) or pj_b.get(key[1]) or str(key[1]),
                    "a": va,
                    "b": vb,
                    "diff": round(vb - va, 4),
                }
            )
    amt_diff = []
    for key in set(al_a) | set(al_b):
        va, vb = al_a.get(key, 0.0), al_b.get(key, 0.0)
        if abs(va - vb) > 0.005:
            amt_diff.append(
                {
                    "pool": pl_a.get(key[0]) or pl_b.get(key[0]) or str(key[0]),
                    "project": pj_a.get(key[1]) or pj_b.get(key[1]) or str(key[1]),
                    "a": va,
                    "b": vb,
                    "diff": round(vb - va, 2),
                }
            )
    hc_diff.sort(key=lambda x: -abs(x["diff"]))
    amt_diff.sort(key=lambda x: -abs(x["diff"]))
    return {"headcount": hc_diff, "amount": amt_diff}


def month_options() -> list[date]:
    """生成可选月份（近 4 年 + 未来 1 年）。"""
    today = date.today()
    out = []
    for y in range(today.year - 3, today.year + 2):
        for m in range(1, 13):
            out.append(date(y, m, 1))
    return out


def required_days_default(month: date) -> Decimal:
    """默认应出勤天数 = 当月工作日数（周一至周五）。"""
    _, days = calendar.monthrange(month.year, month.month)
    workdays = sum(
        1 for d in range(1, days + 1) if date(month.year, month.month, d).weekday() < 5
    )
    return Decimal(workdays)
