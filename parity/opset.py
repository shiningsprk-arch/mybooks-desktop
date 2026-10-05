# -*- coding: utf-8 -*-
"""对拍固定操作集（读路径 v1）。

两侧共用：
- WSL 录制器（真实 calibre 7.6 进程内）
- Windows 运行器（shim 门面 + calibre-server 通道）

每个 op 拿 ctx（含 db/legacy 门面、cache=new_api、fm=field_metadata、
惰性发现的 author1/tag1），返回 JSON-able。op 名即快照键，跑完后逐键 diff。

种子约定（fixture 脚本负责播种，opset 依赖这些确定性值）：
- 书 id=1 上有 #category=测试分类甲、#book_count=3、#book_type=1、rating=4
"""
from serialize import to_jsonable, norm_path

MI_FIELDS = [
    "title", "title_sort", "authors", "author_sort", "book_id", "uuid",
    "tags", "rating", "publisher", "comments", "languages", "identifiers",
    "series", "series_index", "pubdate", "timestamp", "last_modified",
]


def mi_to_json(mi):
    out = {}
    for f in MI_FIELDS:
        try:
            v = getattr(mi, f)
        except AttributeError:
            continue
        if f == "book_id" and (v is None or v < 0):
            continue
        out[f] = to_jsonable(v)
    return out


class Ctx:
    """运行上下文：惰性发现第一本书的作者/标签/格式，供动态查询用。"""

    def __init__(self, db, cache):
        self.db = db
        self.cache = cache
        self._mi1 = None
        self._author1 = None
        self._tag1 = None
        self._fmt1 = None
        self._all_ids = None

    @property
    def fm(self):
        return self.db.field_metadata

    @property
    def mi1(self):
        if self._mi1 is None:
            self._mi1 = self.db.get_metadata(1, index_is_id=True)
        return self._mi1

    @property
    def author1(self):
        if self._author1 is None:
            a = self.mi1.authors or ["Unknown"]
            self._author1 = a[0]
        return self._author1

    @property
    def tag1(self):
        if self._tag1 is None:
            t = self.mi1.tags or []
            self._tag1 = t[0] if t else "tag-none"
        return self._tag1

    @property
    def fmt1(self):
        if self._fmt1 is None:
            fmts = self.cache.formats(1) or []
            self._fmt1 = fmts[0] if fmts else "EPUB"
        return self._fmt1

    @property
    def all_ids(self):
        if self._all_ids is None:
            self._all_ids = self.cache.all_book_ids()
        return self._all_ids


def _reg(name, fn, note=""):
    return {"name": name, "fn": fn, "note": note}


def build_ops():
    ops = []

    def add(name, fn, note=""):
        ops.append(_reg(name, fn, note))

    # ---- field_metadata / prefs ----
    add("field_metadata", lambda c: to_jsonable(dict(c.fm)),
        "FieldMetadata 全量：形状与键名是 shim 读路径的地基")
    add("fm_sortable_field_keys", lambda c: to_jsonable(c.fm.sortable_field_keys()))
    add("db_prefs", lambda c: to_jsonable(dict(c.db.prefs)))

    # ---- get_data_as_dict（get_books 全部消费面）----
    add("gdad_all", lambda c: to_jsonable(c.db.get_data_as_dict()))
    add("gdad_ids3", lambda c: to_jsonable(c.db.get_data_as_dict(ids=[1, 2, 3])))

    # ---- Metadata / 同名书 ----
    add("get_metadata_1", lambda c: mi_to_json(c.db.get_metadata(1, index_is_id=True)))
    add("books_with_same_title_1",
        lambda c: to_jsonable(c.db.books_with_same_title(c.db.get_metadata(1, index_is_id=True))))

    # ---- legacy 读方法 ----
    add("get_custom_category", lambda c: to_jsonable(c.db.get_custom(1, label="category", index_is_id=True)))
    add("get_custom_dynamic_cover", lambda c: to_jsonable(c.db.get_custom(1, label="dynamic_cover", index_is_id=True)))
    add("get_custom_book_count", lambda c: to_jsonable(c.db.get_custom(1, label="book_count", index_is_id=True)))
    add("legacy_cover_1", lambda c: to_jsonable(c.db.cover(1, index_is_id=True)))
    add("legacy_cover_last_modified_1", lambda c: to_jsonable(c.db.cover_last_modified(1, index_is_id=True)))
    add("db_last_modified", lambda c: to_jsonable(c.db.last_modified()))
    add("legacy_formats_1", lambda c: to_jsonable(c.db.formats(1, index_is_id=True)))
    add("legacy_format_abspath_1",
        lambda c: norm_path(to_jsonable(c.db.format_abspath(1, c.fmt1, index_is_id=True))))

    # ---- legacy sort + sanitize ----
    def sort_desc(c):
        c.db.sort(field="timestamp", ascending=False)
        return [b["id"] for b in c.db.get_data_as_dict()]

    def sort_asc(c):
        c.db.sort(field="timestamp", ascending=True)
        return [b["id"] for b in c.db.get_data_as_dict()]

    add("sort_timestamp_desc_ids", sort_desc)
    add("sort_timestamp_asc_ids", sort_asc)
    add("sanitize_sort_fields",
        lambda c: {f: to_jsonable(c.db.data.sanitize_sort_field_name(f))
                   for f in ["title", "timestamp", "rating", "authors", "bogus", "#category", "series_index"]})

    # ---- search_getting_ids（base.search_for_books 通道）----
    add("sgi_empty", lambda c: to_jsonable(sorted(c.db.search_getting_ids("", "", sort_results=False, use_virtual_library=False))))
    add("sgi_rating4", lambda c: to_jsonable(sorted(c.db.search_getting_ids("rating:>=4", "", sort_results=False, use_virtual_library=False))))
    add("sgi_seed_category", lambda c: to_jsonable(sorted(c.db.search_getting_ids('#category:"=测试分类甲"', "", sort_results=False, use_virtual_library=False))))
    add("sgi_invalid", lambda c: to_jsonable(sorted(c.db.search_getting_ids("foo:::bar", "", sort_results=False, use_virtual_library=False))))

    # ---- new_api/cache 读 ----
    add("cache_all_book_ids", lambda c: to_jsonable(c.all_ids))
    add("cache_search_empty", lambda c: to_jsonable(c.cache.search("")))
    add("cache_search_rating", lambda c: to_jsonable(c.cache.search("rating:>=4")))
    add("cache_search_seed_int", lambda c: to_jsonable(c.cache.search("#book_count:>=1")))
    add("cache_search_for_books", lambda c: to_jsonable(c.cache.search_for_books("")))
    add("cache_get_item_id_rating", lambda c: to_jsonable(c.cache.get_item_id("rating", "4")))
    add("cache_get_item_id_author", lambda c: to_jsonable(c.cache.get_item_id("authors", c.author1)))
    add("cache_has_id", lambda c: [to_jsonable(c.cache.has_id(1)), to_jsonable(c.cache.has_id(99999))])
    add("cache_formats_1", lambda c: to_jsonable(c.cache.formats(1)))
    add("cache_get_categories", lambda c: to_jsonable(c.db.get_categories()))

    # ---- tag 精确搜索（动态取书1第一标签）----
    add("sgi_tag1", lambda c: to_jsonable(sorted(c.db.search_getting_ids('tags:"=%s"' % c.tag1, "", sort_results=False, use_virtual_library=False))))
    add("sgi_author1", lambda c: to_jsonable(sorted(c.db.search_getting_ids('authors:"=%s"' % c.author1, "", sort_results=False, use_virtual_library=False))))

    return ops


def run_ops(db, cache, library_root=None):
    """跑全部操作，返回 {op名: JSON-able}；单 op 失败记异常不中断。"""
    ctx = Ctx(db, cache)
    out = {"__meta__": {"op_count": len(build_ops())}}
    for op in build_ops():
        try:
            out[op["name"]] = op["fn"](ctx)
        except Exception as e:  # noqa: BLE001 —— 对拍要把异常本身当结果记录
            out[op["name"]] = {"__error__": type(e).__name__, "detail": str(e)[:300]}
    if library_root:
        from serialize import deep_norm_paths
        for k, v in out.items():
            out[k] = deep_norm_paths(v, library_root)
    return out
