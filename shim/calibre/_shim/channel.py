# -*- coding: utf-8 -*-
"""shim 私有通道层：与 calibre 子进程通道的所有交互集中在此。

三个通道（对应 spike 结论）：
1. calibre-server 常驻子进程 —— 读：/ajax/*（搜索表达式原样透传）+ /get/*（二进制）
2. calibredb 子进程 —— 本地模式（建自定义列等须停服操作）+ 远程模式（Phase 2 写路径）
3. metadata.db 只读直连（sqlite3）—— prefs/field_metadata/行合成/分类项 id 等纯数据读

注意（spike-report §6）：
- 书库路径 <75 字符
- calibredb 远程模式 stdout 尾部有 `Using proxies: {...}` → 一律 raw_decode
- /ajax/search 返回 dict{book_ids}，非法表达式 200+空
"""
import atexit
import json
import os
import pathlib
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote as _urlquote

# calibre 7.6 行布局（WSL 探针实测 FIELD_MAP）；自定义列 rec_index 从 db prefs 读
STANDARD_FIELD_MAP = {
    "id": 0, "title": 1, "authors": 2, "timestamp": 3, "size": 4,
    "rating": 5, "tags": 6, "comments": 7, "series": 8, "publisher": 9,
    "series_index": 10, "sort": 11, "author_sort": 12, "formats": 13,
    "path": 14, "pubdate": 15, "uuid": 16, "cover": 17, "au_map": 18,
    "last_modified": 19, "identifiers": 20, "languages": 21,
}
TAIL_FIELD_MAP = {"ondevice": 31, "marked": 32, "series_sort": 33, "in_tag_browser": 34}
ROW_LEN = 35


def urlquote(s):
    return _urlquote(s)


def find_calibre_bin(explicit=None):
    if explicit:
        return explicit
    env = os.environ.get("SHIM_CALIBRE_BIN")
    if env and os.path.isdir(env):
        return env
    for cand in (r"D:\download\calibre", r"C:\Program Files\Calibre2"):
        if os.path.isdir(cand):
            return cand
    return "calibre-server"


def _calibre_child_env():
    """calibre 子进程环境：剥掉 PYTHONPATH/PYTHONHOME，重定向配置/缓存目录。

    联调实测（py-spy）：
    - frozen calibre 的 worker 会继承 PYTHONPATH，若含 shim 目录可能 import 到
      shim 的 calibre 包而卡死 → 必须剥离。
    - calibre 启动时会在 %APPDATA%\\calibre 写配置（XMLConfig.commit 走
      NamedTemporaryFile）；受限环境下写盘失败会无限重试、server 永不监听 →
      用 CALIBRE_CONFIG_DIRECTORY/CALIBRE_CACHE_DIRECTORY 指到可写目录。
    生产默认落 %LOCALAPPDATA%\\MyBooks\\calibre-{config,cache}；开发可用
    SHIM_CALIBRE_CONFIG_DIR / SHIM_CALIBRE_CACHE_DIR 覆盖（测试启动器指向工作区）。
    """
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    cfg = os.environ.get("SHIM_CALIBRE_CONFIG_DIR")
    cache = os.environ.get("SHIM_CALIBRE_CACHE_DIR")
    if not cfg:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        cfg = os.path.join(base, "MyBooks", "calibre-config")
        cache = cache or os.path.join(base, "MyBooks", "calibre-cache")
    for d in (cfg, cache):
        if d:
            os.makedirs(d, exist_ok=True)
    env["CALIBRE_CONFIG_DIRECTORY"] = cfg
    if cache:
        env["CALIBRE_CACHE_DIRECTORY"] = cache
    return env


class ChannelError(RuntimeError):
    pass


class Channel:
    """每书库一个实例。读路径并发安全（HTTP + 只读 sqlite）。"""

    def __init__(self, library_path, calibre_bin=None, port=0):
        self.library = os.path.abspath(library_path)
        self.lib_name = os.path.basename(self.library)
        self.calibre_bin = find_calibre_bin(calibre_bin)
        # port=0：启动时自动挑空闲端口（生产默认；测试/对拍可用 SHIM_SERVER_PORT 钉死）
        env_port = os.environ.get("SHIM_SERVER_PORT", "")
        self.port = port or (int(env_port) if env_port else 0)
        self.base_url = None
        self._log_dir = os.path.join(os.path.dirname(self.library), ".shim-logs")
        self._proc = None
        self._external = False
        self._lock = threading.RLock()

    def _pick_port(self):
        import socket

        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]
        finally:
            s.close()

    def _server_log_path(self):
        os.makedirs(self._log_dir, exist_ok=True)
        return os.path.join(self._log_dir, "calibre-server.log")

    # ---------- calibre-server（读） ----------

    def start_server(self, timeout=90):
        with self._lock:
            if self._proc and self._proc.poll() is None:
                return
            if not self.port:
                self.port = int(os.environ.get("SHIM_SERVER_PORT") or 0) or self._pick_port()
            self.base_url = "http://127.0.0.1:%d" % self.port
            # 端口上已有 server（例：上个测试进程的残留/外部启动）→ 直接复用
            try:
                st, _ = self.http_raw("/ajax/library-info", timeout=2)
                if st == 200:
                    self._proc = None
                    self._external = True
                    return
            except Exception:
                pass
            self._external = False
            exe = os.path.join(self.calibre_bin, "calibre-server.exe")
            if not os.path.exists(exe):
                exe = "calibre-server"
            args = [
                exe, self.library,
                "--port", str(self.port),
                "--listen-on", "127.0.0.1",
                "--enable-local-write",
            ]
            log_path = self._server_log_path()
            self._log_handle = open(log_path, "ab")
            self._log_handle.write(
                ("\n===== %s spawn port=%d library=%s =====\n"
                 % (time.strftime("%Y-%m-%d %H:%M:%S"), self.port,
                    self.library)).encode("utf-8"))
            self._log_handle.flush()
            self._proc = subprocess.Popen(
                args, stdout=self._log_handle, stderr=self._log_handle,
                stdin=subprocess.DEVNULL, env=_calibre_child_env(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            ready = self._wait_ready(timeout)
            if not ready:
                proc = self._proc
                self._proc = None
                tail = self._log_tail(log_path)
                if proc and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                raise ChannelError(
                    "calibre-server 在 %ss 内未就绪（端口 %d）。日志尾部：\n%s"
                    % (timeout, self.port, tail))

    @staticmethod
    def _log_tail(path, limit=1200):
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - limit))
                return f.read().decode("utf-8", "replace")
        except OSError:
            return "(无日志)"

    def _wait_ready(self, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._proc is not None and self._proc.poll() is not None:
                return False
            try:
                st, _ = self.http_raw("/ajax/library-info", timeout=3)
                if st == 200:
                    return True
            except Exception:
                pass
            time.sleep(0.25)
        return False

    def stop_server(self):
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
            self._proc = None
            self._external = False
            handle = getattr(self, "_log_handle", None)
            if handle is not None:
                try:
                    handle.close()
                except Exception:
                    pass
                self._log_handle = None

    def ensure_server(self):
        if getattr(self, "_external", False):
            return
        if not (self._proc and self._proc.poll() is None):
            self.start_server()

    # ---------- HTTP ----------

    def http_raw(self, path, timeout=20):
        url = self.base_url + path
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read()

    def http_json(self, path, timeout=20):
        st, data = self.http_raw(path, timeout)
        if st != 200:
            raise ChannelError(f"HTTP {st}: {path}")
        return json.loads(data.decode("utf-8"))

    def ajax_search(self, query):
        """搜索表达式透传。返回 list[int]；非法表达式=空（与真 calibre 一致不报错）。"""
        try:
            st, data = self.http_raw(
                f"/ajax/search/{self.lib_name}?query={urlquote(query)}")
        except urllib.error.HTTPError:
            return []
        if st != 200:
            return []
        body = json.loads(data.decode("utf-8"))
        if isinstance(body, dict):  # 9.x: dict{book_ids}
            return list(body.get("book_ids") or [])
        return list(body or [])

    def ajax_book(self, book_id):
        return self.http_json(f"/ajax/book/{int(book_id)}/{self.lib_name}")

    def get_binary(self, path, timeout=30):
        try:
            st, data = self.http_raw(path, timeout)
        except urllib.error.HTTPError:
            return None
        return data if st == 200 else None

    # ---------- calibredb（本地建列 / Phase 2 远程写） ----------

    def _run_calibredb(self, args, timeout=120):
        exe = os.path.join(self.calibre_bin, "calibredb.exe")
        if not os.path.exists(exe):
            exe = "calibredb"
        try:
            p = subprocess.run([exe] + [str(a) for a in args],
                               capture_output=True, timeout=timeout,
                               stdin=subprocess.DEVNULL,
                               env=_calibre_child_env())
            return (p.returncode,
                    p.stdout.decode("utf-8", "replace"),
                    p.stderr.decode("utf-8", "replace"))
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or b"").decode("utf-8", "replace")
            err = (e.stderr or b"").decode("utf-8", "replace")
            return (-9, out, err + f"\n[TIMEOUT {timeout}s]")

    def create_custom_column_local(self, label, name, datatype, is_multiple=False):
        """本地模式建列（远程不可用，spike 实测）。要求 server 停着；由调用方管理。

        健壮性：calibre 9.6 的 calibredb 在 close() 时可能死等
        MaintainPageCounts 线程（py-spy 实锤：Cache.close → wait_for_worker_shutdown
        → ptempfile.base_dir/mkdtemp 热循环）。因此**以 DB 里列是否真的出现为成功
        判据**：出现后给 5s 优雅退出，超时直接杀（写入已完成）。
        """
        exe = os.path.join(self.calibre_bin, "calibredb.exe")
        if not os.path.exists(exe):
            exe = "calibredb"
        args = [exe, "--library-path", self.library, "add_custom_column",
                label, name, datatype] + (["--is-multiple"] if is_multiple else [])
        proc = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, env=_calibre_child_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.time() + 120
        try:
            while time.time() < deadline:
                if self._custom_column_exists(label):
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=10)
                    return 0
                if proc.poll() is not None:
                    break
                time.sleep(0.1)
            out, err = proc.communicate(timeout=15)
            out = out.decode("utf-8", "replace")
            err = err.decode("utf-8", "replace")
            if proc.returncode == 0 or "already exists" in (out + err):
                return 0
            raise ChannelError(f"add_custom_column {label} 失败: {(err or out)[:300]}")
        finally:
            if proc.poll() is None:
                proc.kill()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass

    def _custom_column_exists(self, label):
        try:
            rows = self.sql(
                "SELECT 1 FROM custom_columns WHERE label=?", (label,))
            return bool(rows)
        except sqlite3.Error:
            return False

    # ---------- metadata.db 只读直连 ----------

    def sql(self, query, args=()):
        path = os.path.join(self.library, "metadata.db")
        uri = pathlib.Path(path).as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            return conn.execute(query, args).fetchall()
        finally:
            conn.close()

    def invalidate_rows(self):
        """行缓存由 DataCache 持有（每次 LibraryDatabase 实例化独立）；
        mybooks 建列后会重建 LibraryDatabase，故这里无需动作，仅留钩子。"""
        return

    def db_mtime(self):
        path = os.path.join(self.library, "metadata.db")
        try:
            return os.stat(path).st_mtime
        except OSError:
            return 0.0

    def load_prefs(self):
        prefs = {}
        for key, val in self.sql("SELECT key, val FROM preferences"):
            try:
                prefs[key] = json.loads(val) if isinstance(val, (str, bytes)) else val
            except Exception:
                prefs[key] = val
        return prefs

    def custom_field_meta(self):
        """自定义列元数据（含 rec_index/colnum/datatype）。

        7.6（生产钉版）：db preferences 的 field_metadata 键为真值来源。
        9.x 升级库没有该键 → 从 custom_columns 表重建（联调实测 9.6 清空该 pfreference）。
        """
        fm = self.load_prefs().get("field_metadata") or {}
        fm = {k: v for k, v in fm.items() if str(k).startswith("#")}
        if fm:
            return fm
        try:
            rows = self.sql(
                "SELECT id, label, name, datatype, is_multiple, display "
                "FROM custom_columns ORDER BY id")
        except sqlite3.Error:
            return {}
        out = {}
        for idx, (cid, label, name, datatype, is_multiple, display) in enumerate(rows):
            key = "#" + label
            try:
                disp = json.loads(display) if display else {}
            except Exception:
                disp = {}
            out[key] = {
                "kind": "field",
                "table": "custom_column_%d" % int(cid),
                "column": "value",
                "datatype": datatype,
                "display": disp,
                "is_category": datatype in ("text", "enumeration", "series"),
                "is_csp": False,
                "is_custom": True,
                "is_editable": True,
                "is_multiple": {},
                "label": label,
                "name": name,
                "rec_index": 22 + idx,
                "search_terms": [key],
                "link_column": "value",
                "category_sort": "value",
                "colnum": int(cid),
            }
        return out

    def field_map(self):
        """合成完整 FIELD_MAP：标准 22 + {colnum: rec_index} + 尾部 4。"""
        fm = dict(STANDARD_FIELD_MAP)
        for meta in self.custom_field_meta().values():
            fm[int(meta["colnum"])] = int(meta["rec_index"])
        fm.update(TAIL_FIELD_MAP)
        return fm

    # ---------- 行合成（calibre data.iterall() 等价物，行=定长 list，索引=rec_index） ----------

    def build_rows(self):
        custom = self.custom_field_meta()
        books = self.sql(
            "SELECT id, title, sort, timestamp, pubdate, uuid, series_index, "
            "author_sort, path, last_modified FROM books ORDER BY id")
        authors_by_book = self._link_names("authors", "books_authors_link",
                                           "name", "author")
        tags_by_book = self._link_names("tags", "books_tags_link", "name", "tag")
        langs_by_book = self._link_names("languages", "books_languages_link",
                                         "lang_code", "lang_code")
        pubs_by_book = self._link_names("publishers", "books_publishers_link",
                                        "name", "publisher")
        series_by_book = self._link_names("series", "books_series_link",
                                          "name", "series")
        ratings_by_book = {}
        for bid, val in self.sql(
                "SELECT l.book, r.rating FROM books_ratings_link l "
                "JOIN ratings r ON r.id = l.rating"):
            ratings_by_book[bid] = val
        fmts_by_book = {}
        for bid, fmt in self.sql("SELECT book, format FROM data ORDER BY id"):
            fmts_by_book.setdefault(bid, []).append(fmt)
        sizes_by_book = dict(self.sql(
            "SELECT book, MAX(uncompressed_size) FROM data GROUP BY book"))
        ident_by_book = {}
        for bid, typ, val in self.sql("SELECT book, type, val FROM identifiers"):
            ident_by_book.setdefault(bid, []).append(f"{typ}:{val}")
        comments_by_book = dict(self.sql("SELECT book, text FROM comments"))

        # 自定义列 {colnum: {book: value}}
        # schema 分支（实测 7.6）：text/enumeration 型 = custom_column_N(id,value,link)
        #   + books_custom_column_N_link(id,book,value→FK)；
        #   int/float/rating/bool/datetime/comments 型 = custom_column_N(id,book,value) 直存
        custom_values = {}
        for meta in custom.values():
            colnum = int(meta["colnum"])
            custom_values[colnum] = self._custom_col_values(colnum)

        rows = []
        for (bid, title, sort, timestamp, pubdate, uuid, series_index,
             author_sort, path, last_modified) in books:
            row = [None] * ROW_LEN
            row[0] = bid
            row[1] = title
            # calibre 行内 authors 以 "," 连接；作者名内部的逗号存为 "|"（管道约定）
            row[2] = ",".join(authors_by_book.get(bid, []))
            row[3] = timestamp
            row[4] = sizes_by_book.get(bid)
            row[5] = ratings_by_book.get(bid)
            row[6] = ",".join(tags_by_book.get(bid, []))
            row[7] = comments_by_book.get(bid)
            row[8] = (series_by_book.get(bid) or [None])[0]
            row[9] = (pubs_by_book.get(bid) or [None])[0]
            row[10] = series_index
            row[11] = sort
            row[12] = author_sort
            row[13] = ",".join(fmts_by_book.get(bid, []))
            row[14] = path
            row[15] = pubdate
            row[16] = uuid
            row[17] = os.path.exists(os.path.join(self.library, path, "cover.jpg"))
            row[18] = ""
            row[19] = last_modified
            row[20] = ",".join(ident_by_book.get(bid, []))
            row[21] = ",".join(langs_by_book.get(bid, []))
            for meta in custom.values():
                colnum = int(meta["colnum"])
                row[int(meta["rec_index"])] = custom_values[colnum].get(bid)
            row[31] = None
            row[32] = None
            row[33] = ""
            row[34] = None
            rows.append(row)
        return rows

    def _custom_col_values(self, colnum):
        """{book: value}，按表 schema 自动分支。"""
        table = f"custom_column_{colnum}"
        try:
            cols = [c[1] for c in self.sql(f"PRAGMA table_info({table})")]
        except sqlite3.OperationalError:
            return {}
        if "book" in cols:
            try:
                return {book: val for book, val in self.sql(
                    f"SELECT book, value FROM {table}")}
            except sqlite3.OperationalError:
                return {}
        link = f"books_custom_column_{colnum}_link"
        try:
            pairs = self.sql(f"SELECT book, value FROM {link}")
        except sqlite3.OperationalError:
            return {}
        out = {}
        for book, value_id in pairs:
            got = self.sql(f"SELECT value FROM {table} WHERE id=?", (value_id,))
            out[book] = got[0][0] if got else value_id
        return out

    def custom_col_tables(self, colnum):
        """(table 有 book 列?, 存在) —— 供 fields/get_custom 分支。"""
        table = f"custom_column_{colnum}"
        try:
            cols = [c[1] for c in self.sql(f"PRAGMA table_info({table})")]
        except sqlite3.OperationalError:
            return False, False
        return ("book" in cols), True

    def _link_names(self, table, link_table, name_col, fk_col):
        """{book: [name...]}；主表列名与链接表外键名不同（authors.name vs .author）。"""
        try:
            rows = self.sql(
                f"SELECT l.book, t.{name_col} FROM {link_table} l "
                f"JOIN {table} t ON t.id = l.{fk_col} ORDER BY l.id")
        except sqlite3.OperationalError:
            return {}
        out = {}
        for bid, name in rows:
            out.setdefault(bid, []).append(name)
        return out


_singletons = {}
_singleton_lock = threading.Lock()


def get_channel(library, calibre_bin=None, port=0):
    key = os.path.abspath(library)
    with _singleton_lock:
        ch = _singletons.get(key)
        if ch is None:
            ch = Channel(library, calibre_bin, port)
            _singletons[key] = ch
        return ch


def _stop_all_servers():
    with _singleton_lock:
        chans = list(_singletons.values())
    for ch in chans:
        try:
            ch.stop_server()
        except Exception:
            pass


atexit.register(_stop_all_servers)
