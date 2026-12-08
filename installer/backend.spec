# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir 打包配置：mybooks-desktop 后端。

调用方式（不要直接 pyinstaller 本文件，用 tools/build_backend.py）：
  MYBOOKS_CLONE=<mybooks 克隆> MYBOOKS_APP_DIST=<app/dist> \
  MYBOOKS_SYSTEM_PLUGINS=<plugins dist> \
  pyinstaller installer/backend.spec --noconfirm --clean \
      --distpath dist --workpath build/pyinstaller

产物：dist/mybooks-backend/mybooks-backend.exe + _internal/
  _internal/shim/             shim calibre 包（path-calibre）
  _internal/webserver/...     mybooks 代码 + i18n/resources 数据
  _internal/app/dist/         前端静态文件（缺省回退 webserver/resources）
  _internal/system-plugins/   cbz/djvu/uvz calibre 插件 zip
"""
import os
import sys

from PyInstaller.utils.hooks import (collect_data_files, collect_dynamic_libs,
                                     collect_submodules)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(SPEC)))  # mybooks-desktop
CLONE = os.environ.get("MYBOOKS_CLONE") or os.path.join(
    os.path.dirname(ROOT), "mybooks源码", "mybooks-latest")
SHIM = os.path.join(ROOT, "shim")
APP_DIST = os.environ.get("MYBOOKS_APP_DIST", "")
SYSTEM_PLUGINS = os.environ.get("MYBOOKS_SYSTEM_PLUGINS", "")
MYREADER_STATIC = os.environ.get("MYBOOKS_MYREADER_STATIC", "")

# collect_data_files/collect_submodules 需要包可导入（Analysis 的 pathex 此时还未生效）
if CLONE not in sys.path:
    sys.path.insert(0, CLONE)

SKIP_DIRS = {"__pycache__", ".git", "node_modules", ".pytest_cache"}
SKIP_SUFFIXES = (".pyc", ".pyo", ".map")


def add_tree(datas, src, dest):
    if not src or not os.path.isdir(src):
        return
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            if name.endswith(SKIP_SUFFIXES):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, src)
            datas.append((full, os.path.join(dest, os.path.dirname(rel))))


datas = []
add_tree(datas, SHIM, "shim")
add_tree(datas, APP_DIST, "app/dist")
add_tree(datas, SYSTEM_PLUGINS, "system-plugins")
# MyReader 静态导出（readerx/open.html + _next/static）；缺省不打包，
# tools/build_backend.py 会强制要求发布构建传入 --myreader-static。
add_tree(datas, MYREADER_STATIC, "myreader-static")
webserver_datas = collect_data_files("webserver")
if not webserver_datas:
    raise SystemExit("collect_data_files('webserver') 为空：CLONE=%r 不对？" % CLONE)
datas += webserver_datas

hiddenimports = collect_submodules("webserver")
hiddenimports += collect_submodules("social_core.backends")
hiddenimports += [
    "social_tornado",
    "sqlalchemy.dialects.sqlite",
    "sqlalchemy.dialects.mysql",
    # watchdog 运行时按平台动态选 observer
    "watchdog.observers.read_directory_changes",
    "watchdog.observers.polling",
    "watchdog.observers.inotify",
    # mybooks 依赖里的可选/动态导入
    "djvu_rs",
    "pypinyin",
    "opencc",
    "mcp",
    "jieba",
]

# calibre 必须来自 _internal/shim（运行时 sys.path 优先），不能把 pip 里同名的
# inotify_simple 打进包（Windows 上 import 会失败且会遮住 shim 实现）。
excludes = ["calibre", "inotify_simple", "pwd", "tkinter", "PyQt5", "PySide2"]

# pyzbar 的 libzbar-64.dll / libiconv.dll 在 wheel 包目录里，ctypes 运行时按
# 包相对路径加载；PyInstaller 不会自动收（hook 只认系统 DLL），必须显式收集。
binaries = collect_dynamic_libs("pyzbar")

a = Analysis(
    [os.path.join(ROOT, "backend", "mybooks_backend.py")],
    pathex=[CLONE, os.path.join(ROOT, "backend")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="mybooks-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="mybooks-backend",
)
