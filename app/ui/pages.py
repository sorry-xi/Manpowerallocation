"""页面注册表：全部 18 个页面的菜单定义集中在这里，避免各模块 import 循环。"""
from __future__ import annotations

from app.ui.layout import Page, register


def _lazy(module: str, attr: str = "build"):
    def builder(ctx):
        mod = __import__(f"app.ui.{module}", fromlist=[attr])
        getattr(mod, attr)(ctx)

    return builder


PAGE_DEFS = [
    ("p02", "账期与版本", "calendar_month", "基础", "p02_period", False),
    ("p03", "基础数据", "dataset", "基础", "p03_basic", False),
    ("p04", "规则设置", "tune", "基础", "p04_rules", True),
    ("p05", "人员分配", "groups", "导入与名单", "p05_assignment", True),
    ("p06", "名单汇总", "summarize", "导入与名单", "p06_summary", True),
    ("p07", "导入中心", "upload_file", "导入与名单", "p07_import", True),
    ("p08", "待归类", "inbox", "费用", "p08_pending", True),
    ("p09", "费用明细", "receipt_long", "费用", "p09_expense", True),
    ("p10", "代付账单", "payments", "费用", "p10_advance", True),
    ("p11", "宽带账单", "wifi", "费用", "p11_broadband", True),
    ("p12", "计算前检查", "fact_check", "计算与结果", "p12_check", True),
    ("p13", "场地分摊明细", "grid_on", "计算与结果", "p13_matrix", True),
    ("p14", "项目部结算", "account_balance", "计算与结果", "p14_settlement", True),
    ("p15", "个人费用汇总", "person", "计算与结果", "p15_person", True),
    ("p16", "存档与版本", "inventory_2", "系统", "p16_archive", True),
    ("p17", "用户与日志", "manage_accounts", "系统", "p17_users", False),
    ("p18", "备份与恢复", "backup", "系统", "p18_backup", False),
]


def load() -> list[Page]:
    register_list: list[Page] = []
    for key, title, icon, group, module, needs_version in PAGE_DEFS:
        p = Page(key, title, icon, group, _lazy(module), needs_version)
        register_list.append(p)
    return register_list
