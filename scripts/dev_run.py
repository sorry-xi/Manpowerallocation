"""开发用启动器：不自动打开浏览器，便于后台冒烟测试。"""
import os
import sys

ROOT = r"C:\Users\ADMIUN\workbuddy-ai\人力分摊系统"
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from nicegui import ui  # noqa: E402

_orig = ui.run


def run(**kw):
    kw["show"] = False
    return _orig(**kw)


ui.run = run

import app.main as M  # noqa: E402

M.main()
