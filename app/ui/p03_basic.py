"""P03 基础数据：公司主体、品牌、项目部、人员、别名。"""
from __future__ import annotations

from nicegui import ui

from app.services import basic as svc
from app.ui.layout import MUTED, TEXT, Ctx, card, muted, require_edit, shell

TABS = [
    ("company", "公司主体"),
    ("brand", "品牌"),
    ("project", "项目部"),
    ("person", "人员"),
    ("alias", "别名匹配"),
]


def build(ctx: Ctx) -> None:
    user = ctx.user

    with card("基础数据", "基础表可随时修改；已存档版本使用当时快照，不受影响"):
        tabs = ui.tabs().props("dense dark align=left").style("background:transparent")
        with tabs:
            for key, label in TABS:
                ui.tab(key, label)
        panels = ui.tab_panels(tabs, value="company").classes("w-full").style("background:transparent")

        with panels:
            with ui.tab_panel("company"):
                _company_panel(ctx)
            with ui.tab_panel("brand"):
                _brand_panel(ctx)
            with ui.tab_panel("project"):
                _project_panel(ctx)
            with ui.tab_panel("person"):
                _person_panel(ctx)
            with ui.tab_panel("alias"):
                _alias_panel(ctx)


def _table(columns: list[dict], rows: list[dict]) -> ui.table:
    return ui.table(columns=columns, rows=rows, row_key="id", pagination=15).classes("w-full") \
        .props("flat dense dark separator=cell wrap-cells").style("font-size:12px")


def _btn_add(label: str, on_click) -> None:
    ui.button(label, on_click=on_click).props("unelevated dense")


# ------------------------------------------------------------ 公司主体
def _company_panel(ctx: Ctx) -> None:
    def refresh() -> None:
        ui.navigate.reload()

    def edit(row: dict | None = None) -> None:
        if not require_edit(ctx.user):
            return
        r = row or {}
        with ui.dialog() as d, ui.card().style("background:#171e26;min-width:380px"):
            ui.label("公司主体").style("font-size:15px;font-weight:600")
            name = ui.input("名称", value=r.get("name", "")).props("outlined dense dark").classes("w-full")
            prj_opts = {0: "不指定"} | {p[0]: p[1] for p in svc.projects(False)}
            offset = ui.select(prj_opts, value=r.get("offset_project_id") or 0,
                               label="代付默认抵扣项目部").props("outlined dense dark").classes("w-full")
            remark = ui.input("备注", value=r.get("remark") or "").props("outlined dense dark").classes("w-full")
            active = ui.switch("启用", value=bool(r.get("is_active", True))).props("dark")

            def save() -> None:
                try:
                    svc.save_company(name.value, int(offset.value) or None, remark.value,
                                     bool(active.value), ctx.user.id, r.get("id"))
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                d.close()
                refresh()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
        d.open()

    rows = [dict(id=c.id, name=c.name, offset_project_id=c.offset_project_id,
                 remark=c.remark or "", is_active=c.is_active)
            for c in _raw("company")]
    _btn_add("新增公司主体", lambda: edit())
    _table([
        {"name": "name", "label": "名称", "field": "name", "align": "left"},
        {"name": "remark", "label": "备注", "field": "remark", "align": "left"},
        {"name": "is_active", "label": "启用", "field": "is_active"},
        {"name": "id", "label": "", "field": "id"},
    ], rows)
    muted(f"共 {len(rows)} 个主体")


def _brand_panel(ctx: Ctx) -> None:
    def refresh() -> None:
        ui.navigate.reload()

    def edit(row: dict | None = None) -> None:
        if not require_edit(ctx.user):
            return
        r = row or {}
        with ui.dialog() as d, ui.card().style("background:#171e26;min-width:380px"):
            name = ui.input("品牌名称", value=r.get("name", "")).props("outlined dense dark").classes("w-full")
            remark = ui.input("备注", value=r.get("remark") or "").props("outlined dense dark").classes("w-full")
            active = ui.switch("启用", value=bool(r.get("is_active", True))).props("dark")

            def save() -> None:
                try:
                    svc.save_brand(name.value, remark.value, bool(active.value), ctx.user.id, r.get("id"))
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                d.close()
                refresh()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
        d.open()

    rows = [dict(id=b.id, name=b.name, remark=b.remark or "", is_active=b.is_active)
            for b in _raw("brand")]
    _btn_add("新增品牌", lambda: edit())
    _table([
        {"name": "name", "label": "品牌", "field": "name", "align": "left"},
        {"name": "remark", "label": "备注", "field": "remark", "align": "left"},
        {"name": "is_active", "label": "启用", "field": "is_active"},
    ], rows)
    muted(f"共 {len(rows)} 个品牌")


def _project_panel(ctx: Ctx) -> None:
    def refresh() -> None:
        ui.navigate.reload()

    def edit(row: dict | None = None) -> None:
        if not require_edit(ctx.user):
            return
        r = row or {}
        with ui.dialog() as d, ui.card().style("background:#171e26;min-width:420px"):
            name = ui.input("项目部名称", value=r.get("name", "")).props("outlined dense dark").classes("w-full")
            brand_opts = {0: "不指定"} | {b[0]: b[1] for b in svc.brands(False)}
            brand = ui.select(brand_opts, value=r.get("brand_id") or 0, label="所属品牌").props(
                "outlined dense dark").classes("w-full")
            prj_opts = {0: "无（顶级）"} | {p[0]: p[1] for p in svc.projects(False) if p[0] != r.get("id")}
            parent = ui.select(prj_opts, value=r.get("parent_id") or 0, label="上级项目部").props(
                "outlined dense dark").classes("w-full")
            order = ui.number("排序", value=r.get("sort_order") or 100).props(
                "outlined dense dark").classes("w-full")
            remark = ui.input("备注", value=r.get("remark") or "").props("outlined dense dark").classes("w-full")
            active = ui.switch("启用", value=bool(r.get("is_active", True))).props("dark")

            def save() -> None:
                try:
                    svc.save_project(name.value, int(parent.value) or None, int(brand.value) or None,
                                     r.get("company_id"), int(order.value or 100), remark.value,
                                     bool(active.value), ctx.user.id, r.get("id"))
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                d.close()
                refresh()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
        d.open()

    rows = [dict(id=p.id, name=p.name, brand_id=p.brand_id, parent_id=p.parent_id,
                 sort_order=p.sort_order, remark=p.remark or "", is_active=p.is_active)
            for p in _raw("project")]
    brand_name = {b[0]: b[1] for b in svc.brands(False)}
    for r in rows:
        r["brand"] = brand_name.get(r["brand_id"], "")
    _btn_add("新增项目部", lambda: edit())
    _table([
        {"name": "name", "label": "项目部", "field": "name", "align": "left", "sortable": True},
        {"name": "brand", "label": "品牌", "field": "brand", "align": "left"},
        {"name": "sort_order", "label": "排序", "field": "sort_order"},
        {"name": "is_active", "label": "启用", "field": "is_active"},
    ], rows)
    muted(f"共 {len(rows)} 个项目部")


def _person_panel(ctx: Ctx) -> None:
    def refresh() -> None:
        ui.navigate.reload()

    def edit(row: dict | None = None) -> None:
        if not require_edit(ctx.user):
            return
        r = row or {}
        with ui.dialog() as d, ui.card().style("background:#171e26;min-width:400px"):
            name = ui.input("姓名", value=r.get("name", "")).props("outlined dense dark").classes("w-full")
            comp_opts = {0: "不指定"} | {c[0]: c[1] for c in svc.companies(False)}
            comp = ui.select(comp_opts, value=r.get("default_company_id") or 0,
                             label="默认公司主体").props("outlined dense dark").classes("w-full")
            remark = ui.input("备注", value=r.get("remark") or "").props("outlined dense dark").classes("w-full")
            active = ui.switch("在职", value=bool(r.get("is_active", True))).props("dark")

            def save() -> None:
                try:
                    svc.save_person(name.value, int(comp.value) or None, remark.value,
                                    bool(active.value), ctx.user.id, r.get("id"))
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                d.close()
                refresh()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
        d.open()

    rows = [dict(id=p.id, name=p.name, default_company_id=p.default_company_id,
                 remark=p.remark or "", is_active=p.is_active)
            for p in _raw("person")]
    comp_name = {c[0]: c[1] for c in svc.companies(False)}
    for r in rows:
        r["company"] = comp_name.get(r["default_company_id"], "")
    with ui.row().classes("items-center gap-3"):
        search = ui.input(placeholder="搜索姓名").props("outlined dense dark clearable").style("width:220px")
        _btn_add("新增人员", lambda: edit())
    tb = _table([
        {"name": "name", "label": "姓名", "field": "name", "align": "left", "sortable": True},
        {"name": "company", "label": "公司主体", "field": "company", "align": "left"},
        {"name": "remark", "label": "备注", "field": "remark", "align": "left"},
        {"name": "is_active", "label": "在职", "field": "is_active"},
        {"name": "id", "label": "", "field": "id"},
    ], rows)
    tb.add_slot("body-cell-id", """
        <q-td :props="props">
          <q-btn dense flat size="sm" label="编辑" @click="$parent.$emit('edit', props.row)" />
        </q-td>""")
    tb.on("edit", lambda e: edit(e.args))
    search.bind_value_to(tb, "filter")


def _alias_panel(ctx: Ctx) -> None:
    def refresh() -> None:
        ui.navigate.reload()

    def edit() -> None:
        if not require_edit(ctx.user):
            return
        targets = {"company": svc.companies(False), "brand": svc.brands(False),
                   "project": svc.projects(False), "person": svc.persons(False),
                   "cost_pool": [(p["id"], p["name"]) for p in svc.cost_pools()]}
        label = {"company": "公司主体", "brand": "品牌", "project": "项目部",
                 "person": "人员", "cost_pool": "费用池"}
        with ui.dialog() as d, ui.card().style("background:#171e26;min-width:420px"):
            alias = ui.input("别名（Excel 里的写法）").props("outlined dense dark").classes("w-full")
            ttype = ui.select({k: label[k] for k in targets}, value="company", label="指向类型") \
                .props("outlined dense dark").classes("w-full")
            tsel = ui.select({}, label="指向对象").props("outlined dense dark").classes("w-full")

            def on_type(e) -> None:
                tsel.options = {i: n for i, n in targets[e.value]}
                tsel.update()

            ttype.on_value_change(on_type)
            on_type(type("E", (), {"value": "company"})())

            def save() -> None:
                try:
                    svc.save_alias(alias.value, ttype.value, int(tsel.value), ctx.user.id)
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                d.close()
                refresh()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("取消", on_click=d.close).props("flat")
                ui.button("保存", on_click=save).props("unelevated")
        d.open()

    rows = _alias_rows()
    _btn_add("新增别名", edit)
    _table([
        {"name": "alias", "label": "别名", "field": "alias", "align": "left"},
        {"name": "type", "label": "类型", "field": "type"},
        {"name": "target", "label": "指向", "field": "target", "align": "left"},
    ], rows)


def _alias_rows() -> list[dict]:
    from app.core.db import session_scope
    from app.core.models import Alias

    with session_scope() as s:
        out = []
        for a in s.query(Alias).order_by(Alias.alias):
            if a.company_id:
                t, tid = "company", a.company_id
            elif a.brand_id:
                t, tid = "brand", a.brand_id
            elif a.project_id:
                t, tid = "project", a.project_id
            elif a.person_id:
                t, tid = "person", a.person_id
            else:
                t, tid = "cost_pool", a.cost_pool_id
            out.append({"id": a.id, "alias": a.alias, "type": t, "target": _name_of(t, tid)})
        return out


def _name_of(t: str, tid: int) -> str:
    from app.core import models as m
    from app.core.db import session_scope

    cls = {"company": m.Company, "brand": m.Brand, "project": m.Project,
           "person": m.Person, "cost_pool": m.CostPool}[t]
    with session_scope() as s:
        o = s.get(cls, tid)
        return o.name if o else str(tid)


def _raw(kind: str):
    from app.core import models as m
    from app.core.db import session_scope

    with session_scope() as s:
        if kind == "company":
            return s.query(m.Company).order_by(m.Company.name).all()
        if kind == "brand":
            return s.query(m.Brand).order_by(m.Brand.name).all()
        if kind == "project":
            return s.query(m.Project).order_by(m.Project.sort_order, m.Project.name).all()
        return s.query(m.Person).order_by(m.Person.name).limit(2000).all()
