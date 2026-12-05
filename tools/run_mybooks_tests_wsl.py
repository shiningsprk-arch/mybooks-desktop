# -*- coding: utf-8 -*-
"""WSL 基线运行器：真 calibre 7.6（apt）跑 mybooks 测试套件，供 Windows+shim 对照。

用法（WSL 内）：
  MYBOOKS_CLONE=/mnt/c/.../mybooks源码/mybooks-latest \
  ~/mbvenv/bin/python <repo>/tools/run_mybooks_tests_wsl.py tests/test_main.py -q
"""
import os
import sys

CLONE = os.path.abspath(os.environ.get(
    "MYBOOKS_CLONE", "/mnt/c/Users/plague doctor/Desktop/mybookstts/mybooks源码/mybooks-latest"))
if not os.path.isdir(os.path.join(CLONE, "webserver")):
    sys.exit(f"mybooks 克隆无效：{CLONE}")

# 与 mybooks init_calibre() 等价的 apt calibre 挂载（须先于任何 calibre import）
sys.path.insert(0, "/usr/lib/calibre")
sys.resources_location = "/usr/share/calibre"
sys.extensions_location = "/usr/lib/calibre/calibre/plugins"
sys.executables_location = "/usr/bin"
sys.system_plugins_location = "/usr/share/calibre"
sys.path.insert(0, CLONE)

from tornado.options import options  # noqa: E402
import webserver.main  # noqa: E402,F401

options.path_calibre = "/usr/lib/calibre"
options.path_resources = "/usr/share/calibre"
options.path_plugins = "/usr/lib/calibre/calibre/plugins"
options.path_system_plugins = "/usr/lib/calibre/mybooks-plugins"
options.path_bin = "/usr/bin"

# 与 Windows 启动器一致的测试口径（见 tools/run_mybooks_tests_win.py 注释）
webserver.main.CONF["REQUIRE_LOGIN"] = False
webserver.main.CONF["ALLOW_GUEST_READ"] = False
webserver.main.CONF["ALLOW_REGISTER"] = True
webserver.main.CONF["ENABLE_AUTO_NEW_USER_APPROVAL"] = True

import pytest  # noqa: E402


def _clean_test_db_sidecars():
    """与 Windows 启动器一致：清掉遗留 WAL/SHM，避免旧 WAL 重放污染新拷贝的库。"""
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
resolved = []
for a in args:
    if a.startswith("-") or os.path.isabs(a):
        resolved.append(a)
    elif "/" in a:
        resolved.append(os.path.join(CLONE, a))
    else:
        resolved.append(a)
os.chdir(CLONE)
print(f"[wsl-launcher] clone={CLONE}")
print(f"[wsl-launcher] pytest {' '.join(resolved)}")
sys.exit(pytest.main(resolved))
