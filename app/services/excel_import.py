"""Excel 解析：把用户现有的几张表读成结构化数据。

支持的模板（template_type）：
- roster        分摊名单（横向分块：每个项目部 4~5 列一块）
- expense       费用明细（付款日期/金额/事项/取数源/费用区分/是否分摊/类别）
- broadband     宽带账单（按人分组合并单元格）
- advance       代付账单（代付主体 + 收费项目 + 金额）
- recurring     每月固定支出（时间/摘要/每月金额）
- dingtalk      钉钉流水（报销单/付款单/备用金，自动找表头）
- result_check  办公场地分摊明细（用于验收对账，只读比对）

设计原则：解析器只做「文本 → 结构化」，不碰数据库。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import openpyxl


# ------------------------------------------------------------ 通用工具
def _s(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).replace("\u00a0", " ").strip()


def _num(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v))
    txt = str(v).replace(",", "").replace("￥", "").replace("¥", "").strip()
    if not txt:
        return None
    try:
        return Decimal(txt)
    except InvalidOperation:
        return None


_DATE_PAT = re.compile(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})")


def _date(v: Any) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    m = _DATE_PAT.search(str(v))
    if m:
        y, mo, d = (int(x) for x in m.groups())
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    return None


def _sheet(wb, *names: str):
    """按名称模糊匹配工作表。"""
    for want in names:
        for ws in wb.worksheets:
            if want in ws.title:
                return ws
    return None


def sheet_names(path: str | Path) -> list[str]:
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    names = [ws.title for ws in wb.worksheets]
    wb.close()
    return names


# ------------------------------------------------------------ 分摊名单
@dataclass
class RosterBlock:
    title: str
    col_start: int
    col_end: int


@dataclass
class RosterRow:
    person_name: str
    project_name: str
    company_name: str
    share_num: int = 1
    share_den: int = 1
    change_type: str = "full"
    attendance_days: Decimal | None = None
    remark: str = ""
    block: str = ""
    row_no: int = 0


def _parse_share(text: str, ratio: float | None) -> tuple[int, int]:
    """把「33.33%」或小数换算成分数。优先用分数形式识别。"""
    if ratio is None:
        return 1, 1
    d = Decimal(str(ratio))
    if d <= 0:
        return 0, 1
    if d >= 1:
        return int(d) if d == int(d) else 1, 1
    # 常见分母
    for den in (2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 16, 20, 24, 30, 100):
        num = d * den
        if abs(num - round(num)) < Decimal("0.005"):
            return int(round(num)), den
    return int(round(d * 100)), 100


_CHANGE_PAT = re.compile(r"(\d{1,2})[.月](\d{1,2})?\s*入职")
_ATT_PAT = re.compile(r"(?:实际)?出勤\s*(\d+(?:\.\d+)?)\s*天")
_LEAVE_PAT = re.compile(r"(\d{1,2})[.月](\d{1,2})?\s*离职")
_TRANSFER_PAT = re.compile(r"(\d{1,2})[.月](\d{1,2})?\s*(?:转|调)")
# 表尾汇总行 / 说明行，不能当成人名
_NON_PERSON = ("合计", "小计", "总计", "备注", "说明", "分摊人数", "总人数")


def _is_non_person(name: str) -> bool:
    return any(k in name for k in _NON_PERSON)


# 表头里的分组标签，占的是「组名」列而不是姓名列
_GROUP_LABELS = ("A组", "B组", "C组", "D组", "子项目", "项目部", "分组", "小组")
# 表头里的列名（不是人名）
_COL_HEADERS = ("姓名", "说明", "占比", "公司主体", "备注", "分摊比例", "公司")


def _is_group_label(text: str) -> bool:
    t = text.strip()
    return t in _GROUP_LABELS or bool(re.fullmatch(r"[A-Za-zＡ-Ｚ]组", t))


def parse_roster(path: str | Path, sheet: str | None = None) -> tuple[str, list[RosterRow]]:
    """解析分摊名单。

    表格是横向排布的多个分块，第 1 行是各分块的标题（如「LAVY项目\\n天猫部」）。
    每个分块内部结构有两种：
        A) 姓名 / 说明 / 占比 / 公司主体        —— 4 列
        B) 组名 / 姓名 / 说明 / 占比 / 公司主体  —— 5 列，组名列是 A组/B组/子项目
    因此先用前几行数据判断是否存在组名列，再定位姓名与占比列。
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else _sheet(wb, "分摊名单", "名单")
    if ws is None:
        raise ValueError("未找到「分摊名单」工作表")

    headers: list[RosterBlock] = []
    for c in range(1, ws.max_column + 1):
        v = ws.cell(1, c).value
        if v is not None and _s(v):
            headers.append(RosterBlock(_s(v).replace("\n", "/"), c, ws.max_column))
    for i in range(len(headers) - 1):
        headers[i].col_end = headers[i + 1].col_start - 1

    out: list[RosterRow] = []
    for blk in headers:
        width = blk.col_end - blk.col_start + 1
        if width < 2:
            continue
        # 判断首列是否被组名占用：看前 6 行数据里有多少是分组标签
        probe = [_s(ws.cell(r, blk.col_start).value) for r in range(2, min(ws.max_row, 8) + 1)]
        probe_nonempty = [t for t in probe if t]
        has_group_col = bool(probe_nonempty) and sum(_is_group_label(t) for t in probe_nonempty) * 2 >= len(probe_nonempty)
        name_col = blk.col_start + (1 if has_group_col else 0)

        for r in range(2, ws.max_row + 1):
            # 姓名只从「姓名列」取：避免把组名当作人名，也避免把邻块的姓名串进来
            name = _s(ws.cell(r, name_col).value)
            if not name or name in _COL_HEADERS or _is_non_person(name) or _is_group_label(name):
                continue
            if _num(name) is not None:
                continue

            # 姓名右侧依次是：说明 / 占比 / 公司主体
            remark, ratio, company = "", None, ""
            cells = [_s(ws.cell(r, c).value) for c in range(name_col + 1, blk.col_end + 1)]
            ratio_idx = -1
            for i, t in enumerate(cells):
                n = _num(ws.cell(r, name_col + 1 + i).value)
                if n is not None:
                    ratio, ratio_idx = float(n), i
                    break
            if ratio_idx < 0:
                continue  # 没有占比：空行 / 备注行
            remark = cells[0] if ratio_idx > 0 else ""
            for i in range(ratio_idx + 1, len(cells)):
                if cells[i] and _num(cells[i]) is None and not _is_non_person(cells[i]):
                    company = cells[i]
                    break

            num, den = _parse_share(remark, ratio)
            ct = "full"
            att = None
            has_join = bool(_CHANGE_PAT.search(remark))
            has_leave = bool(_LEAVE_PAT.search(remark))
            has_transfer = bool(_TRANSFER_PAT.search(remark))
            if has_transfer and not (has_join or has_leave):
                # 月中调岗：本月只在本项目部出勤一段，"各出勤12天" 表示分段天数
                ct = "transfer"
            elif has_join and has_leave:
                ct = "join_leave"
            elif has_join:
                ct = "join"
            elif has_leave:
                ct = "leave"
            m = _ATT_PAT.search(remark)
            if m:
                att = Decimal(m.group(1))
            elif ct != "full":
                # 只写了离职/入职日期但没有出勤天数（如「10.31离职，全勤」）：视为整月
                att = None
                ct = "full"
            out.append(
                RosterRow(
                    person_name=name,
                    project_name=blk.title,
                    company_name=company,
                    share_num=num,
                    share_den=den,
                    change_type=ct,
                    attendance_days=att,
                    remark=remark,
                    block=blk.title,
                    row_no=r,
                )
            )
    wb.close()
    return "分摊名单", out


# ------------------------------------------------------------ 费用明细
@dataclass
class ExpenseRow:
    paid_date: date | None
    paid_amount: Decimal | None
    share_amount: Decimal | None
    description: str
    source: str
    class_name: str
    allocate_flag: str
    category: str
    row_no: int


_SOURCE_MAP = {"公账": "public_account", "人事备用金": "petty_cash", "钉钉": "dingtalk",
               "固定支出": "recurring", "代付": "payable", "手工": "manual"}


def parse_expense(path: str | Path, sheet: str | None = None) -> list[ExpenseRow]:
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else _sheet(wb, "费用明细")
    if ws is None:
        raise ValueError("未找到「费用明细」工作表")
    # 找表头行
    hdr = 1
    for r in range(1, 8):
        if _s(ws.cell(r, 1).value).startswith("付款日期") or "款项对应事项" in _s(ws.cell(r, 4).value):
            hdr = r
            break
    cols = {_s(ws.cell(hdr, c).value): c for c in range(1, ws.max_column + 1)}

    def col(*names: str) -> int | None:
        for n in names:
            for k, c in cols.items():
                if n in k:
                    return c
        return None

    c_date = col("付款日期")
    c_paid = col("付款金额")
    c_share = col("分摊金额")
    c_desc = col("款项对应事项", "事项")
    c_src = col("取数源")
    c_class = col("费用区分")
    c_flag = col("是否分摊")
    c_cat = col("费用分摊类别", "类别")

    out: list[ExpenseRow] = []
    for r in range(hdr + 1, ws.max_row + 1):
        desc = _s(ws.cell(r, c_desc).value) if c_desc else ""
        cls = _s(ws.cell(r, c_class).value) if c_class else ""
        paid = _num(ws.cell(r, c_paid).value) if c_paid else None
        share = _num(ws.cell(r, c_share).value) if c_share else None
        if not desc and paid is None and share is None:
            continue
        # 表尾统计区（右侧有透视图）跳过
        if not cls and share is None and paid is None:
            continue
        out.append(
            ExpenseRow(
                paid_date=_date(ws.cell(r, c_date).value) if c_date else None,
                paid_amount=paid,
                share_amount=share if share is not None else paid,
                description=desc,
                source=_SOURCE_MAP.get(_s(ws.cell(r, c_src).value) if c_src else "", "manual"),
                class_name=cls,
                allocate_flag=_s(ws.cell(r, c_flag).value) if c_flag else "",
                category=_s(ws.cell(r, c_cat).value) if c_cat else "",
                row_no=r,
            )
        )
    wb.close()
    return out


# ------------------------------------------------------------ 宽带账单
@dataclass
class BroadbandRow:
    owner_name: str
    main_card: str
    amount: Decimal
    category: str
    address: str
    row_no: int


def parse_broadband(path: str | Path, sheet: str | None = None,
                    default_address: str = "云璟汇") -> list[BroadbandRow]:
    """宽带账单。

    结构：姓名 / 宽带关联主卡 / 本月费用 / 宽带分类 / 宽带安装地址。
    姓名与地址都是合并单元格，只有块首有值，向下继承。
    表尾有「电信账单合计」之类的汇总行，遇到即停止。
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else _sheet(wb, "宽带账单", "宽带")
    if ws is None:
        raise ValueError("未找到「宽带账单」工作表")
    hdr = 1
    for r in range(1, 10):
        if "姓名" in _s(ws.cell(r, 2).value) or "姓名" in _s(ws.cell(r, 1).value):
            hdr = r
            break
    start_col = 2 if "姓名" in _s(ws.cell(hdr, 2).value) else 1
    c_name, c_card, c_amt, c_cat, c_addr = start_col, start_col + 1, start_col + 2, start_col + 3, start_col + 4

    # 合并单元格：把左上角的值铺到整个区域，块首才看得到地址/姓名
    filled: dict[tuple[int, int], Any] = {}
    for mr in ws.merged_cells.ranges:
        top = ws.cell(mr.min_row, mr.min_col).value
        for rr in range(mr.min_row, mr.max_row + 1):
            for cc in range(mr.min_col, mr.max_col + 1):
                filled[(rr, cc)] = top

    def cell(r: int, c: int):
        v = ws.cell(r, c).value
        return filled.get((r, c)) if v is None else v

    out: list[BroadbandRow] = []
    cur_name, cur_addr = "", default_address
    for r in range(hdr + 1, ws.max_row + 1):
        name = _s(cell(r, c_name))
        addr = _s(cell(r, c_addr)) if c_addr <= ws.max_column else ""
        row_txt = "".join(_s(cell(r, c)) for c in range(start_col, min(ws.max_column, start_col + 5) + 1))
        if "合计" in row_txt or "账单" in name:
            break
        # 表尾说明行形如 "10月宽带4000+1200+1782.1=6982.1"
        amt = _num(cell(r, c_amt))
        if amt is None:
            if row_txt.strip():
                continue
            continue
        if name:
            cur_name = re.sub(r"【.*?】", "", name).replace("\n", "").strip()
        if addr and "合计" not in addr and len(addr) < 20:
            cur_addr = addr
        if not cur_name:
            continue
        card = _s(cell(r, c_card))
        cat = _s(cell(r, c_cat))
        out.append(BroadbandRow(cur_name, card if card not in ("/", "None") else "", amt, cat, cur_addr, r))
    wb.close()
    return out


# ------------------------------------------------------------ 代付账单
@dataclass
class AdvanceRow:
    company_name: str
    description: str
    amount: Decimal
    remark: str
    row_no: int


def parse_advance(path: str | Path, sheet: str | None = None) -> list[AdvanceRow]:
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else _sheet(wb, "应付账单", "代付")
    if ws is None:
        raise ValueError("未找到「乾宇收款应付账单」工作表")
    hdr = 1
    for r in range(1, 8):
        if "代付主体" in "".join(_s(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)):
            hdr = r
            break
    cols = {_s(ws.cell(hdr, c).value): c for c in range(1, ws.max_column + 1)}
    c_co = cols.get("代付主体", 2)
    c_desc = cols.get("收费项目明细", 3)
    c_amt = cols.get("总支出金额", 4)
    c_rem = cols.get("备注", 5)

    out: list[AdvanceRow] = []
    cur_co = ""
    for r in range(hdr + 1, ws.max_row + 1):
        co = _s(ws.cell(r, c_co).value)
        desc = _s(ws.cell(r, c_desc).value)
        amt = _num(ws.cell(r, c_amt).value)
        if co and "总金额" not in co:
            cur_co = co
        if "总金额" in _s(ws.cell(r, 1).value) or "总金额" in co:
            break
        if amt is None or not desc:
            continue
        out.append(AdvanceRow(cur_co, desc, amt, _s(ws.cell(r, c_rem).value), r))
    wb.close()
    return out


# ------------------------------------------------------------ 每月固定支出
@dataclass
class RecurringRow:
    start_date: date | None
    summary: str
    monthly_amount: Decimal
    remark: str
    row_no: int


def parse_recurring(path: str | Path, sheet: str | None = None) -> list[RecurringRow]:
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else _sheet(wb, "固定支出")
    if ws is None:
        raise ValueError("未找到「每月固定支出」工作表")
    hdr = 1
    for r in range(1, 8):
        vals = [_s(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
        # 表头行要同时有“摘要”和“每月扣减金额”，避免把含“摘要”二字的数据行当成表头
        if any("摘要" == v for v in vals) and any("每月扣减金额" in v for v in vals):
            hdr = r
            break
    cols = {_s(ws.cell(hdr, c).value): c for c in range(1, ws.max_column + 1)}
    c_date = cols.get("时间")
    c_sum = cols.get("摘要")
    c_amt = cols.get("每月扣减金额")
    c_rem = cols.get("备注")
    out: list[RecurringRow] = []
    for r in range(hdr + 1, ws.max_row + 1):
        summary = _s(ws.cell(r, c_sum).value) if c_sum else ""
        # 只跳过表尾「合计金额」这类汇总行，摘要里出现“合计”二字是正常业务描述
        if not summary or summary.startswith("合计") or "合计金额" in summary:
            continue
        amt = _num(ws.cell(r, c_amt).value) if c_amt else None
        if amt is None:
            continue
        out.append(RecurringRow(
            _date(ws.cell(r, c_date).value) if c_date else None,
            summary, amt, _s(ws.cell(r, c_rem).value) if c_rem else "", r,
        ))
    wb.close()
    return out


# ------------------------------------------------------------ 钉钉流水
@dataclass
class DingtalkRow:
    approval_no: str
    doc_date: date | None
    project_text: str
    description: str
    amount: Decimal | None
    approval_result: str
    creator: str
    department: str
    data: dict
    row_no: int


_SENSITIVE_KEYS = ("收款账户", "收款人", "账号", "银行", "身份证", "手机", "电话")


def parse_dingtalk(path: str | Path, sheet: str) -> list[DingtalkRow]:
    """钉钉导出的表头通常在第 1 行，付款单还有第 2 行合并子表头。"""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet]
    hdr = 1
    for r in range(1, 6):
        txt = "".join(_s(ws.cell(r, c).value) for c in range(1, min(ws.max_column, 10) + 1))
        if "审批编号" in "".join(_s(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)):
            hdr = r
            break
    # 判断是否有第二行子表头
    sub_hdr = None
    nxt = [_s(ws.cell(hdr + 1, c).value) for c in range(1, ws.max_column + 1)]
    if any(x in ("付款金额（元）", "合同名称", "付款账户") for x in nxt):
        sub_hdr = hdr + 1

    headers: dict[int, str] = {}
    for c in range(1, ws.max_column + 1):
        main = _s(ws.cell(hdr, c).value)
        sub = _s(ws.cell(sub_hdr, c).value) if sub_hdr else ""
        headers[c] = sub or main
    start = (sub_hdr or hdr) + 1

    def find(*names: str) -> int | None:
        for n in names:
            for c, h in headers.items():
                if h == n or (n in h and len(n) > 1):
                    return c
        return None

    c_no = find("审批编号")
    c_dt = find("日期", "申请日期")
    c_prj = find("所属项目", "项目")
    c_desc = find("说明", "事由", "申请事由")
    c_amt = find("付款总额（元）", "付款金额（元）", "金额（元）", "付款总额")
    c_res = find("审批结果")
    c_creator = find("创建人")
    c_dept = find("创建人部门")

    out: list[DingtalkRow] = []
    for r in range(start, ws.max_row + 1):
        no = _s(ws.cell(r, c_no).value) if c_no else ""
        amt = _num(ws.cell(r, c_amt).value) if c_amt else None
        desc = _s(ws.cell(r, c_desc).value) if c_desc else ""
        if not no and amt is None:
            continue
        raw = {}
        for c, h in headers.items():
            if not h or any(k in h for k in _SENSITIVE_KEYS):
                continue
            v = ws.cell(r, c).value
            if v is None or _s(v) == "":
                continue
            raw[h] = _s(v) if not isinstance(v, (int, float)) else v
        out.append(
            DingtalkRow(
                approval_no=no,
                doc_date=_date(ws.cell(r, c_dt).value) if c_dt else None,
                project_text=_s(ws.cell(r, c_prj).value) if c_prj else "",
                description=desc,
                amount=amt,
                approval_result=_s(ws.cell(r, c_res).value) if c_res else "",
                creator=_s(ws.cell(r, c_creator).value) if c_creator else "",
                department=_s(ws.cell(r, c_dept).value) if c_dept else "",
                data=raw,
                row_no=r,
            )
        )
    wb.close()
    return out


# ------------------------------------------------------------ 分摊结果（验收对账）
@dataclass
class ResultProjectRow:
    project_name: str
    headcount: Decimal
    amounts: dict[str, Decimal]   # 费用池名称 -> 金额


def parse_result_matrix(path: str | Path, sheet: str | None = None) -> tuple[list[str], list[ResultProjectRow], dict[str, Decimal]]:
    """读取「办公场地分摊明细」，返回 (费用池名列表, 各项目行, 表头总支出)。"""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet else _sheet(wb, "分摊明细")
    if ws is None:
        raise ValueError("未找到「办公场地分摊明细」工作表")
    pools: list[str] = []
    pool_col: dict[int, str] = {}
    for c in range(3, ws.max_column + 1):
        v = _s(ws.cell(2, c).value)
        if v and v not in ("费用金额汇总",):
            pools.append(v)
            pool_col[c] = v
    header_total: dict[str, Decimal] = {}
    for c, name in pool_col.items():
        n = _num(ws.cell(3, c).value)
        if n is not None:
            header_total[name] = n

    rows: list[ResultProjectRow] = []
    for r in range(2, ws.max_row + 1):
        if _s(ws.cell(r + 1, 2).value) == "总人数":
            name = _s(ws.cell(r, 2).value).replace("\n", "/")
            hc = _num(ws.cell(r + 1, 3).value) or Decimal(0)
            amounts = {}
            for c, pname in pool_col.items():
                n = _num(ws.cell(r, c).value)
                if n is not None:
                    amounts[pname] = n
            if name and name not in ("总支出金额",):
                rows.append(ResultProjectRow(name, hc, amounts))
    wb.close()
    return pools, rows, header_total
