"""费用明细与待归类（钉钉流水）服务。

职责边界：
- 待归类：只处理 raw_row 的状态流转（pending -> classified / excluded），
  归类时创建 expense_item + expense_target，并把 raw_row 标记为已归类。
- 费用明细：手工新增/修改 expense_item 与它的多选对象 expense_target。
- 一切金额用 Decimal，落库前 quantize 到 2 位。

设计说明：
expense_target 一行只能挂一个对象（person/brand/project 三选一），
这是数据库表的形状；"多选" 由"同一 item 下多行 target"来表达。
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Iterable

from sqlalchemy import delete, func, select

from app.core.models import (
    Attachment,
    ExpenseItem,
    ExpenseTarget,
    RawRow,
    VBrand,
    VCostPool,
    VExpenseClass,
    VPerson,
    VProject,
)
from app.services.repo import BusinessError, audit, write_scope

D2 = Decimal("0.01")
SOURCE_LABEL = {
    "expense": "费用明细导入",
    "dingtalk": "钉钉流水",
    "advance": "代付账单",
    "recurring": "固定摊销",
    "manual": "手工录入",
    "broadband": "宽带账单",
}


def q2(x: Decimal | float | int | None) -> Decimal:
    if x is None:
        return Decimal("0.00")
    return Decimal(str(x)).quantize(D2)


# ============================================================ 字典读取
def version_dicts(version_id: int) -> dict:
    """一次性取出当前版本的各类字典，供 UI 下拉使用。"""
    with write_scope() as s:
        persons = {p.person_id: p.name for p in
                   s.query(VPerson).where(VPerson.version_id == version_id)}
        projects = {p.project_id: p.name for p in
                    s.query(VProject).where(VProject.version_id == version_id)}
        brands = {b.brand_id: b.name for b in
                  s.query(VBrand).where(VBrand.version_id == version_id)}
        pools = {p.pool_id: p.name for p in
                 s.query(VCostPool).where(VCostPool.version_id == version_id)}
        classes = {
            c.class_id: {"name": c.name, "handling": c.handling}
            for c in s.query(VExpenseClass).where(VExpenseClass.version_id == version_id)
        }
    return {"persons": persons, "projects": projects, "brands": brands,
            "pools": pools, "classes": classes}


# ============================================================ 待归类
def pending_rows(version_id: int, keyword: str = "", only_pending: bool = True) -> list[dict]:
    with write_scope() as s:
        stmt = select(RawRow).where(RawRow.version_id == version_id)
        if only_pending:
            stmt = stmt.where(RawRow.status == "pending")
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(
                RawRow.description.like(like)
                | RawRow.project_text.like(like)
                | RawRow.approval_no.like(like)
            )
        rows = s.scalars(stmt.order_by(RawRow.doc_date, RawRow.row_no)).all()
        # 审批编号重复：同编号出现多次时高亮
        dup = {
            k for k, c in s.execute(
                select(RawRow.approval_no, func.count())
                .where(RawRow.version_id == version_id, RawRow.approval_no.is_not(None))
                .group_by(RawRow.approval_no)
                .having(func.count() > 1)
            ).all()
        }
        return [
            {
                "id": r.id,
                "row_no": r.row_no,
                "doc_date": r.doc_date.isoformat() if r.doc_date else "",
                "approval_no": r.approval_no or "",
                "project_text": r.project_text or "",
                "description": r.description or "",
                "amount": float(r.amount or 0),
                "approval_result": r.approval_result or "",
                "status": r.status,
                "exclude_reason": r.exclude_reason or "",
                "is_dup": (r.approval_no in dup) if r.approval_no else False,
            }
            for r in rows
        ]


def pending_stats(version_id: int) -> dict:
    with write_scope() as s:
        rows = s.execute(
            select(RawRow.status, func.count(), func.sum(RawRow.amount))
            .where(RawRow.version_id == version_id)
            .group_by(RawRow.status)
        ).all()
    out: dict[str, dict] = {}
    for st, c, amt in rows:
        out[st] = {"count": int(c), "amount": float(amt or 0)}
    return out


def classify_rows(version_id: int, row_ids: Iterable[int], *, class_id: int,
                  pool_id: int | None, person_ids: list[int], brand_ids: list[int],
                  project_ids: list[int], split_method: str = "equal",
                  description_override: str | None, user_id: int | None) -> dict:
    """把若干条钉钉流水归到一个费用区分，并分配到多个对象。

    拆分方式：
    - equal：总额平均拆给所有对象（默认，符合"一条费用分给多人"的口径）
    - full：每个对象都记全额（用于"这条费用同时属于这两个项目"的情况）
    """
    row_ids = [int(x) for x in row_ids if x]
    if not row_ids:
        raise BusinessError("请先勾选待归类流水")
    targets = [(p, "person") for p in person_ids] + \
              [(b, "brand") for b in brand_ids] + \
              [(j, "project") for j in project_ids]
    if not targets:
        raise BusinessError("请至少选择一个分摊对象（人员/品牌/项目）")

    created = 0
    with write_scope() as s:
        cls = s.query(VExpenseClass).filter(
            VExpenseClass.version_id == version_id, VExpenseClass.class_id == class_id).first()
        if not cls:
            raise BusinessError("费用区分不存在于当前版本快照")
        if cls.handling == "pool" and pool_id is None:
            raise BusinessError(f"「{cls.name}」是按费用池分摊的，必须指定费用池")

        rows = s.scalars(select(RawRow).where(
            RawRow.version_id == version_id, RawRow.id.in_(row_ids))).all()
        if len(rows) != len(set(row_ids)):
            raise BusinessError("部分流水已被删除，请刷新后重试")

        for r in rows:
            if r.status != "pending":
                continue
            total = q2(r.amount or 0)
            item = ExpenseItem(
                version_id=version_id, raw_row_id=r.id, source="dingtalk",
                paid_date=r.doc_date, description=(description_override or r.description or "(无事项)"),
                paid_amount=total, share_amount=total, class_id=class_id,
                pool_id=pool_id if cls.handling == "pool" else None,
                markup_included=False, approval_no=r.approval_no,
                created_by=user_id,
            )
            s.add(item)
            s.flush()
            _add_targets(s, version_id, item, targets, split_method)
            r.status = "classified"
            created += 1

    audit(version_id, "classify_rows", "raw_row", None,
          {"rows": created, "class_id": class_id, "targets": len(targets)}, user_id)
    return {"rows": created, "targets": len(targets)}


def exclude_rows(version_id: int, row_ids: Iterable[int], reason: str,
                 user_id: int | None) -> dict:
    """不纳入分摊：必须填原因，便于事后审计。"""
    row_ids = [int(x) for x in row_ids if x]
    if not row_ids:
        raise BusinessError("请先勾选流水")
    if not (reason or "").strip():
        raise BusinessError("不纳入必须填写原因")
    with write_scope() as s:
        n = s.query(RawRow).filter(
            RawRow.version_id == version_id, RawRow.id.in_(row_ids),
            RawRow.status == "pending",
        ).update({"status": "excluded", "exclude_reason": reason.strip()},
                 synchronize_session=False)
    audit(version_id, "exclude_rows", "raw_row", None, {"rows": n, "reason": reason}, user_id)
    return {"rows": n}


def revert_rows(version_id: int, row_ids: Iterable[int], user_id: int | None) -> dict:
    """撤销归类/排除：删掉关联的费用明细，流水回到待归类。"""
    row_ids = [int(x) for x in row_ids if x]
    if not row_ids:
        raise BusinessError("请先勾选流水")
    with write_scope() as s:
        items = s.scalars(select(ExpenseItem).where(
            ExpenseItem.version_id == version_id,
            ExpenseItem.raw_row_id.in_(row_ids))).all()
        for it in items:
            s.delete(it)
        s.flush()
        n = s.query(RawRow).filter(
            RawRow.version_id == version_id, RawRow.id.in_(row_ids)
        ).update({"status": "pending", "exclude_reason": None}, synchronize_session=False)
    audit(version_id, "revert_rows", "raw_row", None,
          {"rows": n, "deleted_items": len(items)}, user_id)
    return {"rows": n, "deleted_items": len(items)}


def _add_targets(s, version_id: int, item: ExpenseItem,
                 targets: list[tuple[int, str]], split_method: str) -> None:
    total = Decimal(item.share_amount)
    n = len(targets)
    if split_method == "full":
        each = None
    else:
        each = (total / Decimal(n)).quantize(Decimal("0.000001"))

    acc = Decimal("0")
    for i, (tid, kind) in enumerate(targets):
        if each is None:
            amt = total
        elif i == n - 1:
            amt = total - acc   # 尾差进最后一个
        else:
            amt = each
            acc += each
        s.add(ExpenseTarget(
            version_id=version_id, item_id=item.id,
            person_id=tid if kind == "person" else None,
            brand_id=tid if kind == "brand" else None,
            project_id=tid if kind == "project" else None,
            split_method=split_method, allocated_amount=amt,
        ))


# ============================================================ 费用明细
def list_items(version_id: int, keyword: str = "", class_id: int | None = None,
               only_excluded: bool = False) -> list[dict]:
    from app.core.models import Alias  # noqa: F401  仅用于类型提示

    with write_scope() as s:
        stmt = select(ExpenseItem).where(ExpenseItem.version_id == version_id)
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(ExpenseItem.description.like(like) | ExpenseItem.approval_no.like(like))
        if class_id:
            stmt = stmt.where(ExpenseItem.class_id == class_id)
        if only_excluded:
            stmt = stmt.where(ExpenseItem.is_excluded.is_(True))
        items = s.scalars(stmt.order_by(ExpenseItem.paid_date, ExpenseItem.id)).all()

        classes = {c.class_id: c for c in s.query(VExpenseClass).where(
            VExpenseClass.version_id == version_id)}
        pools = {p.pool_id: p.name for p in s.query(VCostPool).where(
            VCostPool.version_id == version_id)}
        persons = {p.person_id: p.name for p in s.query(VPerson).where(
            VPerson.version_id == version_id)}
        brands = {b.brand_id: b.name for b in s.query(VBrand).where(
            VBrand.version_id == version_id)}
        projects = {p.project_id: p.name for p in s.query(VProject).where(
            VProject.version_id == version_id)}
        att = {a.item_id for a in s.query(Attachment).where(
            Attachment.version_id == version_id, Attachment.item_id.is_not(None))}

        out = []
        for it in items:
            targets = []
            for t in it.targets:
                if t.person_id:
                    targets.append(persons.get(t.person_id, f"人员#{t.person_id}"))
                elif t.brand_id:
                    targets.append(brands.get(t.brand_id, f"品牌#{t.brand_id}"))
                elif t.project_id:
                    targets.append(projects.get(t.project_id, f"项目#{t.project_id}"))
            out.append({
                "id": it.id,
                "paid_date": it.paid_date.isoformat() if it.paid_date else "",
                "source": SOURCE_LABEL.get(it.source, it.source),
                "description": it.description,
                "approval_no": it.approval_no or "",
                "class_id": it.class_id,
                "class": classes[it.class_id].name if it.class_id in classes else str(it.class_id),
                "handling": classes[it.class_id].handling if it.class_id in classes else "",
                "pool_id": it.pool_id,
                "pool": pools.get(it.pool_id, "") if it.pool_id else "",
                "paid_amount": float(it.paid_amount or 0),
                "share_amount": float(it.share_amount or 0),
                "is_excluded": it.is_excluded,
                "exclude_reason": it.exclude_reason or "",
                "targets": targets,
                "target_count": len(targets),
                "has_attachment": it.id in att,
            })
        return out


def item_detail(version_id: int, item_id: int) -> dict | None:
    d = version_dicts(version_id)
    with write_scope() as s:
        it = s.get(ExpenseItem, item_id)
        if not it or it.version_id != version_id:
            return None
        return {
            "id": it.id,
            "paid_date": it.paid_date,
            "description": it.description,
            "approval_no": it.approval_no or "",
            "paid_amount": float(it.paid_amount or 0),
            "share_amount": float(it.share_amount or 0),
            "class_id": it.class_id,
            "pool_id": it.pool_id,
            "markup_included": it.markup_included,
            "is_excluded": it.is_excluded,
            "exclude_reason": it.exclude_reason or "",
            "person_ids": [t.person_id for t in it.targets if t.person_id],
            "brand_ids": [t.brand_id for t in it.targets if t.brand_id],
            "project_ids": [t.project_id for t in it.targets if t.project_id],
            "split_method": (it.targets[0].split_method if it.targets else "equal"),
            "dicts": d,
        }


def save_item(version_id: int, payload: dict, user_id: int | None,
              item_id: int | None = None) -> int:
    """新增或修改一条费用明细（含多选对象）。"""
    description = (payload.get("description") or "").strip()
    if not description:
        raise BusinessError("费用事项不能为空")
    share = q2(payload.get("share_amount") or 0)
    if share <= 0 and not payload.get("is_excluded"):
        raise BusinessError("分摊金额应大于 0（或标记为不分摊）")
    class_id = payload.get("class_id")
    if not class_id:
        raise BusinessError("请选择费用区分")

    person_ids = [int(x) for x in payload.get("person_ids") or []]
    brand_ids = [int(x) for x in payload.get("brand_ids") or []]
    project_ids = [int(x) for x in payload.get("project_ids") or []]
    split = payload.get("split_method") or "equal"
    paid_date = payload.get("paid_date")
    if isinstance(paid_date, str):
        paid_date = date.fromisoformat(paid_date) if paid_date else None

    with write_scope() as s:
        cls = s.query(VExpenseClass).filter(
            VExpenseClass.version_id == version_id, VExpenseClass.class_id == class_id).first()
        if not cls:
            raise BusinessError("费用区分无效")
        pool_id = payload.get("pool_id")
        if cls.handling == "pool" and not pool_id:
            raise BusinessError(f"「{cls.name}」是进池分摊的，必须选择费用池")

        if item_id:
            it = s.get(ExpenseItem, item_id)
            if not it or it.version_id != version_id:
                raise BusinessError("费用明细不存在")
        else:
            it = ExpenseItem(version_id=version_id, source="manual", created_by=user_id)
            s.add(it)

        it.paid_date = paid_date
        it.description = description
        it.approval_no = (payload.get("approval_no") or "").strip() or None
        paid_amount = payload.get("paid_amount")
        it.paid_amount = q2(paid_amount) if paid_amount not in (None, "") else share
        it.share_amount = share
        it.class_id = class_id
        it.pool_id = pool_id if cls.handling == "pool" else None
        it.markup_included = bool(payload.get("markup_included"))
        it.is_excluded = bool(payload.get("is_excluded"))
        it.exclude_reason = (payload.get("exclude_reason") or "").strip() or None
        if it.is_excluded and not it.exclude_reason:
            raise BusinessError("标记不分摊时必须填写原因")
        s.flush()

        s.execute(delete(ExpenseTarget).where(ExpenseTarget.item_id == it.id))
        targets = [(p, "person") for p in person_ids] + \
                  [(b, "brand") for b in brand_ids] + \
                  [(j, "project") for j in project_ids]
        if targets and not it.is_excluded and cls.handling != "pool":
            _add_targets(s, version_id, it, targets, split)
        new_id = it.id

    audit(version_id, "save_item", "expense_item", new_id,
          {"description": description, "share": float(share)}, user_id)
    return new_id


def delete_item(version_id: int, item_id: int, user_id: int | None) -> None:
    with write_scope() as s:
        it = s.get(ExpenseItem, item_id)
        if not it or it.version_id != version_id:
            raise BusinessError("费用明细不存在")
        raw_id = it.raw_row_id
        s.delete(it)
        if raw_id:
            s.flush()
            s.query(RawRow).filter(RawRow.id == raw_id).update(
                {"status": "pending"}, synchronize_session=False)
    audit(version_id, "delete_item", "expense_item", item_id, {}, user_id)


def set_excluded(version_id: int, item_id: int, excluded: bool, reason: str,
                 user_id: int | None) -> None:
    if excluded and not (reason or "").strip():
        raise BusinessError("标记不分摊时必须填写原因")
    with write_scope() as s:
        it = s.get(ExpenseItem, item_id)
        if not it or it.version_id != version_id:
            raise BusinessError("费用明细不存在")
        it.is_excluded = excluded
        it.exclude_reason = reason.strip() if excluded else None
        if excluded:
            s.execute(delete(ExpenseTarget).where(ExpenseTarget.item_id == item_id))
    audit(version_id, "set_excluded", "expense_item", item_id,
          {"excluded": excluded, "reason": reason}, user_id)


def item_stats(version_id: int) -> dict:
    """统计口径：
    - no_target 只统计「本应指定对象却没指定」的（handling=person/project），
      老板费用（none）、万达（record_only）、暂存（defer）本来就不需要有对象。
    """
    with write_scope() as s:
        total_cnt, total_amt = s.execute(
            select(func.count(), func.sum(ExpenseItem.share_amount))
            .where(ExpenseItem.version_id == version_id,
                   ExpenseItem.is_excluded.is_(False))
        ).one()
        pool_amt = s.scalar(
            select(func.sum(ExpenseItem.share_amount)).where(
                ExpenseItem.version_id == version_id,
                ExpenseItem.is_excluded.is_(False),
                ExpenseItem.pool_id.is_not(None))
        )
        excl_cnt = s.scalar(
            select(func.count()).where(ExpenseItem.version_id == version_id,
                                       ExpenseItem.is_excluded.is_(True))
        )
        has_target = select(ExpenseTarget.id).where(
            ExpenseTarget.item_id == ExpenseItem.id).exists()
        need_target_class = select(VExpenseClass.class_id).where(
            VExpenseClass.version_id == version_id,
            VExpenseClass.handling.in_(("person", "project")))
        no_target = s.scalar(
            select(func.count()).select_from(ExpenseItem).where(
                ExpenseItem.version_id == version_id,
                ExpenseItem.is_excluded.is_(False),
                ExpenseItem.class_id.in_(need_target_class),
                ~has_target)
        )
    return {
        "count": int(total_cnt or 0),
        "amount": float(total_amt or 0),
        "pool_amount": float(pool_amt or 0),
        "excluded": int(excl_cnt or 0),
        "no_target": int(no_target or 0),
    }


# ============================================================ 附件
def add_attachment(version_id: int, item_id: int | None, file_name: str, content: bytes,
                   user_id: int | None) -> int:
    """把上传内容落盘并登记。附件目录按版本隔离。"""
    import hashlib

    from app.core.config import UPLOAD_DIR

    sha = hashlib.sha256(content).hexdigest()
    d = UPLOAD_DIR / str(version_id) / "attachments"
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"{sha[:12]}_{file_name}"
    if not dest.exists():
        dest.write_bytes(content)
    with write_scope() as s:
        a = Attachment(version_id=version_id, item_id=item_id, file_name=file_name,
                       file_sha256=sha, stored_path=str(dest), size_bytes=len(content),
                       uploaded_by=user_id)
        s.add(a)
        s.flush()
        aid = a.id
    audit(version_id, "upload_attachment", "attachment", aid, {"file": file_name}, user_id)
    return aid


def attachments(version_id: int, item_id: int | None = None) -> list[dict]:
    with write_scope() as s:
        stmt = select(Attachment).where(Attachment.version_id == version_id)
        if item_id is not None:
            stmt = stmt.where(Attachment.item_id == item_id)
        rows = s.scalars(stmt.order_by(Attachment.uploaded_at.desc())).all()
        return [{"id": a.id, "file_name": a.file_name, "size": a.size_bytes,
                 "path": a.stored_path, "item_id": a.item_id,
                 "address": a.broadband_address or ""} for a in rows]


def delete_attachment(version_id: int, att_id: int, user_id: int | None) -> None:
    with write_scope() as s:
        a = s.get(Attachment, att_id)
        if not a or a.version_id != version_id:
            raise BusinessError("附件不存在")
        s.delete(a)
    audit(version_id, "delete_attachment", "attachment", att_id, {}, user_id)
