# -*- coding: utf-8 -*-
"""calibre.db.cache：Cache（new_api）读路径门面。

注意：真 calibre 7.6 的 Cache **没有** search_for_books——故意不实现，
保持 mybooks meta.py 该分支在两侧同样 AttributeError（对拍一致性）。
写方法（set_field/remove_formats/rename_items）Phase 2 接 calibredb 远程通道。
"""
from .._shim.categories import get_categories
from .._shim.channel import get_channel
from .backend import DB


class FieldHandle:
    """cache.fields.get('#label') → .table（folder_helper 契约）。"""

    def __init__(self, table):
        self.table = table


class CustomTable:
    """id_map: value_id→值；col_book_map: value_id→(book_ids)。"""

    def __init__(self, id_map, col_book_map):
        self.id_map = id_map
        self.col_book_map = col_book_map


class Cache:

    def __init__(self, channel):
        self._ch = channel
        self.backend = DB(channel.library)
        self._fm = None
        self._rows = None
        self._rows_mtime = -1.0

    @property
    def field_metadata(self):
        if self._fm is None:
            from .._shim.fieldmeta import FieldMetadata

            self._fm = FieldMetadata(self._ch.custom_field_meta())
        return self._fm

    def _ensure_rows(self):
        mtime = self._ch.db_mtime()
        if self._rows is None or mtime != self._rows_mtime:
            self._rows = self._ch.build_rows()
            self._rows_mtime = mtime
        return self._rows

    def _value_for(self, row, name):
        """按 FIELD_MAP/rec_index 取行内值；datetime 字段转 aware datetime。"""
        meta = self.field_metadata.get(name)
        if meta is None:
            raise KeyError(name)
        rec = meta.get("rec_index")
        if rec is None:
            return None
        value = row[rec] if rec < len(row) else None
        if meta.get("datatype") == "datetime" and value is not None:
            from ..utils.date import parse_date

            return parse_date(value)
        return value

    def field_for(self, name, book_id, default_value=None):
        fmap = self._ch.field_map()
        for row in self._ensure_rows():
            if row[fmap["id"]] == int(book_id):
                try:
                    return self._value_for(row, name)
                except KeyError:
                    return default_value
        return default_value

    def all_field_for(self, name, book_ids=None, default_value=None):
        fmap = self._ch.field_map()
        want = set(int(i) for i in book_ids) if book_ids is not None else None
        out = {}
        for row in self._ensure_rows():
            bid = row[fmap["id"]]
            if want is not None and bid not in want:
                continue
            try:
                out[bid] = self._value_for(row, name)
            except KeyError:
                out[bid] = default_value
        return out

    def get_id_map(self, field):
        """{book_id: value}（calibre Cache.get_id_map 口径，scan_service 标题索引用）。"""
        return self.all_field_for(field)

    def all_field_names(self):
        return list(self.field_metadata.keys())

    def last_modified(self):
        from ..utils.date import parse_date

        rows = self._ch.sql("SELECT MAX(last_modified) FROM books")
        return parse_date(rows[0][0]) if rows and rows[0][0] else None

    def format_abspath(self, book_id, fmt, index_is_id=False, **kwargs):
        return self.legacy().format_abspath(book_id, fmt, index_is_id=index_is_id)

    def get_metadata(self, book_id, index_is_id=True, get_cover=False, **kwargs):
        db = self.legacy()
        return db.get_metadata(book_id, index_is_id=index_is_id,
                               get_cover=get_cover, **kwargs)

    def legacy(self):
        from .legacy import LibraryDatabase

        return LibraryDatabase(self._ch.library)

    @property
    def fields(self):
        return _FieldsView(self._ch)

    # ---- 搜索 ----

    def search(self, query, *args, **kwargs):
        self._ch.ensure_server()
        return set(self._ch.ajax_search(query or ""))

    def all_book_ids(self):
        return {bid for (bid,) in self._ch.sql("SELECT id FROM books")}

    def get_item_id(self, category, name):
        """items 表查 id。rating 的怪 TypeError 与真 calibre 7.6 一致。"""
        if category == "rating":
            # 真值：get_item_id("rating", "4") → TypeError: 8 is not a unicode string
            raise TypeError("%d is not a unicode string" % (int(name) * 2))
        table, link = _category_tables(category, self.field_metadata)
        if table is None:
            return None
        col = "lang_code" if category == "languages" else "name"
        if category.startswith("#"):
            col = "value"
        rows = self._ch.sql(
            "SELECT id FROM %s WHERE %s=?" % (table, col), (str(name),))
        return rows[0][0] if rows else None

    def get_categories(self, *args, **kwargs):
        return get_categories(self._ch, self.field_metadata)

    # ---- 书级 ----

    def has_id(self, book_id):
        rows = self._ch.sql("SELECT 1 FROM books WHERE id=?", (int(book_id),))
        return bool(rows)

    def formats(self, book_id, *args, **kwargs):
        rows = self._ch.sql(
            "SELECT format FROM data WHERE book=? ORDER BY id", (int(book_id),))
        return [r[0] for r in rows]

    # ---- 启动期行为（mybooks main.py add_meta_in_calibre 走 new_api） ----

    def create_custom_column(self, label=None, name=None, datatype=None,
                             is_multiple=False, *args, **kwargs):
        """真 calibre 远程不可建列（spike 实测）——停服走本地 calibredb，再刷新 fm。"""
        label = str(label).lstrip("#")
        self._ch.create_custom_column_local(label, name, datatype, is_multiple)
        self._fm = None
        self._ch.invalidate_rows()

    # ---- 写路径（Phase 2） ----

    def set_field(self, *a, **kw):
        raise NotImplementedError("shim 写路径 Phase 2")

    def remove_formats(self, *a, **kw):
        raise NotImplementedError("shim 写路径 Phase 2")

    def rename_items(self, *a, **kw):
        raise NotImplementedError("shim 写路径 Phase 2")


def _category_tables(category, fm):
    """(主表, 链接表)；自定义列走 custom_column_N。"""
    std = {
        "authors": ("authors", "books_authors_link"),
        "publisher": ("publishers", "books_publishers_link"),
        "publishers": ("publishers", "books_publishers_link"),
        "series": ("series", "books_series_link"),
        "tags": ("tags", "books_tags_link"),
        "languages": ("languages", "books_languages_link"),
        "rating": ("ratings", "books_ratings_link"),
    }
    if category in std:
        return std[category]
    if category.startswith("#") and category in fm:
        colnum = int(fm[category]["colnum"])
        return (f"custom_column_{colnum}", f"books_custom_column_{colnum}_link")
    return (None, None)


class _FieldsView:

    def __init__(self, channel):
        self._ch = channel

    def get(self, key):
        if not str(key).startswith("#") or key not in self._ch.custom_field_meta():
            return None
        meta = self._ch.custom_field_meta()[key]
        colnum = int(meta["colnum"])
        direct, exists = self._ch.custom_col_tables(colnum)
        if not exists:
            return None
        if direct:
            # 直存型：custom_column_N(id, book, value)
            rows = self._ch.sql(
                f"SELECT id, book, value FROM custom_column_{colnum}")
            col_book_map = {}
            for rid, book, val in rows:
                col_book_map.setdefault(rid, []).append(book)
            table = CustomTable({rid: val for rid, book, val in rows},
                                col_book_map)
            return FieldHandle(table)
        # 链接型
        try:
            id_map = {vid: val for vid, val in self._ch.sql(
                f"SELECT id, value FROM custom_column_{colnum}")}
        except Exception:
            id_map = {}
        try:
            pairs = self._ch.sql(
                f"SELECT value, book FROM books_custom_column_{colnum}_link")
        except Exception:
            pairs = []
        col_book_map = {}
        for value_id, book in pairs:
            col_book_map.setdefault(value_id, []).append(book)
        return FieldHandle(CustomTable(id_map, col_book_map))
