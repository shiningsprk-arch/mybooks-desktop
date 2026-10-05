# -*- coding: utf-8 -*-
"""calibre.db.backend：DB（PATH_LIMIT/WINDOWS_RESERVED_NAMES/prefs/conn）。

mybooks 用法（main.py / base.py）：
- DB(options.with_library) → .prefs["expire_old_trash_after"] 读写
- DB.PATH_LIMIT（Windows=239）、WINDOWS_RESERVED_NAMES（大写集合）
- cache.backend.conn.get(sql) → 裸 SQL 直查（tags/books_*_link/custom_column_N 等）
"""
from .._shim.channel import get_channel
from .._shim.prefs import PrefsFacade

WINDOWS_RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + ["COM%d" % i for i in range(1, 10)]
    + ["LPT%d" % i for i in range(1, 10)]
)


class ConnBridge:
    """裸 SQL 只读桥（mybooks base.py 的 conn.get(sql) 契约）。"""

    def __init__(self, channel):
        self._ch = channel

    def get(self, sql, args=()):
        return self._ch.sql(sql, args)

    def get_create_sql(self, *a, **kw):  # pragma: no cover - 写路径 Phase 2
        raise NotImplementedError("shim Phase 2")


class DB:

    PATH_LIMIT = 239  # Windows；7.6 非 frozen Windows 口径

    def __init__(self, library_path, *args, **kwargs):
        self.channel = get_channel(library_path)
        self.library_path = self.channel.library
        self.prefs = PrefsFacade(self.channel)

    @property
    def conn(self):
        return ConnBridge(self.channel)

    @property
    def field_metadata(self):
        from .._shim.fieldmeta import FieldMetadata

        return FieldMetadata(self.channel.custom_field_meta())
