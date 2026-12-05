# -*- coding: utf-8 -*-
"""Windows + shim 联调启动器：跑 mybooks 自带 HTTP 测试套件（handler 级验收）。

原理：
1) WSL 预览用 PYTHONPATH=/usr/lib/calibre 让 calibre 提前可导入；
   Windows 侧等价物 = PYTHONPATH 指向 shim 目录（也即 path-calibre 的挂载点）。
2) mybooks 测试代码硬编码 /tmp、/data 路径（WSL 口径）。Windows 盘根写入受
   本机策略限制，故用 subst 把工作区内目录映射成 X:，并 chdir 到 X:/ —— 
   '/tmp'、'/data' 会解析为 X:/tmp、X:/data（落在工作区，可写）。
   同时把 TEMP/TMP 指向 X:/tmp，让 calibre 子进程的临时目录也落工作区。

用法（Windows，venv python）：
  _spike-lib\\venv-win\\Scripts\\python.exe mybooks-desktop\\tools\\run_mybooks_tests_win.py tests/test_main.py -q
环境变量：
  MYBOOKS_CLONE   mybooks 克隆根（默认 ../../mybooks源码/mybooks-latest）
  MYBOOKS_SHIM    shim 根（默认 ../shim，必须包含 calibre/ 包）
  MYBOOKS_WINROOT subst 根（默认 ../_spike-lib/winroot）
  SHIM_CALIBRE_BIN  calibre bin 目录（默认 D:/download/calibre）
  SHIM_SERVER_PORT  calibre-server 端口（默认 18081）
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)  # mybooks-desktop
WORKSPACE = os.path.dirname(REPO)

CLONE = os.path.abspath(
    os.environ.get("MYBOOKS_CLONE",
                   os.path.join(WORKSPACE, "mybooks源码", "mybooks-latest")))
SHIM = os.path.abspath(os.environ.get("MYBOOKS_SHIM",
                                      os.path.join(REPO, "shim")))
WINROOT = os.path.abspath(
    os.environ.get("MYBOOKS_WINROOT",
                   os.path.join(WORKSPACE, "_spike-lib", "winroot")))
DRIVE = "X:"

if not os.path.isdir(os.path.join(SHIM, "calibre")):
    sys.exit(f"shim 目录无效：{SHIM}（应包含 calibre/ 包）")
if not os.path.isdir(os.path.join(CLONE, "webserver")):
    sys.exit(f"mybooks 克隆无效：{CLONE}")

# ---- subst 映射 + 目录骨架 ----
for sub in ("tmp", "data/books/settings", "data/books/progress",
            "data/books/convert", "data/books/upload", "data/books/imports",
            "data/books/extract", "data/books/library", "data/cache"):
    os.makedirs(os.path.join(WINROOT, *sub.split("/")), exist_ok=True)
subprocess.run(["subst", DRIVE, WINROOT], check=False)
if not os.path.isdir(DRIVE + os.sep):
    # 受限环境里 Python 子进程直接 subst 可能被拒绝；cmd.exe 通道通常可用
    subprocess.run(["cmd", "/c", "subst", DRIVE, WINROOT], check=False)
if not os.path.isdir(DRIVE + os.sep):
    sys.exit(f"无法建立 {DRIVE} -> {WINROOT} 映射（subst 被拒绝）")
os.chdir(DRIVE + os.sep)

# ---- calibre 导入面 ----
sys.path.insert(0, SHIM)
sys.path.insert(0, CLONE)
os.environ["PYTHONPATH"] = os.pathsep.join(
    [SHIM, CLONE] + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])
)
os.environ["SHIM_SERVER_PORT"] = os.environ.get("SHIM_SERVER_PORT", "0")  # 0=自动选空闲端口
os.environ["SHIM_CALIBRE_BIN"] = os.environ.get("SHIM_CALIBRE_BIN", r"D:\download\calibre")
# calibre 配置/缓存必须可写：本环境盘根受限，指到工作区（subst X: 内）
os.environ.setdefault("SHIM_CALIBRE_CONFIG_DIR", "X:\\data\\calibre-config")
os.environ.setdefault("SHIM_CALIBRE_CACHE_DIR", "X:\\data\\calibre-cache")
os.environ["TEMP"] = os.environ["TMP"] = os.environ["TMPDIR"] = "X:\\tmp"
os.environ["PYTHONUNBUFFERED"] = "1"

from tornado.options import options  # noqa: E402
import webserver.main  # noqa: E402,F401  （定义 options + CONF + 全局）

options.path_calibre = SHIM
options.path_resources = os.path.join(SHIM, "resources")
options.path_plugins = os.path.join(SHIM, "plugins")
options.path_system_plugins = os.path.join(SHIM, "system-plugins")
options.path_bin = os.environ["SHIM_CALIBRE_BIN"]

# 测试口径：test_main 的匿名/注册断言基于以下预设（站点默认值在 v4.8 是
# REQUIRE_LOGIN=True「私人图书馆标准模式」、ALLOW_GUEST_READ=True、注册关闭；
# 与测试套件预设不一致——非 shim 行为差异）。
webserver.main.CONF["REQUIRE_LOGIN"] = False
webserver.main.CONF["ALLOW_GUEST_READ"] = False
webserver.main.CONF["ALLOW_REGISTER"] = True
webserver.main.CONF["ENABLE_AUTO_NEW_USER_APPROVAL"] = True

# Windows 平台适配：BookDownload.initialize 把 root 设为 POSIX 的 "/"，而 tornado
# validate_absolute_path 在 Windows 上会拒绝 "C:\..." 盘符路径（403）。改为库根。
# （Phase 3 平台适配层应把此补丁固化进桌面端启动器。）
from webserver.handlers import book as _book_mod  # noqa: E402

_orig_download_init = _book_mod.BookDownload.initialize


def _win_download_init(self):
    _orig_download_init(self)
    self.root = self.calibre_db.backend.library_path


_book_mod.BookDownload.initialize = _win_download_init

# 上游 test_main.py 的 TestWithUserLogin.tearDownClass 误用 start() 代替 stop()，
# 多类连跑时下一个 setUpClass 会 RuntimeError("Patch is already started")。
# 让 mock.patch.start 幂等，绕过该测试代码笔误（不改变任何产品逻辑）。
from unittest.mock import _patch as _mock_patch  # noqa: E402

_orig_patch_start = _mock_patch.start


def _idempotent_patch_start(self):
    if getattr(self, "is_started", False):
        return getattr(self, "temp_original", None)
    return _orig_patch_start(self)


_mock_patch.start = _idempotent_patch_start

import pytest  # noqa: E402


def _clean_test_db_sidecars():
    """清掉上次测试遗留的 SQLite WAL/SHM（否则 setUpModule copyfile 后用旧 WAL
    重放，会复活已删除的行，造成 items.book_id UNIQUE 等假失败）。"""
    lib = os.path.join(CLONE, "tests", "library")
    if not os.path.isdir(lib):
        return
    for name in os.listdir(lib):
        if name.endswith(".db-wal") or name.endswith(".db-shm"):
            try:
                os.remove(os.path.join(lib, name))
            except OSError:
                pass


if os.environ.get('MYBOOKS_TEST_CLEAN_WAL'):
    _clean_test_db_sidecars()

args = sys.argv[1:] or ["tests/test_main.py", "-q"]
# 相对测试路径按克隆根解析（cwd 已切到 X:\）
resolved = []
for a in args:
    if a.startswith("-"):
        resolved.append(a)
    elif os.path.isabs(a):
        resolved.append(a)
    elif "/" in a or "\\" in a:
        resolved.append(os.path.join(CLONE, a.replace("/", os.sep)))
    else:
        resolved.append(a)
print(f"[win-launcher] clone={CLONE}")
print(f"[win-launcher] shim ={SHIM}")
print(f"[win-launcher] subst {DRIVE} -> {WINROOT}")
print(f"[win-launcher] pytest {' '.join(resolved)}")
sys.exit(pytest.main(resolved))
