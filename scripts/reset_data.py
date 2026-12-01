"""清空业务数据，保留表结构与种子字典（费用区分 / 费用池 / 别名）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TABLES = [
    "audit_log", "charge_summary", "settlement", "allocation_line", "pool_result",
    "attachment", "broadband_line", "advance_payment", "expense_target", "expense_item",
    "raw_row", "import_batch", "assignment", "v_pool_exclusion", "v_cost_pool",
    "v_expense_class", "v_person", "v_project", "v_brand", "v_company",
    "period_version", "period", "app_user", "recurring_template",
    "alias_keep",
]


def main() -> None:
    from app.core import pg_runtime as pg

    pg.start()
    stmts = ["BEGIN;"]
    for t in TABLES:
        if t == "alias_keep":
            continue
        stmts.append(f'DELETE FROM {t};')
    # 基础数据也清掉（除种子字典外全部重建）
    for t in ("project", "brand", "company", "person"):
        stmts.append(f'DELETE FROM {t} CASCADE;')
    stmts.append("COMMIT;")
    sql = "\n".join(stmts)
    pg.psql_cmd(sql)
    print("cleared:", pg.psql_cmd(
        "select (select count(*) from person) || '/' || (select count(*) from project) || "
        "'/' || (select count(*) from period) || '/' || (select count(*) from cost_pool)",
        db="allocation"))


if __name__ == "__main__":
    main()
