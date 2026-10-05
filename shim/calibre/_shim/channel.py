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


class ChannelError(RuntimeError):
    pass


class Channel:
    """每书库一个实例。读路径并发安全（HTTP + 只读 sqlite）。"""

    def __init__(self, library_path, calibre_bin=None, port=0):
        self.library = os.path.abspath(library_path)
        self.lib_name = os.path.basename(self.library)
        self.calibre_bin = find_calibre_bin(calibre_bin)
        self.port = port or int(os.environ.get("SHIM_SERVER_PORT", "18081"))
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._proc = None
        self._lock = threading.Lock()

    # ---------- calibre-server（读） ----------

    def start_server(self, timeout=40):
        with self._lock:
            if self._proc and self._proc.poll() is None:
                return
            exe = os.path.join(self.calibre_bin, "calibre-server.exe")
            if not os.path.exists(exe):
                exe = "calibre-server"
            args = [
                exe, self.library,
                "--port", str(self.port),
                "--listen-on", "127.0.0.1",
                "--enable-local-write",
            ]
            self._proc = subprocess.Popen(
                args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if not self._wait_ready(timeout):
                self.stop_server()
                raise ChannelError(f"calibre-server 在 {timeout}s 内未就绪（端口 {self.port}）")

    def _wait_ready(self, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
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

    def ensure_server(self):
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

    def _run_calibredb(self, args, timeout=300):
        exe = os.path.join(self.calibre_bin, "calibredb.exe")
        if not os.path.exists(exe):
            exe = "calibredb"
        p = subprocess.run([exe] + [str(a) for a in args],
                           capture_output=True, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def create_custom_column_local(self, label, name, datatype, is_multiple=False):
        """本地模式建列（远程不可用，spike 实测）。要求 server 停着；由调用方管理。"""
        rc, out, err = self._run_calibredb([
            "--library-path", self.library, "add_custom_column",
            label, name, datatype,
        ] + (["--is-multiple"] if is_multiple else []))
        if rc != 0 and "already exists" not in (out + err):
            raise ChannelError(f"add_custom_column {label} 失败: {err[:300]}")
        return rc

    # ---------- metadata.db 只读直连 ----------

    def sql(self, query, args=()):
        path = os.path.join(self.library, "metadata.db")
        uri = pathlib.Path(path).as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            return conn.execute(query, args).fetchall()
        finally:
            conn.close()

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
        """自定义列元数据（含 rec_index/colnum/datatype），来自 db preferences 表。"""
        fm = self.load_prefs().get("field_metadata") or {}
        return {k: v for k, v in fm.items() if str(k).startswith("#")}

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
