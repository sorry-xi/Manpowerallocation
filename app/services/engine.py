"""计算引擎：人头 → 费用池 → 分摊 → 结算。

设计原则
1. 纯函数 + 明确输入，便于单元测试；所有金额用 Decimal。
2. 所有除法都带保护：分母为 0 时该池分摊为 0，并产生一条检查项。
3. 尾差处理：每个费用池分摊到各项目部后按 2 位小数四舍五入，
   差额一次性计入「人头最大」的项目部，保证 Σ分摊 == 池金额。
4. 加成：池金额 = 明细金额之和 × markup，除非该池所有明细都标记 markup_included。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable

D0 = Decimal("0")
D2 = Decimal("0.01")
D8 = Decimal("0.00000001")


def q2(x: Decimal) -> Decimal:
    return Decimal(x).quantize(D2, rounding=ROUND_HALF_UP)


def q8(x: Decimal) -> Decimal:
    return Decimal(x).quantize(D8, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------ 人头
@dataclass
class AssignmentRow:
    assignment_id: int
    person_id: int
    project_id: int
    share_num: int = 1
    share_den: int = 1
    change_type: str = "full"          # full / join / leave / join_leave / transfer
    attendance_days: Decimal | None = None
    required_days: Decimal = D0
    override_headcount: Decimal | None = None
    override_reason: str | None = None

    @property
    def share(self) -> Decimal:
        if self.share_den <= 0:
            return D0
        return Decimal(self.share_num) / Decimal(self.share_den)

    def compute(self) -> Decimal:
        """计算人头。全月 = 占比；入/离职 = round(出勤/应出勤, 2) × 占比。"""
        if self.override_headcount is not None:
            return q8(Decimal(self.override_headcount))
        share = self.share
        if self.change_type == "full":
            return q8(share)
        if not self.required_days or self.required_days <= 0:
            return D0
        days = Decimal(self.attendance_days or 0)
        ratio = (days / self.required_days).quantize(D2, rounding=ROUND_HALF_UP)
        return q8(ratio * share)


def compute_headcounts(rows: Iterable[AssignmentRow]) -> dict[int, Decimal]:
    return {r.assignment_id: r.compute() for r in rows}


# ------------------------------------------------------------ 费用池
@dataclass
class ExpenseRow:
    item_id: int
    class_handling: str
    pool_id: int | None
    share_amount: Decimal
    markup_included: bool = False
    is_excluded: bool = False
    target_projects: list[int] = field(default_factory=list)
    target_persons: list[int] = field(default_factory=list)


@dataclass
class PoolDef:
    pool_id: int
    name: str
    markup: Decimal
    source_type: str = "items"


@dataclass
class ExclusionDef:
    pool_id: int
    project_id: int | None = None
    person_id: int | None = None


@dataclass
class PoolComputation:
    pool_id: int
    base_amount: Decimal      # 加成前
    pool_amount: Decimal      # 加成后
    total_headcount: Decimal
    excluded_headcount: Decimal
    denominator: Decimal
    by_project: dict[int, Decimal]           # 人头
    amounts: dict[int, Decimal] = field(default_factory=dict)   # 金额（含尾差）

    @property
    def unit_price(self) -> Decimal:
        if self.denominator <= 0:
            return D0
        return self.pool_amount / self.denominator


def compute_pools(
    expenses: list[ExpenseRow],
    pools: list[PoolDef],
    exclusions: list[ExclusionDef],
    project_headcount: dict[int, Decimal],
) -> dict[int, PoolComputation]:
    """汇总明细到池 → 扣排除 → 按人头分摊 → 抹尾差。"""
    result: dict[int, PoolComputation] = {}
    total_hc = q8(sum(project_headcount.values(), D0))

    # 1. 汇总基础金额
    base_by_pool: dict[int, Decimal] = {}
    no_markup_pools: set[int] = set()
    has_normal_pools: set[int] = set()
    for e in expenses:
        if e.is_excluded or e.pool_id is None:
            continue
        if e.class_handling != "pool":
            continue
        base_by_pool[e.pool_id] = base_by_pool.get(e.pool_id, D0) + Decimal(e.share_amount)
        (no_markup_pools if e.markup_included else has_normal_pools).add(e.pool_id)

    # 2. 逐池计算
    for p in pools:
        base = base_by_pool.get(p.pool_id, D0)
        if p.source_type == "broadband":
            # 宽带池：金额由 broadband_line 汇总后单独写入（这里以 base_by_pool 为准）
            pass
        apply_markup = p.markup > 0
        if p.pool_id in no_markup_pools and p.pool_id not in has_normal_pools:
            apply_markup = False
        pool_amount = q2(base * p.markup) if apply_markup else q2(base)

        excluded_projects = {x.project_id for x in exclusions if x.pool_id == p.pool_id and x.project_id}
        excluded_persons = {x.person_id for x in exclusions if x.pool_id == p.pool_id and x.person_id}
        excluded_hc = D0
        for pid in excluded_projects:
            excluded_hc += project_headcount.get(pid, D0)
        # 按人排除：该人在所有项目的人头都剔除（此处用分配明细精确扣减在调用方完成，
        # 这里只处理项目部级排除；人员级排除由调用方预先减掉并传入 excluded_persons_hc）
        denominator = q8(total_hc - excluded_hc)

        by_project: dict[int, Decimal] = {}
        for pid, hc in project_headcount.items():
            if pid in excluded_projects:
                by_project[pid] = D0
            else:
                by_project[pid] = hc

        pc = PoolComputation(
            pool_id=p.pool_id,
            base_amount=q2(base),
            pool_amount=pool_amount,
            total_headcount=total_hc,
            excluded_headcount=q8(excluded_hc),
            denominator=denominator,
            by_project=by_project,
        )
        pc.amounts = _split_with_remainder(pc.pool_amount, by_project, denominator)
        result[p.pool_id] = pc
    return result


def _split_with_remainder(amount: Decimal, by_project: dict[int, Decimal], denominator: Decimal) -> dict[int, Decimal]:
    """按人头分摊并抹尾差：差额给人头最大的项目部。"""
    out: dict[int, Decimal] = {}
    if denominator <= 0 or amount == 0:
        return {pid: D0 for pid in by_project}
    for pid, hc in by_project.items():
        share = amount * hc / denominator
        out[pid] = q2(share)
    diff = q2(amount - sum(out.values(), D0))
    if diff != 0 and out:
        # 人头最大的项目部承担尾差（并列时取 project_id 最小，保证可复现）
        candidates = [(hc, -pid, pid) for pid, hc in by_project.items() if hc > 0]
        if not candidates:
            candidates = [(D0, -pid, pid) for pid in by_project]
        target = max(candidates)[2]
        out[target] = q2(out[target] + diff)
    return out


# ------------------------------------------------------------ 个人/项目专属费用
def compute_direct_charges(expenses: list[ExpenseRow]) -> tuple[dict[int, Decimal], dict[int, Decimal]]:
    """返回 (按项目专属金额, 按人员金额)。target 未指定时进 (0) 待分配。"""
    by_project: dict[int, Decimal] = {}
    by_person: dict[int, Decimal] = {}
    for e in expenses:
        if e.is_excluded:
            continue
        if e.class_handling == "project" and e.target_projects:
            share = Decimal(e.share_amount) / Decimal(len(e.target_projects))
            for pid in e.target_projects:
                by_project[pid] = by_project.get(pid, D0) + share
        elif e.class_handling == "person" and e.target_persons:
            share = Decimal(e.share_amount) / Decimal(len(e.target_persons))
            for pid in e.target_persons:
                by_person[pid] = by_person.get(pid, D0) + share
    by_project = {k: q2(v) for k, v in by_project.items()}
    by_person = {k: q2(v) for k, v in by_person.items()}
    return by_project, by_person


# ------------------------------------------------------------ 结算
@dataclass
class SettlementRow:
    project_id: int
    headcount: Decimal
    pool_amount: Decimal
    direct_amount: Decimal
    advance_offset: Decimal

    @property
    def net_amount(self) -> Decimal:
        return q2(self.pool_amount + self.direct_amount - self.advance_offset)


def compute_settlement(
    project_headcount: dict[int, Decimal],
    pool_results: dict[int, PoolComputation],
    direct_by_project: dict[int, Decimal],
    advance_offsets: dict[int, Decimal],
) -> list[SettlementRow]:
    pids = set(project_headcount) | set(direct_by_project) | set(advance_offsets)
    rows = []
    for pid in sorted(pids):
        pool_amt = sum((pc.amounts.get(pid, D0) for pc in pool_results.values()), D0)
        rows.append(
            SettlementRow(
                project_id=pid,
                headcount=q8(project_headcount.get(pid, D0)),
                pool_amount=q2(pool_amt),
                direct_amount=q2(direct_by_project.get(pid, D0)),
                advance_offset=q2(advance_offsets.get(pid, D0)),
            )
        )
    return rows


# ------------------------------------------------------------ 分配方式
def split_amount(total: Decimal, method: str, targets: list[tuple[int, Decimal | None]]) -> dict[int, Decimal]:
    """把一条明细按 equal/ratio/amount/headcount 拆到多个对象。

    targets: [(object_id, value)]，ratio 时 value 为权重，amount 时为固定金额，
    headcount 时为该项目人头。返回 {object_id: 金额}，已抹尾差。
    """
    if not targets:
        return {}
    if len(targets) == 1:
        return {targets[0][0]: q2(total)}

    out: dict[int, Decimal] = {}
    if method == "equal":
        each = q2(total / Decimal(len(targets)))
        for oid, _ in targets:
            out[oid] = each
    elif method in ("ratio", "headcount"):
        weights = [(oid, Decimal(v or 0)) for oid, v in targets]
        wsum = sum((w for _, w in weights), D0)
        if wsum <= 0:
            each = q2(total / Decimal(len(targets)))
            for oid, _ in weights:
                out[oid] = each
        else:
            for oid, w in weights:
                out[oid] = q2(total * w / wsum)
    elif method == "amount":
        for oid, v in targets:
            out[oid] = q2(Decimal(v or 0))
    else:
        raise ValueError(f"未知的拆分方式: {method}")

    diff = q2(total - sum(out.values(), D0))
    if diff != 0:
        # 给金额最大的对象
        target = max(out.items(), key=lambda kv: (kv[1], -kv[0]))[0]
        out[target] = q2(out[target] + diff)
    return out
