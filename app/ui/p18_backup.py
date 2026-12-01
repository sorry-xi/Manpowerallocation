"""P18 备份与恢复：一键备份数据库 + 附件，查看历史备份。"""
from __future__ import annotations

from pathlib import Path

from nicegui import ui

from app.core import pg_runtime
from app.core.config import BACKUP_DIR
from app.ui.layout import (
    DANGER,
    MUTED,
    OK,
    TEXT,
    WARN,
    Ctx,
    card,
    data_table,
    muted,
    require_admin,
    stat,
)


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _backups() -> list[dict]:
    if not BACKUP_DIR.exists():
        return []
    rows = []
    for f in sorted(BACKUP_DIR.glob("*.dump"), key=lambda x: x.stat().st_mtime, reverse=True):
        st = f.stat()
        rows.append({
            "id": f.name,
            "name": f.name,
            "size": _size(st.st_size),
            "mtime": __import__("datetime").datetime.fromtimestamp(st.st_mtime)
            .strftime("%Y-%m-%d %H:%M:%S"),
            "path": str(f),
        })
    return rows


def build(ctx: Ctx) -> None:
    rows = _backups()
    with ui.row().classes("gap-3"):
        stat("备份数", f"{len(rows)}")
        stat("备份目录", str(BACKUP_DIR.name), MUTED)
        stat("数据库", "运行中" if pg_runtime.accepting() else "未连接",
             OK if pg_runtime.accepting() else DANGER)

    with card("一键备份", "导出整库（pg_dump 自定义格式）+ 附件目录，建议在存档后立即执行"):
        box = ui.column().classes("w-full gap-1")

        def do_backup() -> None:
            if not require_admin(ctx.user):
                return
            box.clear()
            try:
                p = pg_runtime.backup(BACKUP_DIR)
            except Exception as e:  # noqa: BLE001
                with box:
                    ui.label(f"备份失败：{e}").style(f"color:{DANGER};font-size:12px")
                return
            with box:
                ui.label(f"已生成：{p}").style(f"color:{OK};font-size:12px")
            ui.notify("备份完成", type="positive")

        with ui.row().classes("items-center gap-3"):
            ui.button("立即备份", on_click=do_backup).props("unelevated")
            ui.button("打开备份目录", on_click=lambda: ui.navigate.to(
                f"file:///{BACKUP_DIR.as_posix()}")).props("flat")
        muted(f"备份保存在：{BACKUP_DIR}")

    with card("备份记录", "点击行可下载；恢复需在本机命令行执行（见下方说明）"):
        if rows:
            cols = [
                {"name": "name", "label": "文件", "field": "name", "align": "left"},
                {"name": "size", "label": "大小", "field": "size", "align": "right"},
                {"name": "mtime", "label": "时间", "field": "mtime", "align": "left"},
                {"name": "id", "label": "", "field": "id", "align": "center"},
            ]
            tb = data_table(cols, rows, height="auto", pagination=0)
            tb.add_slot("body-cell-id", """
                <q-td :props="props">
                  <q-btn dense flat size="sm" label="下载" @click="$parent.$emit('dl', props.row)" />
                </q-td>""")
            tb.on("dl", lambda e: ui.download(Path(e.args["path"]).read_bytes(),
                                              filename=e.args["name"]))
        else:
            muted("暂无备份")

    with card("恢复步骤", "恢复会覆盖当前数据库，请先停掉应用"):
        steps = [
            "1. 关闭应用窗口（数据库进程会随应用退出）。",
            "2. 在项目目录执行：.\\scripts\\restore.bat <备份文件路径>",
            "3. 脚本会先备份当前库为 *.before_restore.dump，再执行 pg_restore。",
            "4. 重新启动应用，到「存档与版本」核对版本与数据。",
        ]
        for s in steps:
            ui.label(s).style(f"color:{MUTED};font-size:12px")
        ui.label("注意：附件目录 uploads/ 需与备份中的 attachments_* 目录一并还原。").style(
            f"color:{WARN};font-size:12px")
