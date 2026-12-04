# -*- coding: utf-8 -*-
"""calibre.db.legacy：LibraryDatabase 读路径门面。

get_data_as_dict 从合成行构建（顺序 = data 行序，sort() 后保持一致）；
搜索走 calibre-server ajax（表达式原样透传）。
datetime 真值语义：行内 UTC 字符串 → gdad 本地时区 aware；get_metadata UTC aware。
"""
import datetime
import os

from .._shim.categories import get_categories
from .._shim.channel import get_channel
from .._shim.datacache import DataCache
from .._shim.fieldmeta import FieldMetadata
from .._shim.prefs import PrefsFacade
from .backend import DB
from .cache import Cache


def _parse_dt(s):
    if s is None:
        return None
    if isinstance(s, datetime.datetime):
        return s
    try:
        return datetime.datetime.fromisoformat(str(s).replace(" ", "T", 1))
    except ValueError:
        return None


class LibraryDatabase:

    def __init__(self, library_path, *args, **kwargs):
        self.channel = get_channel(library_path)
        self.library_path = self.channel.library
        self.prefs = PrefsFacade(self.channel)
        self.field_metadata = FieldMetadata(self.channel.custom_field_meta())
        self.backend = DB(library_path)
        self.data = DataCache(self.channel)
        self._cache = None
        self.search_restriction = ""

    # ---- new_api ----

    @property
    def new_api(self):
        if self._cache is None:
            self._cache = Cache(self.channel)
        return self._cache

    FIELD_MAP = property(lambda self: self.channel.field_map())

    # ---- get_data_as_dict（get_books 消费契约）----

    def get_data_as_dict(self, ids=None, *args, **kwargs):
        fmap = self.channel.field_map()
        custom = self.channel.custom_field_meta()
        self.data._ensure_rows()
        idx = fmap["id"]
        rows = self.data._rows
        if ids is not None:
            want = set(int(i) for i in ids)
            rows = [r for r in rows if r[idx] in want]
        lib = self.library_path
        out = []
        for row in rows:
            bid = row[idx]
            path = row[fmap["path"]]
            fmts = [f for f in (row[fmap["formats"]] or "").split(",") if f]
            names = dict(self.channel.sql(
                "SELECT format, name FROM data WHERE book=?", (bid,)))
            d = {}
            d["id"] = bid
            d["title"] = row[fmap["title"]]
            d["sort"] = row[fmap["sort"]]
            authors = row[fmap["authors"]]
            d["authors"] = [a.replace("|", ",") for a in authors.split(",")
                            ] if authors else []
            d["author_sort"] = row[fmap["author_sort"]]
            d["publisher"] = row[fmap["publisher"]]
            d["comments"] = row[fmap["comments"]]
            tags = row[fmap["tags"]]
            d["tags"] = tags.split(",") if tags else []
            d["series"] = row[fmap["series"]]
            d["series_index"] = row[fmap["series_index"]]
            d["rating"] = row[fmap["rating"]]
            ident = row[fmap["identifiers"]]
            d["identifiers"] = ident or None  # 空串→None（7.6 真值）
            isbn = ""
            for part in (ident or "").split(","):
                if ":" in part and part.split(":", 1)[0] == "isbn":
                    isbn = part.split(":", 1)[1]
            d["isbn"] = isbn
            d["languages"] = row[fmap["languages"]] or None
            d["timestamp"] = _local(_parse_dt(row[fmap["timestamp"]]))
            d["pubdate"] = _local(_parse_dt(row[fmap["pubdate"]]))
            d["last_modified"] = _local(_parse_dt(row[fmap["last_modified"]]))
            d["uuid"] = row[fmap["uuid"]]
            d["size"] = row[fmap["size"]]
            # 真 calibre gdad 的 cover/fmt_* 是**绝对路径**（对拍归一化掩盖了这点，
            # mybooks UniversalBookDownload/Formatter 直接 os.path.isfile 使用）
            cover_abs = os.path.join(lib, path, "cover.jpg")
            d["cover"] = cover_abs if row[fmap["cover"]] else None
            rel_paths = []
            for f in fmts:
                name = names.get(f)
                if name:
                    rel_paths.append("%s/%s.%s" % (path, name, f.lower()))
            abs_paths = [os.path.join(lib, rel.replace("/", os.sep))
                         for rel in rel_paths]
            d["formats"] = abs_paths
            d["available_formats"] = fmts
            for f, ab in zip(fmts, abs_paths):
                d["fmt_" + f.lower()] = ab
            # 自定义列：int colnum 键（全部出现，空为 None）
            for key, meta in custom.items():
                colnum = int(meta["colnum"])
                d[colnum] = row[int(meta["rec_index"])]
            out.append(d)
        return out

    # ---- Metadata / 同名 ----

    def has_id(self, book_id):
        return self.new_api.has_id(book_id)

    # ---- 统计面（_library_stats 消费；真 calibre legacy 同名方法） ----

    def count(self):
        rows = self.channel.sql("SELECT COUNT(*) FROM books")
        return rows[0][0] if rows else 0

    def _names(self, table, column="name"):
        try:
            return [r[0] for r in self.channel.sql(
                "SELECT %s FROM %s ORDER BY %s" % (column, table, column))]
        except Exception:
            return []

    def all_authors(self):
        return self._names("authors")

    def all_tags(self):
        return self._names("tags")

    def all_publishers(self):
        return self._names("publishers")

    def all_series(self):
        return self._names("series")

    def all_languages(self):
        try:
            return [r[0] for r in self.channel.sql(
                "SELECT lang_code FROM languages ORDER BY lang_code")]
        except Exception:
            return []

    def get_metadata(self, book_id, index_is_id=False, get_cover=False, **kwargs):
        from ..ebooks.metadata.book.base import Metadata

        bid = int(book_id) if index_is_id else self._id_from_index(book_id)
        rows = self.data.row_for(bid)
        if rows is None:
            raise ValueError("No book with id %d" % bid)
        fmap = self.channel.field_map()
        mi = Metadata(rows[fmap["title"]])
        raw_authors = rows[fmap["authors"]]
        mi.authors = ([a.replace("|", ",") for a in raw_authors.split(",")]
                      if raw_authors else [])
        mi.author_sort = rows[fmap["author_sort"]]
        mi.title_sort = rows[fmap["sort"]]
        tags = rows[fmap["tags"]]
        mi.tags = tags.split(",") if tags else []
        mi.rating = rows[fmap["rating"]]
        mi.publisher = rows[fmap["publisher"]]
        mi.comments = rows[fmap["comments"]]
        mi.languages = (rows[fmap["languages"]].split(",")
                        if rows[fmap["languages"]] else [])
        ident = {}
        for part in (rows[fmap["identifiers"]] or "").split(","):
            if ":" in part:
                k, v = part.split(":", 1)
                ident[k] = v
        mi.identifiers = ident
        mi.series = rows[fmap["series"]]
        mi.series_index = rows[fmap["series_index"]]
        mi.pubdate = _parse_dt(rows[fmap["pubdate"]])
        if mi.pubdate is not None:
            mi.pubdate = mi.pubdate.replace(microsecond=0)
        mi.timestamp = _parse_dt(rows[fmap["timestamp"]])
        if mi.timestamp is not None:
            mi.timestamp = mi.timestamp.replace(microsecond=0)
        mi.last_modified = _parse_dt(rows[fmap["last_modified"]])
        if mi.last_modified is not None:
            mi.last_modified = mi.last_modified.replace(microsecond=0)
        mi.uuid = rows[fmap["uuid"]]
        mi.path = rows[fmap["path"]]
        # 真值：get_metadata 不回填 book_id（7.6 行为，保持一致）
        mi.book_id = None
        if get_cover:
            from ..utils.mimetype import guess_type

            data = self.cover(bid, index_is_id=True)
            if data:
                fmt = guess_type("x.jpg")
                mi.cover_data = ("jpeg", data)
        return mi

    def books_with_same_title(self, mi):
        title = getattr(mi, "title", None)
        if not title:
            return set()
        self.channel.ensure_server()
        return set(self.channel.ajax_search('title:"=%s"' % title))

    # ---- legacy 读方法 ----

    def get_custom(self, book_id, label=None, num=None, index_is_id=False,
                   *args, **kwargs):
        if label is None and num is None:
            raise ValueError("Need a lookup name or index")
        custom = self.channel.custom_field_meta()
        if label is None:
            label = [k for k, v in sorted(custom.items(),
                                          key=lambda kv: kv[1]["colnum"])
                     if v["colnum"] == num][0].lstrip("#")
        key = "#" + str(label).lstrip("#")
        meta = custom.get(key)
        if meta is None:
            return None
        values = self.channel._custom_col_values(int(meta["colnum"]))
        return values.get(int(book_id))

    def cover(self, book_id, index_is_id=False):
        row = self.data.row_for(int(book_id))
        if row is None:
            return None
        fmap = self.channel.field_map()
        if not row[fmap["cover"]]:
            return None
        p = os.path.join(self.library_path, row[fmap["path"]], "cover.jpg")
        try:
            with open(p, "rb") as f:
                return f.read()
        except OSError:
            return None

    def cover_last_modified(self, book_id, index_is_id=False):
        row = self.data.row_for(int(book_id))
        if row is None:
            return None
        fmap = self.channel.field_map()
        p = os.path.join(self.library_path, row[fmap["path"]], "cover.jpg")
        try:
            return datetime.datetime.fromtimestamp(
                os.stat(p).st_mtime, tz=datetime.timezone.utc)
        except OSError:
            return None

    def last_modified(self):
        rows = self.channel.sql("SELECT MAX(last_modified) FROM books")
        dt = _parse_dt(rows[0][0]) if rows and rows[0][0] else None
        return dt or datetime.datetime(101, 1, 1, tzinfo=datetime.timezone.utc)

    def sizeof_format(self, book_id, fmt, index_is_id=False):
        """单格式字节数（BookFormatter.get_files 消费）。"""
        rows = self.channel.sql(
            "SELECT uncompressed_size FROM data WHERE book=? AND format=?",
            (int(book_id), str(fmt).upper()))
        return rows[0][0] if rows else 0

    def formats(self, book_id, index_is_id=False):
        fmts = self.new_api.formats(int(book_id))
        return ",".join(fmts) if fmts else None

    def format_abspath(self, book_id, fmt, index_is_id=False):
        rows = self.channel.sql(
            "SELECT b.path, d.name FROM books b JOIN data d ON d.book=b.id "
            "WHERE b.id=? AND d.format=?", (int(book_id), str(fmt)))
        if not rows:
            return None
        path, name = rows[0]
        return os.path.join(self.library_path, path, "%s.%s" % (name, str(fmt).lower()))

    def search_getting_ids(self, search_text, search_restriction="",
                           sort_results=False, use_virtual_library=False):
        self.channel.ensure_server()
        q = (search_text or "").strip()
        restriction = (search_restriction or "").strip()
        if restriction:
            q = (q + " " + restriction).strip()
        return set(self.channel.ajax_search(q))

    def get_books_for_category(self, category, item_id):
        from .cache import _category_tables

        table, link = _category_tables(category, self.field_metadata)
        if table is None:
            return set()
        fk = {"authors": "author", "publisher": "publisher", "tags": "tag",
              "series": "series", "rating": "rating",
              "languages": "lang_code"}.get(category, "value")
        try:
            rows = self.channel.sql(
                f"SELECT book FROM {link} WHERE {fk}=?", (item_id,))
        except Exception:
            return set()
        return {r[0] for r in rows}

    def get_categories(self, *args, **kwargs):
        return get_categories(self.channel, self.field_metadata)

    def sort(self, field, ascending=True):
        from ..library.caches import SortKeyGenerator

        gen = SortKeyGenerator([(field, not ascending)],
                               self.field_metadata, self, self.prefs)
        self.data._ensure_rows()
        self.data._rows.sort(key=gen)

    # ---- 启动期行为 ----

    def create_custom_column(self, label=None, name=None, datatype=None,
                             is_multiple=False, *args, **kwargs):
        """真 calibre 远程不可建列（spike 实测）——停服走本地 calibredb，再刷新 fm。"""
        label = str(label).lstrip("#")
        self.channel.create_custom_column_local(label, name, datatype,
                                                is_multiple)
        self.field_metadata = FieldMetadata(self.channel.custom_field_meta())
        self.data.invalidate()

    # ---- 写路径占位（Phase 2） ----

    def set_metadata(self, *a, **kw):
        raise NotImplementedError("shim 写路径 Phase 2")

    def delete_book(self, *a, **kw):
        raise NotImplementedError("shim 写路径 Phase 2")

    def add_format(self, *a, **kw):
        raise NotImplementedError("shim 写路径 Phase 2")

    def import_book(self, *a, **kw):
        raise NotImplementedError("shim 写路径 Phase 2")

    def create_book_entry(self, *a, **kw):
        raise NotImplementedError("shim 写路径 Phase 2")

    def set_tags(self, *a, **kw):
        raise NotImplementedError("shim 写路径 Phase 2")

    def close(self):
        pass

    def _id_from_index(self, idx):
        raise ValueError("shim 只支持 index_is_id=True")


def _local(dt):
    """gdad 日期口径：本地时区 aware + 微秒截断（7.6 真值）。
    用固定偏移避免 Windows 对远古日期 astimezone() 的 OSError（年 101 哨兵）。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(_LOCAL_FIXED).replace(microsecond=0)


import time as _time

_off = -_time.timezone
if _time.daylight and _time.localtime().tm_isdst:
    _off += 3600
_LOCAL_FIXED = datetime.timezone(datetime.timedelta(seconds=_off))
