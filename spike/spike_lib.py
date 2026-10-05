# -*- coding: utf-8 -*-
"""Spike 共享工具：calibre CLI 封装、calibre-server 生命周期、计时。

本机路径一律走环境变量，缺省值只在本机有效（勿把含路径的默认值提交到远端仓库时泄露他人机器布局）：
- SPIKE_CALIBRE_BIN  Windows calibre 安装目录（含 calibre-server.exe 等）
- SPIKE_TEST_BOOKS   测试书目录
- SPIKE_PORT         calibre-server 端口（默认 18080，只绑 127.0.0.1）
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from urllib.parse import quote as _quote

BASE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(BASE, "work")
REPORT = os.path.join(BASE, "report")
# ⚠ calibre 限制书库路径 <75 字符（实测 9.6 报「书库的路径太长」）——
#   spike/work/library 放在仓内会超限（完整路径 76 字符），故临时库放工作区根短路径，
#   由根仓 .gitignore 忽略（_spike-lib/）。
LIBRARY = os.path.join(os.path.dirname(os.path.dirname(BASE)), "_spike-lib", "library")

CALIBRE_BIN = os.environ.get("SPIKE_CALIBRE_BIN", r"D:\download\calibre")
TEST_BOOKS = os.environ.get("SPIKE_TEST_BOOKS", "")  # 必填：本地测试书目录（不提交任何本机路径）
PORT = int(os.environ.get("SPIKE_PORT", "18080"))
BASE_URL = f"http://127.0.0.1:{PORT}"
# content server 的 library_id = 书库目录名；远程 URL 用 http://host:port/#library
LIB_NAME = os.path.basename(LIBRARY)
LIB_URL = BASE_URL + "/#" + LIB_NAME

CUSTOM_COLUMNS = [
    # (label, 显示名, datatype) —— mybooks webserver/main.py:346-354 全部 is_multiple=False
    ("category", "Book Category", "text"),
    ("folder", "Book Folder", "text"),
    ("book_count", "Physical Book Count", "int"),
    ("book_type", "Book Type", "int"),
    ("location", "Location", "text"),
    ("ext_link", "External Link", "text"),
    ("dynamic_cover", "Dynamic Cover", "int"),
    ("translators", "Translator", "text"),
    ("catalog", "Catalog", "comments"),
]


def cli(exe, args, timeout=300, env_extra=None):
    """跑 calibre CLI，返回 {rc, out, err, ms}。args 用列表形式避免引号地狱。"""
    path = os.path.join(CALIBRE_BIN, exe)
    if not os.path.exists(path):
        raise FileNotFoundError(f"找不到 {path}（SPIKE_CALIBRE_BIN 未指对？）")
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    t0 = time.perf_counter()
    try:
        p = subprocess.run(
            [path] + [str(a) for a in args], capture_output=True, timeout=timeout, env=env
        )
        out = p.stdout.decode("utf-8", errors="replace")
        err = p.stderr.decode("utf-8", errors="replace")
        rc = p.returncode
    except subprocess.TimeoutExpired:
        return {"rc": -1, "out": "", "err": f"TIMEOUT after {timeout}s", "ms": round((time.perf_counter() - t0) * 1000)}
    return {"rc": rc, "out": out, "err": err, "ms": round((time.perf_counter() - t0) * 1000)}


def get(path, timeout=20):
    """GET 一个 URL，返回 (status, bytes, ms)。任何 HTTP 状态都返回，连接错误返回 (None, err, ms)。"""
    url = path if path.startswith("http") else BASE_URL + path
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            data = r.read()
            return r.status, data, round((time.perf_counter() - t0) * 1000)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), round((time.perf_counter() - t0) * 1000)
    except Exception as e:  # 连接层错误
        return None, str(e).encode(), round((time.perf_counter() - t0) * 1000)


def get_json(path, timeout=20):
    st, data, ms = get(path, timeout)
    if st != 200:
        return st, None, ms
    try:
        return st, json.loads(data.decode("utf-8")), ms
    except Exception as e:
        return st, {"__parse_error__": str(e), "__body_head__": data[:200].decode("utf-8", "replace")}, ms


def wait_ready(timeout=40):
    """轮询 /ajax/library-info 直到服务可用。"""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        st, body, _ = get("/ajax/library-info", timeout=3)
        if st == 200:
            return round((time.perf_counter() - t0) * 1000)
        time.sleep(0.3)
    return None


def start_server(extra_args=()):
    """启动 calibre-server（只绑 127.0.0.1 + 本地免鉴权写）。端口被占则直接报错退出。"""
    st, _, _ = get("/ajax/library-info", timeout=2)
    if st is not None:
        sys.exit(f"端口 {PORT} 已有 calibre-server 在响应（可能是上次残留），请确认后手动处理或换 SPIKE_PORT")
    args = [
        os.path.join(CALIBRE_BIN, "calibre-server.exe"),
        LIBRARY,
        "--port", str(PORT),
        "--listen-on", "127.0.0.1",
        "--enable-local-write",
    ] + list(extra_args)
    proc = subprocess.Popen(
        args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    ready_ms = wait_ready()
    if ready_ms is None:
        proc.terminate()
        sys.exit(f"calibre-server 在 40s 内未就绪（端口 {PORT}）。检查防火墙弹窗或手动跑一次看输出。")
    return proc, ready_ms


def stop_server(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def pctl(samples):
    """返回 (min, p50, p95, max)，输入毫秒列表。"""
    if not samples:
        return None
    xs = sorted(samples)
    def q(p):
        if len(xs) == 1:
            return xs[0]
        k = p * (len(xs) - 1)
        lo = int(k)
        hi = min(lo + 1, len(xs) - 1)
        return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)
    return {"min": round(xs[0]), "p50": round(q(0.50)), "p95": round(q(0.95)), "max": round(xs[-1]), "n": len(xs)}


def save_report(name, data):
    os.makedirs(REPORT, exist_ok=True)
    path = os.path.join(REPORT, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"[report] 已写 {path}")


def banner(title):
    print(f"\n{'=' * 72}\n== {title}\n{'=' * 72}")


def quote(s):
    return _quote(s)


def list_ids(remote=False):
    """calibredb list --for-machine 拿全部书 id。remote=True 走 --with-library URL。

    ⚠ 远程模式 stdout 末尾会追加 `Using proxies: {...}` 一行（calibre 探测系统代理），
    不能直接 json.loads —— 用 raw_decode 只取首个 JSON 值。
    """
    base = ["--with-library", LIB_URL] if remote else ["--library-path", LIBRARY]
    r = cli("calibredb.exe", base + ["list", "--for-machine", "--fields", "id"])
    if r["rc"] != 0:
        return []
    try:
        rows, _ = json.JSONDecoder().raw_decode(r["out"].strip())
        return [row["id"] for row in rows]
    except Exception:
        return []
