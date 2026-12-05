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
import base64
import datetime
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

# calibre 序列化协议常量（calibre/utils/serialize.py 的 JSON 编码，7.6/9.x 一致）
_SER_CANARY = "jPoAv3zOyHvQ5JFNYg4hJ9"


def _json_enc(obj):
    """json.dumps 的 calibre 扩展类型默认编码器。"""
    if isinstance(obj, datetime.datetime):
        return {_SER_CANARY: 0, "v": obj.isoformat()}
    if isinstance(obj, (set, frozenset)):
        return {_SER_CANARY: 1, "v": list(obj)}
    raise TypeError("shim 写通道无法序列化 %r" % type(obj))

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


_writable_cache = {}


def _usable_dir(path):
    """可写目录探测（缓存结果）。calibre 在不可写配置目录会无限重试 commit。"""
    if not path:
        return None
    key = os.path.abspath(path)
    ok = _writable_cache.get(key)
    if ok is None:
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".shim_write_probe")
            with open(probe, "wb") as f:
                f.write(b"x")
            os.remove(probe)
            ok = True
        except OSError:
            ok = False
        _writable_cache[key] = ok
    return path if ok else None


def _calibre_child_env():
    """calibre 子进程环境：剥掉 PYTHONPATH/PYTHONHOME，重定向配置/缓存目录。

    联调实测（py-spy）：
    - frozen calibre 的 worker 会继承 PYTHONPATH，若含 shim 目录可能 import 到
      shim 的 calibre 包而卡死 → 必须剥离。
    - calibre 启动时会在配置目录写文件（XMLConfig.commit 走 NamedTemporaryFile）；
      目录不可写会无限重试、server 永不监听 → 用
      CALIBRE_CONFIG_DIRECTORY/CALIBRE_CACHE_DIRECTORY 指到可写目录。
    生产默认落 %LOCALAPPDATA%\\MyBooks\\calibre-{config,cache}；开发可用
    SHIM_CALIBRE_CONFIG_DIR / SHIM_CALIBRE_CACHE_DIR 覆盖（测试启动器指向工作区）。
    配置目录不可写时（受限环境）回退到系统临时目录；两处都不可写则显式报错，
    绝不把不可写目录交给 calibre（否则它会挂死而不是报错）。
    """
    import tempfile

    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    cfg = os.environ.get("SHIM_CALIBRE_CONFIG_DIR")
    cache = os.environ.get("SHIM_CALIBRE_CACHE_DIR")
    if not cfg:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        cfg = os.path.join(base, "MyBooks", "calibre-config")
        cache = cache or os.path.join(base, "MyBooks", "calibre-cache")
    if not _usable_dir(cfg):
        fallback = os.path.join(tempfile.gettempdir(), "MyBooks", "calibre-config")
        if _usable_dir(fallback):
            cfg = fallback
            cache = cache or os.path.join(tempfile.gettempdir(), "MyBooks",
                                          "calibre-cache")
        else:
            raise RuntimeError(
                "calibre 配置目录不可写（%s），且临时目录回退也失败；"
                "请设置 SHIM_CALIBRE_CONFIG_DIR 到可写目录" % cfg)
    env["CALIBRE_CONFIG_DIRECTORY"] = cfg
    if cache and _usable_dir(cache):
        env["CALIBRE_CACHE_DIRECTORY"] = cache
    # calibre 的 commit/临时文件走系统 TEMP；受限环境下 TEMP 不可写同样会挂死，
    # 回退到配置目录旁的 tmp（生产环境下 TEMP 正常，不会触发）。
    tmp = (env.get("TEMP") or env.get("TMP") or tempfile.gettempdir())
    if not _usable_dir(tmp):
        fallback_tmp = os.path.join(os.path.dirname(cfg), "calibre-tmp")
        if _usable_dir(fallback_tmp):
            env["TEMP"] = env["TMP"] = env["TMPDIR"] = fallback_tmp
        else:
            raise RuntimeError(
                "calibre 临时目录不可写（%s），配置目录回退也失败" % tmp)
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
        # Phase 2 写通道：单写队列（进程内串行化）。所有写端点经 calibre-server
        # 执行，服务器 Cache 自身保持一致；write_seq 供读缓存感知外部写。
        self.write_lock = threading.RLock()
        self.write_seq = 0
        # 本地回环不走系统代理（企业代理/VPN 环境下 urllib 默认可能挂起）
        self._http_opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}))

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
            # 端口上已有 server（例：上个测试进程的残留/外部启动）→ 校验书库后复用
            try:
                st, data = self.http_raw("/ajax/library-info", timeout=2)
                if st == 200:
                    info = json.loads(data.decode("utf-8", "replace") or "{}")
                    lm = info.get("library_map") or {}
                    mine = None
                    for name, path in lm.items():
                        try:
                            same = os.path.normcase(os.path.abspath(path)) == \
                                os.path.normcase(self.library)
                        except Exception:
                            same = False
                        if same or name == self.lib_name:
                            mine = name
                            break
                    if mine is not None:
                        self._proc = None
                        self._external = True
                        return
                    # 端口被其它书库占用：钉死端口则报错，否则换端口重试
                    if os.environ.get("SHIM_SERVER_PORT"):
                        raise ChannelError(
                            "端口 %d 上已有其它书库的 calibre-server（%r），"
                            "拒绝复用以免读写错库" % (self.port, lm))
                    self.port = self._pick_port()
                    self.base_url = "http://127.0.0.1:%d" % self.port
            except ChannelError:
                raise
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
                handle = getattr(self, "_log_handle", None)
                if handle is not None:
                    try:
                        handle.close()
                    except Exception:
                        pass
                    self._log_handle = None
                if proc and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                # calibre-server --enable-local-write 是全局单实例（跨书库）：
                # 本进程内多个书库测试时，停掉其它库的 server 后重试一次。
                conflict = ("另一个" in tail or "another" in tail.lower()
                            or "another calibre program" in tail.lower())
                if conflict and not getattr(self, "_retried_conflict", False):
                    self._retried_conflict = True
                    _stop_other_servers(self)
                    return self.start_server(timeout)
                self._retried_conflict = False
                raise ChannelError(
                    "calibre-server 在 %ss 内未就绪（端口 %d）。日志尾部：\n%s"
                    % (timeout, self.port, tail))
            self._retried_conflict = False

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
        with self._http_opener.open(url, timeout=timeout) as r:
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
                "/ajax/search/%s?query=%s" % (_urlquote(self.lib_name, safe=""),
                                              urlquote(query)))
        except urllib.error.HTTPError:
            return []
        if st != 200:
            return []
        body = json.loads(data.decode("utf-8"))
        if isinstance(body, dict):  # 9.x: dict{book_ids}
            return list(body.get("book_ids") or [])
        return list(body or [])

    def ajax_book(self, book_id):
        return self.http_json("/ajax/book/%d/%s"
                              % (int(book_id),
                                 _urlquote(self.lib_name, safe="")))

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
                               env=_calibre_child_env(),
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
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

    # ---------- 写通道（Phase 2：calibre-server /cdb/* JSON 端点） ----------
    # 走服务器自己的 Cache 写（与 calibredb/GUI 同一条实现路径）：目录改名、
    # sort/author_sort 触发维护、FTS、封面/格式落盘语义全部由 calibre 保证。
    # 端点依据（7.6 源码 srv/cdb.py，9.6 实测一致）：
    #   POST /cdb/set-fields/{id}   {'changes': {...}}   → 逐字段 db.set_field
    #   POST /cdb/cmd/add/0         ['empty', metadata] → db.add_books 空书目
    #   POST /cdb/delete-books/{ids}                     → db.remove_books
    # JSON 编码沿用 calibre 的 CANARY 协议（datetime/set/Metadata 三种 wrapper）。

    def _write_headers(self):
        return {"Content-Type": "application/json", "Accept": "application/json"}

    def _write_post(self, path, payload, timeout=120):
        self.ensure_server()
        sep = "&" if "?" in path else "?"
        url = (self.base_url + path + sep + "library_id="
               + _urlquote(self.lib_name))
        data = json.dumps(payload, default=_json_enc).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST",
                                     headers=self._write_headers())
        try:
            with self._http_opener.open(req, timeout=timeout) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")
            raise ChannelError(
                "写端点 HTTP %s %s: %s" % (e.code, path, text[:600]))
        except urllib.error.URLError as e:
            raise ChannelError("写端点连接失败 %s: %s" % (path, e))
        try:
            ans = json.loads(body.decode("utf-8")) if body else None
        except ValueError:
            raise ChannelError("写端点返回非 JSON: %r" % body[:300])
        if isinstance(ans, dict) and ans.get("err"):
            raise ChannelError("calibre 写操作失败: %s\n%s"
                               % (ans.get("err"),
                                  (ans.get("tb") or "")[-1500:]))
        return ans

    def _note_write(self):
        with self.write_lock:
            self.write_seq += 1

    def cdb_cmd(self, cmd, args, timeout=120):
        """通用 /cdb/cmd/{cmd}/0 RPC（返回 result 段）。"""
        ans = self._write_post("/cdb/cmd/%s/0" % cmd, list(args),
                               timeout=timeout)
        if isinstance(ans, dict) and "result" in ans:
            return ans["result"]
        return ans

    def set_book_fields(self, book_id, changes, timeout=120):
        """单书多字段写（GUI 同款端点）。返回受影响 book_id 集合。"""
        ans = self._write_post(
            "/cdb/set-fields/%d" % int(book_id),
            {"changes": changes, "loaded_book_ids": [int(book_id)]},
            timeout=timeout)
        self._note_write()
        if isinstance(ans, dict):
            return {int(k) for k in ans}
        return {int(book_id)}

    def add_empty_book(self, mi_dict, timeout=180):
        """空书目创建（db.add_books 路径）。返回 (book_id, duplicate)。"""
        ans = self.cdb_cmd(
            "add", ["empty", {_SER_CANARY: 2, "v": mi_dict}], timeout=timeout)
        ids, duplicate = ans[0], bool(ans[1])
        if not ids:
            raise ChannelError("create_book_entry 未返回 book id")
        self._note_write()
        return int(ids[0]), duplicate

    def add_format_upload(self, book_id, fmt, data, timeout=180):
        """格式上载（base64 进 set-fields，GUI 同款通道）。"""
        payload = ("data:application/octet-stream;base64,"
                   + base64.b64encode(data).decode("ascii"))
        self.set_book_fields(
            book_id, {"added_formats": [{"ext": str(fmt).upper(),
                                         "data_url": payload}]},
            timeout=timeout)
        return True

    def remove_formats(self, book_id, fmts, timeout=120):
        self.set_book_fields(
            book_id, {"removed_formats": [str(f).upper() for f in fmts]},
            timeout=timeout)

    def delete_books(self, ids, timeout=180):
        csv = ",".join(str(int(i)) for i in ids)
        self._write_post("/cdb/delete-books/%s" % csv, None, timeout=timeout)
        self._note_write()

    # ---------- metadata.db 只读直连 ----------

    def _sql_uri(self):
        path = os.path.join(self.library, "metadata.db")
        p = path.replace("\\", "/")
        if p.startswith("//"):  # UNC：file://server/share/...
            return "file:" + _urlquote(p, safe="/:") + "?mode=ro"
        return "file:" + _urlquote(p, safe="/:") + "?mode=ro"

    def sql(self, query, args=()):
        conn = sqlite3.connect(self._sql_uri(), uri=True, timeout=5)
        try:
            return conn.execute(query, args).fetchall()
        finally:
            conn.close()

    def invalidate_rows(self):
        """行缓存由 DataCache 持有（每次 LibraryDatabase 实例化独立）；
        mybooks 建列后会重建 LibraryDatabase，故这里无需动作，仅留钩子。"""
        return

    def db_mtime(self):
        """metadata.db（含 WAL/SHM）的 mtime；写后缓存失效依据。"""
        best = 0.0
        for suffix in ("", "-wal", "-shm"):
            p = os.path.join(self.library, "metadata.db" + suffix)
            try:
                best = max(best, os.stat(p).st_mtime)
            except OSError:
                pass
        return best

    def load_prefs(self):
        prefs = {}
        for key, val in self.sql("SELECT key, val FROM preferences"):
            try:
                prefs[key] = json.loads(val) if isinstance(val, (str, bytes)) else val
            except Exception:
                prefs[key] = val
        return prefs

    def field_meta_all(self):
        """preferences.field_metadata 全量（标准+自定义+尾部，rec_index 为真值）。

        7.6 建列时 calibre 自己写这份布局；10 列时尾部槽位会整体后移。
        """
        fm = self.load_prefs().get("field_metadata") or {}
        return {str(k): v for k, v in fm.items() if isinstance(v, dict)}

    def effective_field_meta(self):
        """FieldMetadata 构建源：prefs 全量优先，缺失时回退重建的自定义列。"""
        return self.field_meta_all() or self.custom_field_meta()

    def custom_field_meta(self):
        """自定义列元数据（含 rec_index/colnum/datatype）。

        7.6（生产钉版）：db preferences 的 field_metadata 为唯一真值。
        9.x 升级库没有该键 → 从 custom_columns 表重建（含 series 的 _index 槽）。
        """
        full = self.field_meta_all()
        if full:
            return {k: v for k, v in full.items() if str(k).startswith("#")}
        try:
            rows = self.sql(
                "SELECT id, label, name, datatype, is_multiple, display "
                "FROM custom_columns ORDER BY label")
            has_pages = bool(self.sql(
                "SELECT 1 FROM pragma_table_info('books') WHERE name='pages'"))
        except sqlite3.Error:
            return {}
        out = {}
        rec = 22 if has_pages else 21
        for cid, label, name, datatype, is_multiple, display in rows:
            key = "#" + label
            try:
                disp = json.loads(display) if display else {}
            except Exception:
                disp = {}
            rec += 1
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
                "rec_index": rec,
                "search_terms": [key],
                "link_column": "value",
                "category_sort": "value",
                "colnum": int(cid),
            }
            if datatype == "series":
                rec += 1
                out[key + "_index"] = {
                    "kind": "field", "table": None, "column": None,
                    "datatype": "float", "display": {}, "is_category": False,
                    "is_csp": False, "is_custom": False, "is_editable": False,
                    "is_multiple": {}, "label": label + "_index", "name": "",
                    "rec_index": rec, "search_terms": [key + "_index"],
                    "link_column": None, "category_sort": None, "colnum": None,
                }
        return out

    def field_map(self):
        """FIELD_MAP：优先用 preferences 真值布局（rec_index 含尾部槽位）。

        键：标准/尾部字段名、自定义列 colnum(int)、自定义 series 的
        "<colnum>_index" 槽。prefs 缺失时回退：标准 22 + 自定义按 label 排序，
        series 列额外 +1，尾部 4 槽。
        """
        full = self.field_meta_all()
        out = {}
        if full:
            for key, meta in full.items():
                rec = meta.get("rec_index")
                if rec is None:
                    continue
                rec = int(rec)
                colnum = meta.get("colnum")
                if meta.get("is_custom") and colnum is not None:
                    out[int(colnum)] = rec
                elif key.startswith("#") and key.endswith("_index"):
                    base = full.get(key[:-6]) or {}
                    if base.get("colnum") is not None:
                        out["%d_index" % int(base["colnum"])] = rec
                else:
                    out[key] = rec
            return out
        out.update(STANDARD_FIELD_MAP)
        for meta in self.custom_field_meta().values():
            if meta.get("colnum") is None:
                continue
            out[int(meta["colnum"])] = int(meta["rec_index"])
        out.update(TAIL_FIELD_MAP)
        return out

    def row_len(self):
        fmap = self.field_map()
        return max(fmap.values()) + 1 if fmap else ROW_LEN

    # ---------- 行合成（calibre data.iterall() 等价物，行=定长 list，索引=rec_index） ----------

    def build_rows(self):
        custom = self.custom_field_meta()
        fmap = self.field_map()
        nrows = self.row_len()
        books = self.sql(
            "SELECT id, title, sort, timestamp, pubdate, uuid, series_index, "
            "author_sort, path, last_modified, has_cover FROM books ORDER BY id")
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

        # 自定义列 {colnum: {book: value}}（含 series 的 extra 索引）
        custom_values = {}
        custom_extras = {}
        for meta in custom.values():
            if meta.get("colnum") is None:
                continue
            colnum = int(meta["colnum"])
            custom_values[colnum] = self._custom_col_values(colnum)
            custom_extras[colnum] = self._custom_col_extra(colnum)

        rec = {k: v for k, v in fmap.items() if isinstance(k, str)}
        rows = []
        for (bid, title, sort, timestamp, pubdate, uuid, series_index,
             author_sort, path, last_modified, has_cover) in books:
            row = [None] * nrows
            row[rec["id"]] = bid
            row[rec["title"]] = title
            # calibre 行内 authors 以 "," 连接；作者名内部的逗号存为 "|"（管道约定）
            row[rec["authors"]] = ",".join(
                a.replace(",", "|") for a in authors_by_book.get(bid, []))
            row[rec["timestamp"]] = timestamp
            row[rec["size"]] = sizes_by_book.get(bid)
            row[rec["rating"]] = ratings_by_book.get(bid)
            row[rec["tags"]] = ",".join(tags_by_book.get(bid, []))
            row[rec["comments"]] = comments_by_book.get(bid)
            row[rec["series"]] = (series_by_book.get(bid) or [None])[0]
            row[rec["publisher"]] = (pubs_by_book.get(bid) or [None])[0]
            row[rec["series_index"]] = series_index
            row[rec["sort"]] = sort
            row[rec["author_sort"]] = author_sort
            row[rec["formats"]] = ",".join(fmts_by_book.get(bid, []))
            row[rec["path"]] = path
            row[rec["pubdate"]] = pubdate
            row[rec["uuid"]] = uuid
            # 真值：cover 行值来自 books.has_cover（不是文件存在性）
            row[rec["cover"]] = bool(has_cover)
            row[rec["au_map"]] = ""
            row[rec["last_modified"]] = last_modified
            row[rec["identifiers"]] = ",".join(ident_by_book.get(bid, []))
            row[rec["languages"]] = ",".join(langs_by_book.get(bid, []))
            for meta in custom.values():
                if meta.get("colnum") is None:
                    continue
                colnum = int(meta["colnum"])
                row[fmap[colnum]] = custom_values[colnum].get(bid)
                idx_key = "%d_index" % colnum
                if idx_key in fmap:
                    row[fmap[idx_key]] = custom_extras[colnum].get(bid)
            for name, val in (("ondevice", None), ("marked", None),
                              ("series_sort", ""), ("in_tag_browser", None)):
                if name in rec and rec[name] < nrows:
                    row[rec[name]] = val
            rows.append(row)
        return rows

    def _custom_cache_bucket(self):
        key = (self.db_mtime(), self.write_seq)
        if getattr(self, "_cc_key", None) != key:
            self._cc_key = key
            self._cc = {}
        return self._cc

    def _custom_col_values(self, colnum):
        """{book: value}，按表 schema 自动分支；按 (mtime, write_seq) 缓存。"""
        cache = self._custom_cache_bucket()
        if colnum in cache:
            return cache[colnum][0]
        table = f"custom_column_{colnum}"
        link = f"books_custom_column_{colnum}_link"
        values, extras = {}, {}
        try:
            cols = [c[1] for c in self.sql(f"PRAGMA table_info({table})")]
        except sqlite3.OperationalError:
            cache[colnum] = ({}, {})
            return cache[colnum][0]
        if "book" in cols:
            # 直存型：custom_column_N(id, book, value)
            try:
                for book, val in self.sql(
                        f"SELECT book, value FROM {table}"):
                    values[book] = val
            except sqlite3.OperationalError:
                pass
        else:
            # 链接型：custom_column_N(id, value[, link]) + books_custom_column_N_link(book, value, extra)
            try:
                rows = self.sql(
                    f"SELECT l.book, t.value, l.extra FROM {link} l "
                    f"JOIN {table} t ON t.id = l.value")
                for book, val, extra in rows:
                    values[book] = val
                    if extra is not None:
                        extras[book] = extra
            except sqlite3.OperationalError:
                try:
                    for book, val in self.sql(
                            f"SELECT l.book, t.value FROM {link} l "
                            f"JOIN {table} t ON t.id = l.value"):
                        values[book] = val
                except sqlite3.OperationalError:
                    pass
        cache[colnum] = (values, extras)
        return values

    def _custom_col_extra(self, colnum):
        """series 型自定义列的索引 {book: extra}。"""
        self._custom_col_values(colnum)
        return self._custom_cache_bucket().get(colnum, ({}, {}))[1]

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


def _stop_other_servers(keep):
    with _singleton_lock:
        chans = [c for c in _singletons.values() if c is not keep]
    for ch in chans:
        try:
            ch.stop_server()
        except Exception:
            pass


atexit.register(_stop_all_servers)
