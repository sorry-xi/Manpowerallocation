"""导入落地：把解析结果写进数据库（raw_row / expense_item / broadband_line / advance_payment）。"""
from __future__ import annotations

import hashlib
import shutil
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select

from app.core.config import UPLOAD_DIR
from app.core.models import (
    AdvancePayment,
    Alias,
    BroadbandLine,
    CostPool,
    ExpenseItem,
    ExpenseTarget,
    ImportBatch,
    PeriodVersion,
    RawRow,
    RecurringTemplate,
    VCompany,
    VCostPool,
    VExpenseClass,
    VPerson,
    VProject,
)
from app.services import excel_import as xi
from app.services.repo import BusinessError, audit, write_scope

TEMPLATE_LABELS = {
    "roster": "分摊名单",
    "expense": "费用明细",
    "broadband": "宽带账单",
    "advance": "代付账单",
    "recurring": "每月固定支出",
    "dingtalk": "钉钉流水",
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _store(version_id: int, src: Path) -> tuple[str, str]:
    sha = _sha256(src)
    dest_dir = UPLOAD_DIR / str(version_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{sha[:12]}_{src.name}"
    if not dest.exists():
        shutil.copy2(src, dest)
    return sha, str(dest)


def _register_batch(s, version_id: int, template: str, file_name: str, sha: str,
                    sheet: str, stored: str, user_id: int | None) -> ImportBatch:
    exist = s.scalar(
        select(ImportBatch).where(
            ImportBatch.version_id == version_id,
            ImportBatch.file_sha256 == sha,
            ImportBatch.sheet_name == sheet,
        )
    )
    if exist:
        raise BusinessError(f"该文件（{sheet}）本月已导入过，请勿重复导入")
    b = ImportBatch(
        version_id=version_id, template_type=template, file_name=file_name,
        file_sha256=sha, sheet_name=sheet, stored_path=stored, imported_by=user_id,
    )
    s.add(b)
    s.flush()
    return b


# ------------------------------------------------------------ 分摊名单
def import_roster(version_id: int, src: Path, user_id: int | None,
                  sheet: str | None = None) -> dict:
    _, rows = xi.parse_roster(src, sheet)
    if not rows:
        raise BusinessError("未解析到任何人员行，请检查表格结构")
    from app.services.assignment import replace_assignments

    payload = [
        {
            "person_name": r.person_name,
            "project_name": r.project_name,
            "company_name": r.company_name,
            "share_num": r.share_num,
            "share_den": r.share_den,
            "change_type": r.change_type,
            "attendance_days": r.attendance_days,
            "remark": r.remark,
        }
        for r in rows
    ]
    res = replace_assignments(version_id, payload, user_id)
    res["parsed"] = len(rows)
    return res


# ------------------------------------------------------------ 钉钉流水
def import_dingtalk(version_id: int, src: Path, user_id: int | None,
                    sheet: str) -> dict:
    rows = xi.parse_dingtalk(src, sheet)
    sha, stored = _store(version_id, src)
    with write_scope() as s:
        b = _register_batch(s, version_id, "dingtalk", src.name, sha, sheet, stored, user_id)
        n = 0
        for r in rows:
            s.add(RawRow(
                version_id=version_id, batch_id=b.id, row_no=r.row_no, data=r.data,
                approval_no=r.approval_no or None, doc_date=r.doc_date,
                project_text=r.project_text, description=r.description,
                amount=r.amount, approval_result=r.approval_result,
            ))
            n += 1
        # 审批编号重复提示
        dup = s.execute(
            select(RawRow.approval_no, func.count())
            .where(RawRow.version_id == version_id, RawRow.approval_no.is_not(None))
            .group_by(RawRow.approval_no)
            .having(func.count() > 1)
        ).all()
    audit(version_id, "import_dingtalk", "raw_row", None, {"rows": n, "sheet": sheet}, user_id)
    return {"rows": n, "duplicates": [d[0] for d in dup]}


# ------------------------------------------------------------ 费用明细
def import_expense(version_id: int, src: Path, user_id: int | None,
                   sheet: str | None = None) -> dict:
    rows = xi.parse_expense(src, sheet)
    sha, stored = _store(version_id, src)
    created, unknown_class, unknown_pool, missing_target = 0, set(), set(), 0
    with write_scope() as s:
        b = _register_batch(s, version_id, "expense", src.name, sha, sheet or "费用明细", stored, user_id)
        cls = {c.name: (c.class_id, c.handling) for c in s.query(VExpenseClass)
               .where(VExpenseClass.version_id == version_id)}
        pools = {p.name: p.pool_id for p in s.query(VCostPool).where(VCostPool.version_id == version_id)}
        alias_map = {a.alias: a for a in s.query(Alias)}
        pool_all = {p.id: p.name for p in s.query(CostPool)}
        # 别名：费用池写法 -> pool_id（如 "放至黄淑华费用进行分摊" -> 黄淑华费用）
        alias_pool = {}
        for a in s.query(Alias).filter(Alias.cost_pool_id.is_not(None)):
            alias_pool[a.alias] = a.cost_pool_id

        for r in rows:
            cname = r.class_name or "集体费用"
            if cname not in cls:
                unknown_class.add(cname)
                continue
            class_id, handling = cls[cname]
            amount = r.share_amount if r.share_amount is not None else (r.paid_amount or Decimal(0))
            item = ExpenseItem(
                version_id=version_id, source=r.source, paid_date=r.paid_date,
                belong_month=None, description=r.description or "(无事项)",
                paid_amount=r.paid_amount, share_amount=amount,
                class_id=class_id, created_by=user_id,
            )
            cat = r.category or ""
            target_person_id = None
            target_project_id = None

            if handling == "pool":
                pid = pools.get(cat) or alias_pool.get(cat)
                if pid is None:
                    for pname, pid2 in pools.items():
                        if pname in cat:
                            pid = pid2
                            break
                if pid is None and cat:
                    unknown_pool.add(cat)
                item.pool_id = pid
            elif handling == "person":
                name = _extract_person(cat)
                if name:
                    from app.core.models import VPerson as VP

                    pid = s.scalar(select(VP.person_id).where(VP.version_id == version_id, VP.name == name))
                    if pid:
                        target_person_id = pid
                        item.pool_id = pools.get(f"{name}费用") if name in (
                            "黄淑华", "林美吟", "欧婉贤", "罗瑜") else None
                        if name == "前台":
                            item.pool_id = pools.get("行政前台费用")
                else:
                    missing_target += 1
            elif handling == "project":
                pname = _extract_project(cat)
                pid = s.scalar(
                    select(VProject.project_id).where(
                        VProject.version_id == version_id, VProject.name == pname)
                )
                if pid is None:
                    # 模糊：项目部名包含关键字
                    for vp in s.query(VProject).where(VProject.version_id == version_id):
                        if pname and (pname in vp.name or vp.name in pname):
                            pid = vp.project_id
                            break
                if pid:
                    target_project_id = pid
                else:
                    missing_target += 1

            if "本月不计" in cat:
                item.is_excluded = True
                item.exclude_reason = cat
            if r.allocate_flag == "不分摊" and handling not in ("none", "record_only"):
                item.is_excluded = True
                item.exclude_reason = item.exclude_reason or "原表标记不分摊"
            s.add(item)
            s.flush()   # 拿到 item.id 再挂对象

            if target_person_id:
                s.add(ExpenseTarget(version_id=version_id, item_id=item.id,
                                    person_id=target_person_id, split_method="equal"))
            if target_project_id:
                s.add(ExpenseTarget(version_id=version_id, item_id=item.id,
                                    project_id=target_project_id, split_method="equal"))
            created += 1
        s.flush()
    audit(version_id, "import_expense", "expense_item", None, {"rows": created}, user_id)
    return {"rows": created, "unknown_class": sorted(unknown_class),
            "unknown_pool": sorted(unknown_pool), "missing_target": missing_target}


def _extract_person(cat: str) -> str:
    """"放至后端莫文锦费用进行分摊" -> "莫文锦" """
    for mark in ("后端", "放至", "计入"):
        if mark in cat:
            t = cat.split(mark, 1)[1]
            t = t.replace("费用进行分摊", "").replace("费用分摊", "").replace("承担费用", "").strip()
            return t
    return ""


def _extract_project(cat: str) -> str:
    t = cat.replace("放至", "").replace("项目部承担费用", "").replace("项目承担费用", "")
    t = t.replace("承担费用", "").replace("项目部", "项目").strip()
    return t


def _pool_by_person(s, version_id: int, person_name: str, pools: dict) -> int | None:
    """黄淑华 / 林美吟 / 欧婉贤 / 罗瑜 / 前台 有对应费用池。"""
    from app.core.models import CostPool

    for key in (f"{person_name}费用",):
        if key in pools:
            return pools[key]
    return None


# ------------------------------------------------------------ 宽带
def import_broadband(version_id: int, src: Path, user_id: int | None,
                     sheet: str | None = None, default_address: str = "云璟汇",
                     pool_id: int | None = None) -> dict:
    rows = xi.parse_broadband(src, sheet, default_address)
    sha, stored = _store(version_id, src)
    with write_scope() as s:
        b = _register_batch(s, version_id, "broadband", src.name, sha, sheet or "宽带账单", stored, user_id)
        for r in rows:
            s.add(BroadbandLine(
                version_id=version_id, batch_id=b.id, owner_name=r.owner_name,
                main_card=r.main_card or None, amount=r.amount, category=r.category,
                address=r.address, pool_id=pool_id,
            ))
    by_addr: dict[str, Decimal] = {}
    for r in rows:
        by_addr[r.address] = by_addr.get(r.address, Decimal(0)) + r.amount
    audit(version_id, "import_broadband", "broadband_line", None, {"rows": len(rows)}, user_id)
    return {"rows": len(rows), "by_address": {k: float(v) for k, v in by_addr.items()}}


def broadband_summary(version_id: int) -> list[dict]:
    with write_scope() as s:
        rows = s.execute(
            select(BroadbandLine.address, func.count(), func.sum(BroadbandLine.amount),
                   func.min(BroadbandLine.pool_id))
            .where(BroadbandLine.version_id == version_id)
            .group_by(BroadbandLine.address)
            .order_by(BroadbandLine.address)
        ).all()
        pools = {p.pool_id: p.name for p in s.query(VCostPool).where(VCostPool.version_id == version_id)}
        return [
            {"address": a, "lines": int(c), "amount": float(amt or 0), "pool_id": pid,
             "pool": pools.get(pid, "")}
            for a, c, amt, pid in rows
        ]


def set_broadband_pool(version_id: int, address: str, pool_id: int | None,
                       user_id: int | None) -> None:
    with write_scope() as s:
        s.query(BroadbandLine).filter(
            BroadbandLine.version_id == version_id, BroadbandLine.address == address
        ).update({"pool_id": pool_id})
    audit(version_id, "set_broadband_pool", "broadband_line", None,
          {"address": address, "pool_id": pool_id}, user_id)


# ------------------------------------------------------------ 代付
def import_advance(version_id: int, src: Path, user_id: int | None,
                   sheet: str | None = None) -> dict:
    rows = xi.parse_advance(src, sheet)
    sha, stored = _store(version_id, src)
    created, unknown = 0, set()
    with write_scope() as s:
        b = _register_batch(s, version_id, "advance", src.name, sha, sheet or "应付账单", stored, user_id)
        comps = {c.name: c.company_id for c in s.query(VCompany).where(VCompany.version_id == version_id)}
        # 别名
        for a in s.query(Alias).filter(Alias.company_id.is_not(None)):
            comps.setdefault(a.alias, a.company_id)
        for r in rows:
            cid = comps.get(r.company_name)
            if not cid:
                for name, c2 in comps.items():
                    if name and (name in r.company_name or r.company_name in name):
                        cid = c2
                        break
            if not cid:
                unknown.add(r.company_name)
                continue
            s.add(AdvancePayment(
                version_id=version_id, batch_id=b.id, company_id=cid,
                description=r.description, amount=r.amount,
                offset_scope="office", remark=r.remark or None,
            ))
            created += 1
    audit(version_id, "import_advance", "advance_payment", None, {"rows": created}, user_id)
    return {"rows": created, "unknown_company": sorted(unknown)}


def advance_summary(version_id: int) -> list[dict]:
    with write_scope() as s:
        rows = s.execute(
            select(AdvancePayment.company_id, func.count(), func.sum(AdvancePayment.amount))
            .where(AdvancePayment.version_id == version_id,
                   AdvancePayment.offset_scope == "office")
            .group_by(AdvancePayment.company_id)
        ).all()
        comps = {c.company_id: c.name for c in s.query(VCompany).where(VCompany.version_id == version_id)}
        return [
            {"company_id": cid, "company": comps.get(cid, str(cid)),
             "items": int(c), "amount": float(amt or 0)}
            for cid, c, amt in rows
        ]


# ------------------------------------------------------------ 固定支出
def import_recurring(version_id: int, src: Path, user_id: int | None,
                     sheet: str | None = None,
                     pool_name: str = "boss账号",
                     months: int = 12) -> dict:
    """把「每月固定支出」登记成摊销模板（同一摘要不重复登记）。"""
    rows = xi.parse_recurring(src, sheet)
    created, skipped = 0, 0
    with write_scope() as s:
        pid = s.scalar(
            select(VCostPool.pool_id).where(
                VCostPool.version_id == version_id, VCostPool.name == pool_name)
        )
        for r in rows:
            exist = s.scalar(
                select(RecurringTemplate).where(RecurringTemplate.summary == r.summary)
            )
            if exist:
                skipped += 1
                continue
            start = r.start_date or date(2026, 1, 1)
            s.add(RecurringTemplate(
                summary=r.summary,
                start_month=date(start.year, start.month, 1),
                months=months,
                total_amount=(r.monthly_amount * months).quantize(Decimal("0.01")),
                monthly_amount=r.monthly_amount,
                cost_pool_id=pid,
                markup_included=False,
                is_active=True,
                remark=r.remark or None,
            ))
            created += 1
    audit(version_id, "import_recurring", "recurring_template", None,
          {"created": created, "skipped": skipped}, user_id)
    return {"rows": created, "skipped": skipped}


def generate_recurring(version_id: int, user_id: int | None) -> dict:
    """把「每月固定支出」按账期生成费用明细。同版本同模板只生成一次。"""
    with write_scope() as s:
        v = s.get(PeriodVersion, version_id)
        from app.core.models import Period

        period = s.get(Period, v.period_id)
        month = period.month
        templates = s.query(RecurringTemplate).filter(RecurringTemplate.is_active.is_(True)).all()
        cls = s.scalar(
            select(VExpenseClass.class_id).where(
                VExpenseClass.version_id == version_id, VExpenseClass.name == "集体费用"
            )
        )
        n = 0
        for t in templates:
            # 期数范围：start_month + months
            idx = (month.year - t.start_month.year) * 12 + (month.month - t.start_month.month)
            if idx < 0 or idx >= t.months:
                continue
            exist = s.scalar(
                select(ExpenseItem).where(ExpenseItem.version_id == version_id,
                                          ExpenseItem.recurring_id == t.id)
            )
            if exist:
                continue
            monthly = (Decimal(t.monthly_amount) if t.monthly_amount is not None
                       else Decimal(t.total_amount) / Decimal(t.months)).quantize(Decimal("0.01"))
            s.add(ExpenseItem(
                version_id=version_id, recurring_id=t.id, source="recurring",
                belong_month=month, description=f"[固定摊销] {t.summary}",
                paid_amount=monthly, share_amount=monthly, class_id=cls,
                pool_id=t.cost_pool_id, markup_included=t.markup_included,
                created_by=user_id,
            ))
            n += 1
    audit(version_id, "generate_recurring", "expense_item", None, {"rows": n}, user_id)
    return {"rows": n}
