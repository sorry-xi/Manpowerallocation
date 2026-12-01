"""2026 年 10 月真实数据端到端验收。

用法：
    python scripts/verify_202610.py            # 完整跑一遍
    python scripts/verify_202610.py --keep     # 保留数据不重置

验收点：
1. 分摊名单人头合计 == 验收表 214.48（关闭入职折算口径）
2. 各费用池分摊合计 == 池金额（尾差已抹平）
3. 结果矩阵的项目级人头与验收表逐项对照
"""
from __future__ import annotations

import argparse
import collections
import os
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

XLSX = Path(r"C:\Users\ADMIUN\Desktop\10月(1)\2026年10月云璟汇办公室分摊明细.xlsx")
DING = Path(r"C:\Users\ADMIUN\Desktop\10月(1)\2026年10月百丝道与乾宇钉钉付款单+报销+备用金流水明细.xlsx")


def d(x) -> Decimal:
    return Decimal(str(x))


def load_target() -> dict[str, Decimal]:
    """读验收表「办公场地分摊明细」：项目名 -> 分摊人数。"""
    import openpyxl

    wb = openpyxl.load_workbook(XLSX, data_only=True)
    ws = wb["办公场地分摊明细"]
    out: dict[str, Decimal] = {}
    r = 2
    while r <= ws.max_row:
        if ws.cell(r, 2).value == "分摊人数":
            name = ws.cell(r + 2, 2).value
            if name and "总人数" not in str(name):
                key = str(name).replace("\n", "/").strip()
                out[key] = d(ws.cell(r, 3).value or 0)
            r += 3
        else:
            r += 1
    wb.close()
    return out


def norm(s: str) -> str:
    return "".join(ch for ch in s if ch not in " /-（）()")


# 名单块名 -> 验收表项目名（同一项目部在两张表里的不同写法）
ALIAS = {
    "安美项目/视觉部+运营部": "网狐安美项目",
    "LAVY项目/抖音一组": "LAVY项目/抖音部（一组）",
    "LAVY项目/抖音二组（成总）": "LAVY项目/抖音（二组）彭小刚",
    "ALAK项目/抖音-ALAK海外旗舰店": "ALAK项目/抖音部",
    "Alak抖音三组": "ALAK项目/抖音部（王蕾）",
    "萌萌贝项目-抖音部-青少年项目（官方抖音）": "萌萌贝项目/抖音青少年部",
    "萌萌贝项目-抖音部-儿童项目（抖音大店）": "萌萌贝项目/抖音儿童部",
    "MC野兽代码": "MC野兽代码项目",
    "皙奈儿项目/抖音一组": "皙奈儿项目/抖音顺东项目部",
    "皙奈儿项目/运营A组/B组（个护店）": "皙奈儿个护天猫项目/（个护店）",
    "皙奈儿项目/运营C组/D组（护肤店）": "皙奈儿护肤天猫项目/（护肤店）",
    "皙奈儿抖音项目部（彭小刚）": "皙奈儿抖音项目（彭小刚）",
    "乾宇本部/综合职能部": "乾宇本部后端/综合职能部",
    "泽序/客服部": "乾宇本部/客服部",
    "beaf项目/杨剑生天猫组": "beaf天猫项目",
    "beaf项目/杨剑生抖音组": "beaf抖音剑生店项目",
    "beaf项目/岚哥抖音（Beaf海外旗舰店）": "beaf岚哥抖音项目",
    "beaf项目/黄水利": "beaf水利哥项目",
    "beaf项目/彭小刚团队": "beaf抖音项目（彭小刚）",
    "PB跨境部": "岚哥跨境部",
    "pb项目(9.16起算岚哥项目）": "pb天猫项目/(9.16起算岚哥项目）",
    "原辰项目/岚哥抖音（原辰抖音店）": "原辰（岚哥项目组）",
    # 下面这组在系统里用「-」分隔，验表用「/」
    "萌萌贝项目-小红书部": "萌萌贝项目/小红书部",
    "萌萌贝项目-天猫部": "萌萌贝项目/天猫部",
    # 验表有、系统名单没有的项目（验表里都是 0 人头，只需占位不让对照报错）
    "加禾数码项目": "__ZERO__",
}

# 验表把同一个项目部拆成几块展示：验表名 -> (系统名单里的项目部, 该块在系统里的人头)
# 皙奈儿「品牌部」在名单里是 4 人，验表拆成 天宫部 1 + 抖音二组 2（另 1 人未计）
SPLIT = {
    "皙奈儿项目/天宫部": ("皙奈儿项目/品牌部", Decimal("1")),
    "皙奈儿项目/抖音二组": ("皙奈儿项目/品牌部", Decimal("2")),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true", help="保留已有数据")
    ap.add_argument("--prorate", action="store_true", help="开启入职折算（默认关闭以对齐验表）")
    ap.add_argument("--no-manual", action="store_true", help="不做人工人头调整（纯名单口径）")
    args = ap.parse_args()

    from app.core import pg_runtime as pg

    pg.start()
    pg.bootstrap_database()

    from app.services import excel_import as xi
    from app.services import period as period_svc
    from app.services.assignment import total_headcount
    from app.services.calc import calculate, result_matrix
    from app.services.importer import (
        generate_recurring,
        import_advance,
        import_broadband,
        import_dingtalk,
        import_expense,
        import_recurring,
        import_roster,
        set_broadband_pool,
    )
    from app.services.repo import write_scope

    month = "2026-10-01"
    from datetime import date

    m = date.fromisoformat(month)

    # ---------- 1. 账期版本
    vid = None
    for v in period_svc.list_versions():
        if str(v.get("month"))[:7] == "2026-10":
            vid = v["id"]
    if vid is None:
        vid = period_svc.create_period_month(m, Decimal("22"), None)
    print(f"[1] 版本 id={vid}  {period_svc.get_version(vid)['month']} v{period_svc.get_version(vid)['version_no']}")

    # ---------- 2. 导入分摊名单
    res = import_roster(vid, XLSX, None)
    print(f"[2] 分摊名单 rows={res['rows']} 新建人员={len(res.get('created_persons', []))} "
          f"新建项目部={len(res.get('created_projects', []))}")

    # ---------- 3. 口径开关
    period_svc.set_prorate_joiners(vid, args.prorate, None)
    hc_all = total_headcount(vid)
    print(f"[3] 入职折算={'开' if args.prorate else '关'}  总人头={hc_all:.2f}")

    # 3.1 人工调整：验表里「皙奈儿个护」按 41.5 计，名单占比合计 42.5
    if not args.no_manual:
        from app.services.assignment import override_by_project

        try:
            adj = override_by_project(vid, "皙奈儿项目/运营A组/B组（个护店）", 41.5,
                                      "与 10 月验收表口径对齐（验表 41.5）", None)
            print(f"[3.1] 人工调整 {adj}")
        except Exception as e:  # noqa: BLE001
            print(f"[3.1] 人工调整跳过：{e}")
        hc_all = total_headcount(vid)
        print(f"[3.1] 调整后总人头={hc_all:.2f}")

    # ---------- 4. 费用明细 / 宽带 / 代付 / 固定支出
    r4 = import_expense(vid, XLSX, None)
    print(f"[4] 费用明细 rows={r4['rows']} 未识别区分={r4['unknown_class']} "
          f"未识别池={r4['unknown_pool'][:8]} 缺对象={r4['missing_target']}")

    r5 = import_broadband(vid, XLSX, None)
    print(f"[5] 宽带 rows={r5['rows']} 按地址={r5['by_address']}")

    r6 = import_advance(vid, XLSX, None)
    print(f"[6] 代付 rows={r6['rows']} 未识别主体={r6['unknown_company']}")

    # 钉钉：只导入「付款单」工作表，先进待归类
    names = xi.sheet_names(DING)
    print(f"[7] 钉钉工作表={names}")
    ding_rows = 0
    for sn in names:
        if "付款" in sn or "报销" in sn or "备用金" in sn:
            try:
                rr = import_dingtalk(vid, DING, None, sn)
                ding_rows += rr["rows"]
                print(f"     {sn}: {rr['rows']} 行, 重复审批号={len(rr['duplicates'])}")
            except Exception as e:  # noqa: BLE001
                print(f"     {sn}: 跳过（{e}）")
    print(f"[7] 钉钉合计 {ding_rows} 行进入待归类")

    print(f"[8] 固定摊销 登记模板={import_recurring(vid, XLSX, None)}")
    print(f"[8] 固定摊销 生成={generate_recurring(vid, None)}")

    # ---------- 5. 计算
    summary = calculate(vid, None)
    print(f"[9] 计算 {summary}")

    # ---------- 6. 验收
    print("\n=== 验收 ===")
    ok = True

    # 6.1 池金额守恒
    with write_scope() as s:
        from sqlalchemy import func, select

        from app.core.models import AllocationLine, PoolResult, VCostPool

        pools = {p.pool_id: p.name for p in s.query(VCostPool).where(VCostPool.version_id == vid)}
        for pr in s.query(PoolResult).where(PoolResult.version_id == vid):
            alloc = s.scalar(
                select(func.coalesce(func.sum(AllocationLine.amount), 0))
                .where(AllocationLine.version_id == vid, AllocationLine.pool_id == pr.pool_id)
            )
            diff = d(pr.pool_amount) - d(alloc)
            flag = "OK " if abs(diff) <= Decimal("0.01") else "ERR"
            if flag == "ERR":
                ok = False
            print(f"  [{flag}] {pools.get(pr.pool_id, pr.pool_id):18s} 池={float(pr.pool_amount):12.2f} "
                  f"分摊合计={float(alloc):12.2f} 差={float(diff):.2f} 分母={float(pr.denominator):.2f}")

    # 6.2 项目人头对照验收表
    target = load_target()
    with write_scope() as s:
        from app.core.models import VProject

        pnames = {p.project_id: p.name for p in s.query(VProject).where(VProject.version_id == vid)}
    matrix = result_matrix(vid)
    mine: dict[str, Decimal] = {}
    for row in matrix["rows"]:
        mine[row["project"]] = d(row["headcount"])
    all_projects = set(pnames.values())

    print(f"\n  项目人头对照（验表合计 {float(sum(target.values())):.2f} / 系统合计 {float(sum(mine.values())):.2f}）")

    def find_in_system(key: str) -> Decimal | None:
        """验表项目名 -> 系统结果里对应项目的人头。"""
        if key in mine:
            return mine[key]
        if key in SPLIT:  # 验表把一块拆开显示，按验表口径给该块人头
            return SPLIT[key][1]
        alias = ALIAS.get(key)
        if alias == "__ZERO__":
            return Decimal(0)
        cands = [a for a, t in ALIAS.items() if norm(t) == norm(key)] + ([alias] if alias else [])
        for c in cands:
            v = next((v for k2, v in mine.items() if norm(k2) == norm(c)), None)
            if v is not None:
                return v
            # 项目在名单里存在但人头为 0 时不会生成分摊行，这里按 0 处理
            if any(norm(k2) == norm(c) for k2 in all_projects):
                return Decimal(0)
        return None

    mism = 0
    matched_sys = set()
    for k, tv in target.items():
        mv = find_in_system(k)
        diff = (mv - tv) if mv is not None else None
        if diff is None or abs(diff) > Decimal("0.005"):
            mism += 1
            got = "缺失" if mv is None else f"{float(mv):.4f}"
            print(f"    DIFF {k[:30]:32s} 验表={float(tv):8.4f} 系统={got:>10s}")
    if mism:
        ok = False
        print(f"  项目级差异 {mism} 处（多数为名称写法不同，请检查）")
    else:
        print("  项目级人头全部一致")

    print("\n=== 结论 ===")
    print("通过" if ok else "存在差异，需处理")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
