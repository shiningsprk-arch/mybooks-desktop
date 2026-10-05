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

    @property
    def field_metadata(self):
        if self._fm is None:
            from .._shim.fieldmeta import FieldMetadata

            self._fm = FieldMetadata(self._ch.custom_field_meta())
        return self._fm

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
