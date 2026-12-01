"""P11 宽带账单：按地址核对宽带费用，指定归入哪个费用池，上传缴费凭证。"""
from __future__ import annotations

from nicegui import ui
from sqlalchemy import select

from app.core.models import BroadbandLine, VCostPool
from app.services import expense as esvc
from app.services import importer as imp
from app.services.repo import audit, write_scope
from app.ui.layout import (
    MUTED,
    OK,
    TEXT,
    WARN,
    Ctx,
    card,
    money,
    muted,
    require_edit,
    stat,
)


def build(ctx: Ctx) -> None:
    vid = ctx.version_id
    summary = imp.broadband_summary(vid)
    total = sum(r["amount"] for r in summary)

    with ui.row().classes("gap-3"):
        stat("地址数", f"{len(summary)}")
        stat("账单合计", money(total), TEXT)
        stat("未指定池", f"{sum(1 for r in summary if not r['pool_id'])}",
             WARN if any(not r["pool_id"] for r in summary) else OK)

    _import_card(ctx, vid)
    _address_card(ctx, vid, summary)
    _attachment_card(ctx, vid)

def _import_card(ctx: Ctx, vid: int) -> None:
    with card("导入宽带账单", "按地址自动合计；同一文件重复导入会被拦截"):
        with ui.row().classes("items-center gap-3"):
            path = ui.input("Excel 路径").props("outlined dense dark").style("min-width:460px")
            sheet = ui.input("工作表（留空自动识别）").props("outlined dense dark").style("width:200px")
            addr = ui.input("默认地址", value="云璟汇").props("outlined dense dark").style("width:140px")

            def do_import() -> None:
                if not require_edit(ctx.user):
                    return
                from pathlib import Path

                p = Path(path.value or "")
                if not p.exists():
                    ui.notify("文件不存在", type="warning")
                    return
                try:
                    r = imp.import_broadband(vid, p, ctx.user.id, sheet.value or None,
                                             default_address=addr.value or "云璟汇")
                except Exception as e:  # noqa: BLE001
                    ui.notify(str(e), type="negative")
                    return
                ui.notify(f"导入 {r['rows']} 行：{r['by_address']}", type="positive")
                ui.navigate.reload()

            ui.button("导入", on_click=do_import).props("unelevated")
        muted("宽带账单本身只做「按地址核对」。真正进池的金额以「费用明细」里的宽带行为准，"
              "这里可在费用明细缺失时兜底。")


def _address_card(ctx: Ctx, vid: int, summary: list[dict]) -> None:
    with write_scope() as s:
        pools = {p.pool_id: p.name for p in s.query(VCostPool).where(VCostPool.version_id == vid)}

    with card("按地址汇总", "为每个地址指定归入的费用池；上传缴费截图后可在下方凭证区查看"):
        for r in summary:
            with ui.row().classes("w-full items-center gap-3").style(
                    f"border-bottom:1px solid #2a3644;padding:8px 0"):
                ui.label(r["address"]).style(f"color:{TEXT};font-size:13px;width:140px")
                ui.label(f"{r['lines']} 条").style(f"color:{MUTED};font-size:12px;width:70px")
                ui.label(money(r["amount"])).style(f"color:{TEXT};font-size:13px;width:110px")

                sel = ui.select(pools, value=r["pool_id"], label="归入费用池").props(
                    "outlined dense dark clearable").style("width:220px")
                if ctx.user and ctx.user.can_edit:
                    def commit(v, address=r["address"]) -> None:
                        try:
                            imp.set_broadband_pool(vid, address, v, ctx.user.id)
                            ui.notify(f"{address} → {pools.get(v, '未指定')}", type="positive")
                        except Exception as e:  # noqa: BLE001
                            ui.notify(str(e), type="negative")
                    sel.on_value_change(lambda e, fn=commit: fn(e.value))
                ui.space()
                if ctx.user and ctx.user.can_edit:
                    ui.button("传凭证", on_click=lambda a=r["address"]: _upload_dialog(ctx, vid, a)) \
                        .props("flat dense size=sm")


def _upload_dialog(ctx: Ctx, vid: int, address: str) -> None:
    if not require_edit(ctx.user):
        return
    with ui.dialog() as d, ui.card().style("background:#171e26;min-width:440px"):
        ui.label(f"上传宽带缴费凭证 · {address}").style(
            f"color:{TEXT};font-size:14px;font-weight:600")

        async def on_upload(e) -> None:
            content = await e.file.read()
            _save(vid, address, e.file.name, content, ctx.user.id)
            ui.notify("已上传", type="positive")
            d.close()
            ui.navigate.reload()

        ui.upload(on_upload=on_upload, auto_upload=True, multiple=True,
                  max_file_size=30 * 1024 * 1024).props(
            'flat dense label="选择图片或 PDF"').classes("w-full")
        with ui.row().classes("w-full justify-end"):
            ui.button("关闭", on_click=d.close).props("flat")
    d.open()


def _save(vid: int, address: str, file_name: str, content: bytes, user_id: int | None) -> None:
    import hashlib

    from app.core.config import UPLOAD_DIR
    from app.core.models import Attachment

    sha = hashlib.sha256(content).hexdigest()
    d = UPLOAD_DIR / str(vid) / "broadband" / address
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"{sha[:12]}_{file_name}"
    if not dest.exists():
        dest.write_bytes(content)
    # 宽带凭证不挂具体明细，用 broadband_address 关联
    with write_scope() as s:
        s.add(Attachment(
            version_id=vid, broadband_address=address, file_name=file_name,
            file_sha256=sha, stored_path=str(dest), size_bytes=len(content),
            uploaded_by=user_id,
        ))
    audit(vid, "upload_broadband_attachment", "attachment", None,
          {"address": address, "file": file_name}, user_id)


def _attachment_card(ctx: Ctx, vid: int) -> None:
    from app.core.models import Attachment

    with write_scope() as s:
        rows = s.scalars(select(Attachment).where(
            Attachment.version_id == vid, Attachment.broadband_address.is_not(None))
            .order_by(Attachment.uploaded_at.desc())).all()
        files = [{"id": a.id, "address": a.broadband_address, "file_name": a.file_name,
                  "size": a.size_bytes, "path": a.stored_path} for a in rows]

    with card("宽带凭证", "按地址归档，存档时随版本一起固化"):
        if not files:
            muted("暂无凭证")
        for f in files:
            with ui.row().classes("w-full items-center gap-2").style(
                    "border:1px solid #2a3644;border-radius:8px;padding:6px 10px;margin:2px 0"):
                ui.label(f["address"]).style(f"color:{MUTED};font-size:12px;width:120px")
                ui.label(f["file_name"]).style(f"color:{TEXT};font-size:12px")
                ui.space()
                ui.button("下载", on_click=lambda p=f["path"], n=f["file_name"]:
                          ui.download(open(p, "rb").read(), filename=n)).props("flat dense size=sm")
                if ctx.user and ctx.user.can_edit:
                    ui.button(icon="delete", on_click=lambda a=f["id"]: _del(ctx, vid, a)) \
                        .props("flat dense round size=sm color=negative")


def _del(ctx: Ctx, vid: int, att_id: int) -> None:
    esvc.delete_attachment(vid, att_id, ctx.user.id)
    ui.navigate.reload()
