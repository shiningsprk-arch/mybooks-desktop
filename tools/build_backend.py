# -*- coding: utf-8 -*-
"""构建 mybooks-desktop 后端（PyInstaller onedir）。

用法（Windows venv）：
  python tools/build_backend.py --mybooks <mybooks 克隆> [--app-dist <app/dist>]

步骤：
  1. 用 mybooks 克隆里的 calibre/plugins/build.py 生成 cbz/djvu/uvz 插件 zip
     （Phase 3 review P1 #9：桌面安装包必须自带 system-plugins）
  2. 调 PyInstaller 执行 installer/backend.spec
  3. 校验产物形状（exe / _internal/shim/calibre / webserver / system-plugins）
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys


HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
WORKSPACE = os.path.dirname(REPO)


def _default_clone() -> str:
    return os.path.join(WORKSPACE, "mybooks源码", "mybooks-latest")


def _run(cmd, **kwargs):
    print("[build]", " ".join(str(x) for x in cmd))
    return subprocess.run(cmd, check=True, **kwargs)


def build_calibre_plugins(clone: str, out_dir: str) -> str:
    builder = os.path.join(clone, "calibre", "plugins", "build.py")
    if not os.path.isfile(builder):
        raise SystemExit("找不到 calibre 插件构建脚本：%s" % builder)
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    _run([sys.executable, builder, "--out", out_dir])
    zips = [n for n in os.listdir(out_dir) if n.endswith(".zip")]
    if not zips:
        raise SystemExit("calibre 插件 zip 未生成：%s" % out_dir)
    print("[build] calibre plugins:", ", ".join(sorted(zips)))
    return out_dir


def verify(dist_root: str) -> None:
    exe = os.path.join(dist_root, "mybooks-backend.exe")
    internal = os.path.join(dist_root, "_internal")
    checks = {
        exe: "backend exe",
        os.path.join(internal, "shim", "calibre", "__init__.py"): "shim calibre",
        os.path.join(internal, "shim", "inotify_simple.py"): "shim inotify_simple",
        os.path.join(internal, "shim", "pwd.py"): "shim pwd",
        # webserver 代码在 PYZ 里，磁盘上只能校验数据目录（resources/i18n）
        os.path.join(internal, "webserver", "i18n"): "webserver i18n",
        os.path.join(internal, "webserver", "resources"): "webserver resources",
        os.path.join(internal, "system-plugins"): "calibre plugin zips",
    }
    missing = [label for path, label in checks.items() if not os.path.exists(path)]
    if missing:
        raise SystemExit("产物缺失：%s" % ", ".join(missing))
    size_mb = sum(
        os.path.getsize(os.path.join(dp, f))
        for dp, _, fs in os.walk(dist_root) for f in fs) / (1024 * 1024)
    print("[build] OK %s（%.1f MB）" % (dist_root, size_mb))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="build mybooks desktop backend")
    parser.add_argument("--mybooks", default=os.environ.get("MYBOOKS_CLONE") or _default_clone())
    parser.add_argument("--app-dist", default=os.environ.get("MYBOOKS_APP_DIST", ""))
    parser.add_argument("--system-plugins", default="")
    parser.add_argument("--dist", default=os.path.join(REPO, "dist"))
    parser.add_argument("--work", default=os.path.join(REPO, "build", "pyinstaller"))
    args = parser.parse_args(argv)

    clone = os.path.abspath(args.mybooks)
    if not os.path.isdir(os.path.join(clone, "webserver")):
        raise SystemExit("mybooks 克隆无效：%s" % clone)
    app_dist = os.path.abspath(args.app_dist) if args.app_dist else ""
    if app_dist and not os.path.isdir(app_dist):
        raise SystemExit("app dist 不存在：%s" % app_dist)
    if not app_dist:
        candidate = os.path.join(clone, "app", "dist")
        if os.path.isfile(os.path.join(candidate, "index.html")):
            app_dist = candidate
        else:
            print("[build] 警告：前端 app/dist 未构建，安装包将回退 webserver/resources 占位页")

    plugins = args.system_plugins
    if plugins:
        plugins = os.path.abspath(plugins)
    else:
        plugins = build_calibre_plugins(clone, os.path.join(REPO, "build", "calibre-plugins"))

    env = dict(os.environ)
    env.update({
        "MYBOOKS_CLONE": clone,
        "MYBOOKS_APP_DIST": app_dist,
        "MYBOOKS_SYSTEM_PLUGINS": plugins,
    })
    os.makedirs(args.dist, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)
    _run(
        [sys.executable, "-m", "PyInstaller", os.path.join(REPO, "installer", "backend.spec"),
         "--noconfirm", "--clean", "--distpath", args.dist, "--workpath", args.work],
        env=env, cwd=REPO)
    verify(os.path.join(args.dist, "mybooks-backend"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
