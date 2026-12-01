"""人员分配：分摊名单导入、占比/入离职、手工覆盖、汇总。"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import delete, func, select

from app.core.models import (
    Assignment,
    Person,
    Project,
    PeriodVersion,
    VPerson,
    VProject,
)
from app.services.repo import BusinessError, audit, write_scope


def list_assignments(version_id: int) -> list[dict]:
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        rows = (
            s.query(Assignment)
            .filter(Assignment.version_id == version_id)
            .order_by(Assignment.project_id, Assignment.id)
            .all()
        )
        pn = {p.person_id: p.name for p in s.query(VPerson).where(VPerson.version_id == version_id)}
        pj = {p.project_id: p.name for p in s.query(VProject).where(VProject.version_id == version_id)}
        comp_names = {}
        from app.core.models import VCompany

        comp_names = {c.company_id: c.name for c in s.query(VCompany).where(VCompany.version_id == version_id)}
        return [
            {
                "id": a.id,
                "person_id": a.person_id,
                "person": pn.get(a.person_id, f"#{a.person_id}"),
                "project_id": a.project_id,
                "project": pj.get(a.project_id, f"#{a.project_id}"),
                "company": comp_names.get(a.company_id, ""),
                "share": float(Decimal(a.share_num) / Decimal(a.share_den or 1)),
                "share_text": f"{a.share_num}/{a.share_den}",
                "change_type": a.change_type,
                "attendance_days": float(a.attendance_days) if a.attendance_days is not None else None,
                "override_headcount": float(a.override_headcount) if a.override_headcount is not None else None,
                "override_reason": a.override_reason or "",
                "calc_headcount": float(a.calc_headcount or 0),
                "remark": a.remark or "",
                "required_days": float(v.required_days) if v else 0,
            }
            for a in rows
        ]


def project_headcounts(version_id: int) -> dict[int, Decimal]:
    with write_scope() as s:
        rows = s.execute(
            select(Assignment.project_id, func.coalesce(func.sum(Assignment.calc_headcount), 0))
            .where(Assignment.version_id == version_id)
            .group_by(Assignment.project_id)
        ).all()
        return {pid: Decimal(str(total)) for pid, total in rows}


def replace_assignments(version_id: int, rows: list[dict], user_id: int | None) -> dict:
    """整体替换本版本的分配表（导入分摊名单时使用）。

    rows: [{person_name, project_name, company_name, share_num, share_den,
            change_type, attendance_days, remark}]
    """
    created_persons, created_projects, missing_company = set(), set(), set()
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            raise BusinessError("版本不存在")

        # 名称 -> id 查找表（含快照 + 基础表）
        person_map = {p.name.strip(): p.person_id for p in s.query(VPerson).where(VPerson.version_id == version_id)}
        project_map = {p.name.strip(): p.project_id for p in s.query(VProject).where(VProject.version_id == version_id)}
        from app.core.models import VCompany

        company_map = {c.name.strip(): c.company_id for c in s.query(VCompany).where(VCompany.version_id == version_id)}

        # 自动创建缺失的人员 / 项目部（保证导入不中断，事后可在基础数据里改名）
        for r in rows:
            pname = (r.get("person_name") or "").strip()
            prjname = (r.get("project_name") or "").strip()
            if pname and pname not in person_map:
                p = Person(name=pname, remark="导入分摊名单自动创建")
                s.add(p)
                s.flush()
                person_map[pname] = p.id
                created_persons.add(pname)
            if prjname and prjname not in project_map:
                prj = Project(name=prjname, remark="导入分摊名单自动创建")
                s.add(prj)
                s.flush()
                project_map[prjname] = prj.id
                created_projects.add(prjname)
        s.flush()
        if created_persons or created_projects:
            from app.services.period import _copy_snapshots

            _copy_snapshots(s, version_id)
            s.flush()
            person_map = {p.name.strip(): p.person_id for p in s.query(VPerson).where(VPerson.version_id == version_id)}
            project_map = {p.name.strip(): p.project_id for p in s.query(VProject).where(VProject.version_id == version_id)}

        s.execute(delete(Assignment).where(Assignment.version_id == version_id))
        req_days = Decimal(v.required_days)
        prorate = bool(getattr(v, "prorate_joiners", True))
        n = 0
        for r in rows:
            pname = (r.get("person_name") or "").strip()
            prjname = (r.get("project_name") or "").strip()
            if not pname or not prjname:
                continue
            pid = person_map.get(pname)
            jid = project_map.get(prjname)
            if not pid or not jid:
                continue
            ct = r.get("change_type") or "full"
            days = r.get("attendance_days")
            _num = r.get("share_num")
            _den = r.get("share_den")
            a = Assignment(
                version_id=version_id,
                person_id=pid,
                project_id=jid,
                company_id=company_map.get((r.get("company_name") or "").strip()),
                share_num=int(_num) if _num is not None else 1,
                share_den=int(_den) if _den is not None and int(_den) > 0 else 1,
                change_type=ct,
                attendance_days=Decimal(str(days)) if days is not None and ct != "full" else None,
                remark=r.get("remark") or None,
            )
            a.calc_headcount = _calc(a, req_days, prorate)
            s.add(a)
            n += 1
        if (r.get("company_name") or "").strip() and (r["company_name"].strip() not in company_map):
            missing_company.add(r["company_name"].strip())
    audit(version_id, "import_assignments", "assignment", None, {"rows": n}, user_id)
    return {"rows": n, "created_persons": sorted(created_persons),
            "created_projects": sorted(created_projects)}


def _calc(a: Assignment, required_days: Decimal, prorate: bool = True) -> Decimal:
    """人头计算。

    prorate=True（默认）：入/离职/调岗 = round(出勤/应出勤, 2) × 占比
    prorate=False：不论什么变更类型，一律取占比（用于对齐历史手工表口径）
    override_headcount 始终优先。
    """
    if a.override_headcount is not None:
        return a.override_headcount
    share = Decimal(a.share_num) / Decimal(a.share_den or 1)
    if a.change_type == "full" or not prorate:
        return share
    if not required_days or required_days <= 0:
        return Decimal("0")
    days = Decimal(a.attendance_days or 0)
    ratio = (days / required_days).quantize(Decimal("0.01"))
    return ratio * share


def upsert_assignment(version_id: int, data: dict, user_id: int | None,
                      aid: int | None = None) -> int:
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            raise BusinessError("版本不存在")
        a = s.get(Assignment, aid) if aid else Assignment(version_id=version_id)
        a.person_id = int(data["person_id"])
        a.project_id = int(data["project_id"])
        a.company_id = int(data["company_id"]) if data.get("company_id") else None
        num, den = int(data.get("share_num") or 1), int(data.get("share_den") or 1)
        if den <= 0 or num < 0 or num > den:
            raise BusinessError("占比不合法（需 0 ≤ 分子 ≤ 分母，分母 > 0）")
        a.share_num, a.share_den = num, den
        a.change_type = data.get("change_type") or "full"
        if a.change_type != "full":
            if data.get("attendance_days") is None:
                raise BusinessError("入/离职或调岗必须填写实际出勤天数")
            a.attendance_days = Decimal(str(data["attendance_days"]))
        else:
            a.attendance_days = None
        ov = data.get("override_headcount")
        if ov not in (None, ""):
            if not (data.get("override_reason") or "").strip():
                raise BusinessError("手工覆盖人头必须填写原因")
            a.override_headcount = Decimal(str(ov))
            a.override_reason = data["override_reason"].strip()
        else:
            a.override_headcount, a.override_reason = None, None
        a.remark = data.get("remark") or None
        a.join_date = data.get("join_date")
        a.leave_date = data.get("leave_date")
        a.calc_headcount = _calc(a, Decimal(v.required_days), bool(getattr(v, "prorate_joiners", True)))
        if not aid:
            s.add(a)
        s.flush()
        rid = a.id
    audit(version_id, "save_assignment", "assignment", rid, {}, user_id)
    return rid


def delete_assignment(version_id: int, aid: int, user_id: int | None) -> None:
    with write_scope() as s:
        a = s.get(Assignment, aid)
        if a and a.version_id == version_id:
            s.delete(a)
    audit(version_id, "delete_assignment", "assignment", aid, {}, user_id)


def override_headcount(version_id: int, aid: int, headcount: float | None,
                       reason: str, user_id: int | None) -> None:
    """人工覆盖某人某项目的人头（对齐全月验收表时使用）。

    headcount=None 表示取消覆盖，回到计算值。
    """
    if headcount is not None and not (reason or "").strip():
        raise BusinessError("手工覆盖人头必须填写原因")
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            raise BusinessError("版本不存在")
        if v.status == "archived":
            raise BusinessError("已存档版本不可修改")
        a = s.get(Assignment, aid)
        if not a or a.version_id != version_id:
            raise BusinessError("分摊行不存在")
        if headcount is None:
            a.override_headcount, a.override_reason = None, None
        else:
            if headcount < 0:
                raise BusinessError("人头不能为负")
            a.override_headcount = Decimal(str(headcount))
            a.override_reason = reason.strip()
        a.calc_headcount = _calc(a, Decimal(v.required_days), bool(getattr(v, "prorate_joiners", True)))
    audit(version_id, "override_headcount", "assignment", aid,
          {"headcount": headcount, "reason": reason}, user_id)


def override_by_project(version_id: int, project_name: str, reduce_to: float,
                        reason: str, user_id: int | None) -> dict:
    """按项目部整体调整人头到目标值。

    典型场景：验表里某项目按 41.5 计入，而名单占比合计是 42.5。
    做法：取该项目内人头最大的一个人做差额扣减项（可正可负）。
    只做一次，重复调用会先清掉之前的这类调整。
    """
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            raise BusinessError("版本不存在")
        if v.status == "archived":
            raise BusinessError("已存档版本不可修改")
        pj = s.query(VProject).filter(VProject.version_id == version_id,
                                      VProject.name == project_name).first()
        if not pj:
            raise BusinessError(f"项目部不存在：{project_name}")
        rows = (s.query(Assignment)
                .filter(Assignment.version_id == version_id,
                        Assignment.project_id == pj.project_id)
                .all())
        if not rows:
            raise BusinessError(f"该项目部没有分摊名单：{project_name}")
        keep = max(rows, key=lambda a: Decimal(a.calc_headcount or 0))
        total = sum((Decimal(a.calc_headcount or 0) for a in rows), Decimal(0))
        delta = Decimal(str(reduce_to)) - total
        base = Decimal(keep.calc_headcount or 0)
        newv = (base + delta).quantize(Decimal("0.0001"))
        if newv < 0:
            raise BusinessError(f"扣减后该人为负数（{newv}），请指定具体人员处理")
        for a in rows:
            if a.override_reason and "按项目调整" in a.override_reason and a.id != keep.id:
                a.override_headcount, a.override_reason = None, None
        keep.override_headcount = newv
        keep.override_reason = f"按项目调整：{reason}"
        keep.calc_headcount = newv
        res = {"assignment_id": keep.id, "person_id": keep.person_id,
               "from": float(total), "to": float(reduce_to), "delta": float(delta)}
    audit(version_id, "override_by_project", "assignment", res["assignment_id"], res, user_id)
    return res


def recalc_headcounts(version_id: int) -> int:
    """应出勤天数变化后重算全部人头。"""
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        if not v:
            return 0
        req = Decimal(v.required_days)
        prorate = bool(getattr(v, "prorate_joiners", True))
        rows = s.query(Assignment).filter(Assignment.version_id == version_id).all()
        for a in rows:
            a.calc_headcount = _calc(a, req, prorate)
        return len(rows)


def summary_by_project(version_id: int) -> list[dict]:
    """名单汇总：项目部 × 人数/人头。"""
    with write_scope() as s:
        rows = s.execute(
            select(
                Assignment.project_id,
                func.count(func.distinct(Assignment.person_id)),
                func.coalesce(func.sum(Assignment.calc_headcount), 0),
            )
            .where(Assignment.version_id == version_id)
            .group_by(Assignment.project_id)
        ).all()
        pj = {p.project_id: p.name for p in s.query(VProject).where(VProject.version_id == version_id)}
        order = {p.project_id: p.sort_order for p in s.query(VProject).where(VProject.version_id == version_id)}
        out = [
            {
                "project_id": pid,
                "project": pj.get(pid, str(pid)),
                "persons": int(cnt),
                "headcount": round(float(hc), 4),
            }
            for pid, cnt, hc in rows
        ]
        out.sort(key=lambda x: (order.get(x["project_id"], 0), x["project"]))
        return out


def summary_detail(version_id: int) -> list[dict]:
    """名单汇总细分：逐人逐项目的人头明细。"""
    rows = list_assignments(version_id)
    for r in rows:
        r["share_num"], r["share_den"] = [int(x) for x in r["share_text"].split("/")]
    return rows


def total_headcount(version_id: int) -> float:
    with write_scope() as s:
        v = s.scalar(
            select(func.coalesce(func.sum(Assignment.calc_headcount), 0)).where(
                Assignment.version_id == version_id
            )
        )
        return round(float(v or 0), 4)
