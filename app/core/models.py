"""ORM 模型。表结构以 sql/001_schema.sql 为准，这里只做映射，不改结构。

命名约定：
- 基础表（company/brand/project/person/...）可随时改；
- v_ 前缀为版本快照；
- 所有账期数据带 version_id。
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# ============================================================ 用户
class AppUser(Base):
    __tablename__ = "app_user"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(Text, unique=True)
    display_name: Mapped[str] = mapped_column(Text)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ============================================================ 基础数据
class Company(Base):
    __tablename__ = "company"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    offset_project_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    remark: Mapped[Optional[str]] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)


class Brand(Base):
    __tablename__ = "brand"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    remark: Mapped[Optional[str]] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)


class Project(Base):
    __tablename__ = "project"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    parent_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("project.id"))
    brand_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("brand.id"))
    company_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("company.id"))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    remark: Mapped[Optional[str]] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)


class Person(Base):
    __tablename__ = "person"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    default_company_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("company.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    remark: Mapped[Optional[str]] = mapped_column(Text)
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)


class ExpenseClass(Base):
    __tablename__ = "expense_class"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    handling: Mapped[str] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class CostPool(Base):
    __tablename__ = "cost_pool"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    source_type: Mapped[str] = mapped_column(Text, default="items")
    markup: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("1.1"))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Alias(Base):
    __tablename__ = "alias"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    alias: Mapped[str] = mapped_column(Text)
    company_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("company.id", ondelete="CASCADE"))
    brand_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("brand.id", ondelete="CASCADE"))
    project_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("project.id", ondelete="CASCADE"))
    person_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("person.id", ondelete="CASCADE"))
    cost_pool_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("cost_pool.id", ondelete="CASCADE"))


class RecurringTemplate(Base):
    __tablename__ = "recurring_template"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    summary: Mapped[str] = mapped_column(Text)
    cost_pool_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("cost_pool.id"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    months: Mapped[int] = mapped_column(Integer)
    monthly_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 6))
    start_month: Mapped[date] = mapped_column(Date)
    markup_included: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    remark: Mapped[Optional[str]] = mapped_column(Text)


# ============================================================ 账期与版本
class Period(Base):
    __tablename__ = "period"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    month: Mapped[date] = mapped_column(Date, unique=True)


class PeriodVersion(Base):
    __tablename__ = "period_version"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    period_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period.id"))
    version_no: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, default="draft")
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    required_days: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    prorate_joiners: Mapped[bool] = mapped_column(Boolean, default=True,
                                                  server_default="true")
    source_version_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("period_version.id"))
    change_reason: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    calculated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("app_user.id"))
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    period: Mapped[Period] = relationship(lazy="joined")


class VCompany(Base):
    __tablename__ = "v_company"
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"), primary_key=True)
    company_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("company.id"), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    offset_project_id: Mapped[Optional[int]] = mapped_column(BigInteger)


class VBrand(Base):
    __tablename__ = "v_brand"
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"), primary_key=True)
    brand_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("brand.id"), primary_key=True)
    name: Mapped[str] = mapped_column(Text)


class VProject(Base):
    __tablename__ = "v_project"
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"), primary_key=True)
    project_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("project.id"), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    brand_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    company_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class VPerson(Base):
    __tablename__ = "v_person"
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"), primary_key=True)
    person_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("person.id"), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    default_company_id: Mapped[Optional[int]] = mapped_column(BigInteger)


class VExpenseClass(Base):
    __tablename__ = "v_expense_class"
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"), primary_key=True)
    class_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("expense_class.id"), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    handling: Mapped[str] = mapped_column(Text)


class VCostPool(Base):
    __tablename__ = "v_cost_pool"
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"), primary_key=True)
    pool_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("cost_pool.id"), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text)
    markup: Mapped[Decimal] = mapped_column(Numeric(8, 4))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class VPoolExclusion(Base):
    __tablename__ = "v_pool_exclusion"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    pool_id: Mapped[int] = mapped_column(BigInteger)
    project_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    person_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    reason: Mapped[Optional[str]] = mapped_column(Text)


# ============================================================ 人员分配
class Assignment(Base):
    __tablename__ = "assignment"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    person_id: Mapped[int] = mapped_column(BigInteger)
    project_id: Mapped[int] = mapped_column(BigInteger)
    company_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    share_num: Mapped[int] = mapped_column(Integer, default=1)
    share_den: Mapped[int] = mapped_column(Integer, default=1)
    change_type: Mapped[str] = mapped_column(Text, default="full")
    join_date: Mapped[Optional[date]] = mapped_column(Date)
    leave_date: Mapped[Optional[date]] = mapped_column(Date)
    attendance_days: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2))
    override_headcount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 8))
    override_reason: Mapped[Optional[str]] = mapped_column(Text)
    calc_headcount: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 8))
    remark: Mapped[Optional[str]] = mapped_column(Text)


# ============================================================ 导入与费用
class ImportBatch(Base):
    __tablename__ = "import_batch"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    template_type: Mapped[str] = mapped_column(Text)
    file_name: Mapped[str] = mapped_column(Text)
    file_sha256: Mapped[str] = mapped_column(String(64))
    sheet_name: Mapped[str] = mapped_column(Text, default="")
    stored_path: Mapped[str] = mapped_column(Text)
    imported_by: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("app_user.id"))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RawRow(Base):
    __tablename__ = "raw_row"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    batch_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("import_batch.id", ondelete="CASCADE"))
    row_no: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    approval_no: Mapped[Optional[str]] = mapped_column(Text)
    doc_date: Mapped[Optional[date]] = mapped_column(Date)
    project_text: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))
    approval_result: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="pending")
    exclude_reason: Mapped[Optional[str]] = mapped_column(Text)


class ExpenseItem(Base):
    __tablename__ = "expense_item"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    raw_row_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("raw_row.id"))
    recurring_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("recurring_template.id"))
    source: Mapped[str] = mapped_column(Text)
    paid_date: Mapped[Optional[date]] = mapped_column(Date)
    belong_month: Mapped[Optional[date]] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text)
    paid_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))
    share_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    class_id: Mapped[int] = mapped_column(BigInteger)
    pool_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    markup_included: Mapped[bool] = mapped_column(Boolean, default=False)
    is_excluded: Mapped[bool] = mapped_column(Boolean, default=False)
    exclude_reason: Mapped[Optional[str]] = mapped_column(Text)
    approval_no: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("app_user.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    targets: Mapped[list["ExpenseTarget"]] = relationship(
        back_populates="item", cascade="all, delete-orphan", lazy="selectin"
    )


class ExpenseTarget(Base):
    __tablename__ = "expense_target"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    item_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("expense_item.id", ondelete="CASCADE"))
    person_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    brand_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    project_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    split_method: Mapped[str] = mapped_column(Text, default="equal")
    split_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 6))
    allocated_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(18, 6))

    item: Mapped[ExpenseItem] = relationship(back_populates="targets")


class AdvancePayment(Base):
    __tablename__ = "advance_payment"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    batch_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("import_batch.id"))
    company_id: Mapped[int] = mapped_column(BigInteger)
    item_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("expense_item.id"))
    description: Mapped[str] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    offset_scope: Mapped[str] = mapped_column(Text, default="office")
    offset_project_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    remark: Mapped[Optional[str]] = mapped_column(Text)


class BroadbandLine(Base):
    __tablename__ = "broadband_line"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    batch_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("import_batch.id"))
    owner_name: Mapped[Optional[str]] = mapped_column(Text)
    person_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    main_card: Mapped[Optional[str]] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    category: Mapped[Optional[str]] = mapped_column(Text)
    address: Mapped[str] = mapped_column(Text)
    pool_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    is_adjustment: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[Optional[str]] = mapped_column(Text)


class Attachment(Base):
    __tablename__ = "attachment"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    item_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("expense_item.id", ondelete="CASCADE"))
    advance_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("advance_payment.id", ondelete="CASCADE"))
    batch_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("import_batch.id", ondelete="CASCADE"))
    broadband_address: Mapped[Optional[str]] = mapped_column(Text)
    file_name: Mapped[str] = mapped_column(Text)
    file_sha256: Mapped[str] = mapped_column(String(64))
    stored_path: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    uploaded_by: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("app_user.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ============================================================ 计算结果
class PoolResult(Base):
    __tablename__ = "pool_result"
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"), primary_key=True)
    pool_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    base_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    pool_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    total_headcount: Mapped[Decimal] = mapped_column(Numeric(14, 8))
    excluded_headcount: Mapped[Decimal] = mapped_column(Numeric(14, 8), default=0)
    denominator: Mapped[Decimal] = mapped_column(Numeric(14, 8))


class AllocationLine(Base):
    __tablename__ = "allocation_line"
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"), primary_key=True)
    pool_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    headcount: Mapped[Decimal] = mapped_column(Numeric(14, 8))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    rounding_adjust: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)


class Settlement(Base):
    __tablename__ = "settlement"
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"), primary_key=True)
    project_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    headcount: Mapped[Decimal] = mapped_column(Numeric(14, 8), default=0)
    pool_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    direct_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    advance_offset: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)


class ChargeSummary(Base):
    __tablename__ = "charge_summary"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("period_version.id", ondelete="CASCADE"))
    person_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    brand_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    class_id: Mapped[int] = mapped_column(BigInteger)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("app_user.id"))
    action: Mapped[str] = mapped_column(Text)
    entity: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    version_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
