"""基础数据维护：公司主体、品牌、项目部、人员、别名、费用区分、费用池、固定摊销。"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select

from app.core.models import (
    Alias,
    Brand,
    Company,
    CostPool,
    ExpenseClass,
    Person,
    Project,
    RecurringTemplate,
)
from app.services.repo import BusinessError, audit, write_scope


# ------------------------------------------------------------ 通用查询（供各页面下拉）
def companies(active_only: bool = True) -> list[tuple[int, str]]:
    with write_scope() as s:
        q = s.query(Company).order_by(Company.name)
        if active_only:
            q = q.filter(Company.is_active.is_(True))
        return [(c.id, c.name) for c in q]


def brands(active_only: bool = True) -> list[tuple[int, str]]:
    with write_scope() as s:
        q = s.query(Brand).order_by(Brand.name)
        if active_only:
            q = q.filter(Brand.is_active.is_(True))
        return [(b.id, b.name) for b in q]


def projects(active_only: bool = True) -> list[tuple[int, str]]:
    with write_scope() as s:
        q = s.query(Project).order_by(Project.sort_order, Project.name)
        if active_only:
            q = q.filter(Project.is_active.is_(True))
        return [(p.id, p.name) for p in q]


def persons(active_only: bool = True) -> list[tuple[int, str]]:
    with write_scope() as s:
        q = s.query(Person).order_by(Person.name, Person.id)
        if active_only:
            q = q.filter(Person.is_active.is_(True))
        return [(p.id, p.name) for p in q]


def expense_classes() -> list[dict]:
    with write_scope() as s:
        return [
            {"id": c.id, "name": c.name, "handling": c.handling, "is_active": c.is_active}
            for c in s.query(ExpenseClass).order_by(ExpenseClass.sort_order, ExpenseClass.name)
        ]


def cost_pools() -> list[dict]:
    with write_scope() as s:
        return [
            {
                "id": p.id,
                "name": p.name,
                "source_type": p.source_type,
                "markup": float(p.markup),
                "is_active": p.is_active,
            }
            for p in s.query(CostPool).order_by(CostPool.sort_order, CostPool.name)
        ]


# ------------------------------------------------------------ 增改
def save_company(name: str, offset_project_id: int | None, remark: str, is_active: bool,
                 user_id: int | None, cid: int | None = None) -> int:
    name = (name or "").strip()
    if not name:
        raise BusinessError("名称不能为空")
    with write_scope() as s:
        obj = s.get(Company, cid) if cid else Company()
        dup = s.scalar(select(Company.id).where(Company.name == name, Company.id != (cid or -1)))
        if dup:
            raise BusinessError(f"公司主体「{name}」已存在")
        obj.name, obj.offset_project_id = name, offset_project_id
        obj.remark, obj.is_active = remark or None, is_active
        if not cid:
            s.add(obj)
        s.flush()
        rid = obj.id
    audit(None, "save_company", "company", rid, {"name": name}, user_id)
    return rid


def save_brand(name: str, remark: str, is_active: bool, user_id: int | None, bid: int | None = None) -> int:
    name = (name or "").strip()
    if not name:
        raise BusinessError("名称不能为空")
    with write_scope() as s:
        obj = s.get(Brand, bid) if bid else Brand()
        dup = s.scalar(select(Brand.id).where(Brand.name == name, Brand.id != (bid or -1)))
        if dup:
            raise BusinessError(f"品牌「{name}」已存在")
        obj.name, obj.remark, obj.is_active = name, remark or None, is_active
        if not bid:
            s.add(obj)
        s.flush()
        rid = obj.id
    audit(None, "save_brand", "brand", rid, {"name": name}, user_id)
    return rid


def save_project(name: str, parent_id: int | None, brand_id: int | None, company_id: int | None,
                 sort_order: int, remark: str, is_active: bool, user_id: int | None,
                 pid: int | None = None) -> int:
    name = (name or "").strip()
    if not name:
        raise BusinessError("名称不能为空")
    with write_scope() as s:
        obj = s.get(Project, pid) if pid else Project()
        dup = s.scalar(select(Project.id).where(Project.name == name, Project.id != (pid or -1)))
        if dup:
            raise BusinessError(f"项目部「{name}」已存在")
        if pid and parent_id == pid:
            raise BusinessError("上级项目部不能是自己")
        obj.name, obj.parent_id = name, parent_id
        obj.brand_id, obj.company_id = brand_id, company_id
        obj.sort_order, obj.remark, obj.is_active = sort_order, remark or None, is_active
        if not pid:
            s.add(obj)
        s.flush()
        rid = obj.id
    audit(None, "save_project", "project", rid, {"name": name}, user_id)
    return rid


def save_person(name: str, default_company_id: int | None, remark: str, is_active: bool,
                user_id: int | None, pid: int | None = None) -> int:
    name = (name or "").strip()
    if not name:
        raise BusinessError("姓名不能为空")
    with write_scope() as s:
        obj = s.get(Person, pid) if pid else Person()
        obj.name, obj.default_company_id = name, default_company_id
        obj.remark, obj.is_active = remark or None, is_active
        if not pid:
            s.add(obj)
        s.flush()
        rid = obj.id
    audit(None, "save_person", "person", rid, {"name": name}, user_id)
    return rid


def save_alias(alias: str, target_type: str, target_id: int, user_id: int | None,
               aid: int | None = None) -> int:
    """target_type: company/brand/project/person/pool"""
    alias = (alias or "").strip()
    if not alias:
        raise BusinessError("别名不能为空")
    field = {
        "company": "company_id",
        "brand": "brand_id",
        "project": "project_id",
        "person": "person_id",
        "pool": "cost_pool_id",
    }.get(target_type)
    if not field:
        raise BusinessError("未知的别名类型")
    with write_scope() as s:
        obj = s.get(Alias, aid) if aid else Alias()
        for f in ("company_id", "brand_id", "project_id", "person_id", "cost_pool_id"):
            setattr(obj, f, None)
        setattr(obj, field, target_id)
        obj.alias = alias
        if not aid:
            s.add(obj)
        s.flush()
        rid = obj.id
    audit(None, "save_alias", "alias", rid, {"alias": alias}, user_id)
    return rid


def save_expense_class(name: str, handling: str, sort_order: int, is_active: bool,
                       user_id: int | None, cid: int | None = None) -> int:
    name = (name or "").strip()
    if handling not in ("pool", "person", "project", "defer", "none", "record_only"):
        raise BusinessError("处理方式不合法")
    with write_scope() as s:
        obj = s.get(ExpenseClass, cid) if cid else ExpenseClass()
        obj.name, obj.handling = name, handling
        obj.sort_order, obj.is_active = sort_order, is_active
        if not cid:
            s.add(obj)
        s.flush()
        rid = obj.id
    audit(None, "save_expense_class", "expense_class", rid, {"name": name}, user_id)
    return rid


def save_cost_pool(name: str, source_type: str, markup: Decimal, sort_order: int,
                   is_active: bool, user_id: int | None, pid: int | None = None) -> int:
    name = (name or "").strip()
    if markup <= 0:
        raise BusinessError("加成系数必须大于 0")
    with write_scope() as s:
        obj = s.get(CostPool, pid) if pid else CostPool()
        obj.name, obj.source_type = name, source_type
        obj.markup, obj.sort_order, obj.is_active = markup, sort_order, is_active
        if not pid:
            s.add(obj)
        s.flush()
        rid = obj.id
    audit(None, "save_cost_pool", "cost_pool", rid, {"name": name}, user_id)
    return rid


def save_recurring(summary: str, pool_id: int, total_amount: Decimal, months: int,
                   start_month: date, markup_included: bool, remark: str,
                   user_id: int | None, rid: int | None = None) -> int:
    if months <= 0:
        raise BusinessError("期数必须大于 0")
    if total_amount <= 0:
        raise BusinessError("总额必须大于 0")
    with write_scope() as s:
        obj = s.get(RecurringTemplate, rid) if rid else RecurringTemplate()
        obj.summary, obj.cost_pool_id = summary, pool_id
        obj.total_amount, obj.months = total_amount, months
        obj.start_month = start_month.replace(day=1)
        obj.markup_included, obj.remark = markup_included, remark or None
        obj.is_active = True
        if not rid:
            s.add(obj)
        s.flush()
        r = obj.id
    audit(None, "save_recurring", "recurring_template", r, {"summary": summary}, user_id)
    return r


def toggle_active(table: str, obj_id: int, active: bool, user_id: int | None) -> None:
    models = {
        "company": Company,
        "brand": Brand,
        "project": Project,
        "person": Person,
        "expense_class": ExpenseClass,
        "cost_pool": CostPool,
        "recurring_template": RecurringTemplate,
    }
    model = models.get(table)
    if not model:
        raise BusinessError("未知对象")
    with write_scope() as s:
        obj = s.get(model, obj_id)
        if not obj:
            raise BusinessError("对象不存在")
        obj.is_active = active
    audit(None, "toggle_active", table, obj_id, {"active": active}, user_id)


# ------------------------------------------------------------ 明细列表
def list_basic(table: str) -> list[dict]:
    with write_scope() as s:
        if table == "company":
            rows = s.query(Company).order_by(Company.name).all()
            proj = {p.id: p.name for p in s.query(Project)}
            return [
                {"id": c.id, "名称": c.name,
                 "默认抵扣项目部": proj.get(c.offset_project_id, ""),
                 "状态": "启用" if c.is_active else "停用", "备注": c.remark or ""}
                for c in rows
            ]
        if table == "brand":
            rows = s.query(Brand).order_by(Brand.name).all()
            return [
                {"id": b.id, "名称": b.name, "状态": "启用" if b.is_active else "停用",
                 "备注": b.remark or ""}
                for b in rows
            ]
        if table == "project":
            rows = s.query(Project).order_by(Project.sort_order, Project.name).all()
            comp = {c.id: c.name for c in s.query(Company)}
            brd = {b.id: b.name for b in s.query(Brand)}
            prj = {p.id: p.name for p in s.query(Project)}
            return [
                {"id": p.id, "名称": p.name, "上级": prj.get(p.parent_id, ""),
                 "品牌": brd.get(p.brand_id, ""), "结算主体": comp.get(p.company_id, ""),
                 "排序": p.sort_order, "状态": "启用" if p.is_active else "停用",
                 "备注": p.remark or ""}
                for p in rows
            ]
        if table == "person":
            rows = s.query(Person).order_by(Person.name).all()
            comp = {c.id: c.name for c in s.query(Company)}
            return [
                {"id": p.id, "姓名": p.name, "默认主体": comp.get(p.default_company_id, ""),
                 "状态": "启用" if p.is_active else "停用", "备注": p.remark or ""}
                for p in rows
            ]
        if table == "alias":
            rows = s.query(Alias).order_by(Alias.alias).all()
            comp = {c.id: c.name for c in s.query(Company)}
            brd = {b.id: b.name for b in s.query(Brand)}
            prj = {p.id: p.name for p in s.query(Project)}
            per = {p.id: p.name for p in s.query(Person)}
            pool = {p.id: p.name for p in s.query(CostPool)}
            out = []
            for a in rows:
                if a.company_id:
                    tt, tn, tid = "公司主体", comp.get(a.company_id, ""), a.company_id
                elif a.brand_id:
                    tt, tn, tid = "品牌", brd.get(a.brand_id, ""), a.brand_id
                elif a.project_id:
                    tt, tn, tid = "项目部", prj.get(a.project_id, ""), a.project_id
                elif a.person_id:
                    tt, tn, tid = "人员", per.get(a.person_id, ""), a.person_id
                else:
                    tt, tn, tid = "费用池", pool.get(a.cost_pool_id, ""), a.cost_pool_id
                out.append({"id": a.id, "别名": a.alias, "类型": tt, "对应": tn, "_target": tid})
            return out
        if table == "recurring":
            rows = s.query(RecurringTemplate).order_by(RecurringTemplate.start_month.desc()).all()
            pool = {p.id: p.name for p in s.query(CostPool)}
            return [
                {"id": r.id, "摘要": r.summary, "费用池": pool.get(r.cost_pool_id, ""),
                 "总额": float(r.total_amount), "期数": r.months,
                 "每月金额": round(float(r.total_amount) / r.months, 2),
                 "起始月": r.start_month.strftime("%Y-%m"),
                 "含加成": "是" if r.markup_included else "否",
                 "备注": r.remark or ""}
                for r in rows
            ]
    return []
