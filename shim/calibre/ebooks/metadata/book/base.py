# -*- coding: utf-8 -*-
"""calibre.ebooks.metadata.book.base：Metadata POJO。

mybooks 消费面（v4.8 实际调用）：
- 属性读（title/authors/tags/rating/...）、`set("字段", 值)`、
  `smart_update(other, replace_metadata=)`、`is_null(field)`、`deepcopy()`、
  `cover_data` 二元组、`get(key, default)`。
- 真 calibre 对未定义属性抛 AttributeError；这里用显式可空白名单保持该语义
  （避免 hasattr 恒真破坏调用方判断）。
"""
import copy
import datetime

_NULLABLE_FIELDS = {
    "title", "title_sort", "authors", "author_sort", "tags", "rating",
    "publisher", "comments", "languages", "identifiers", "series",
    "series_index", "pubdate", "timestamp", "last_modified", "uuid", "path",
    "book_id", "cover_data", "application_id", "user_metadata",
    "isbn", "author_map", "link_maps", "category_urls", "user_categories",
    "main_format", "other_formats", "format_metadata", "pages",
}


class Metadata:

    def __init__(self, title=None, authors=(), other=None, template_cache=None):
        self.title = title or _("(Unknown)")
        if isinstance(authors, str):
            self.authors = [authors] if authors else []
        else:
            self.authors = list(authors or [])
        self.author_sort = None
        self.title_sort = None
        self.tags = []
        self.rating = None
        self.publisher = None
        self.comments = None
        self.languages = []
        self.identifiers = {}
        self.series = None
        self.series_index = None
        self.pubdate = None
        self.timestamp = datetime.datetime.now(datetime.timezone.utc)
        self.last_modified = datetime.datetime.now(datetime.timezone.utc)
        self.uuid = None
        self.path = None
        self.book_id = None
        self.cover_data = (None, None)
        self.application_id = None

    # ---- 属性语义 ----

    def __getattr__(self, name):
        if name in _NULLABLE_FIELDS:
            return None
        raise AttributeError(name)

    def get(self, key, default=None):
        try:
            value = getattr(self, key)
        except AttributeError:
            return default
        return default if value is None else value

    def __contains__(self, key):
        try:
            getattr(self, key)
            return True
        except AttributeError:
            return False

    @property
    def all_field_keys(self):
        return tuple(self.__dict__.keys())

    @property
    def isbn(self):
        return (self.identifiers or {}).get("isbn") or ""

    # ---- calibre 方法面 ----

    def set(self, key, value):
        """calibre Metadata.set：isbn 落 identifiers，series 传 (name, idx) 时拆开。"""
        if key == "isbn":
            if not self.identifiers:
                self.identifiers = {}
            if value:
                self.identifiers["isbn"] = value
            else:
                self.identifiers.pop("isbn", None)
            return True
        if key == "series" and isinstance(value, (tuple, list)):
            if value:
                self.series = value[0]
                self.series_index = value[1] if len(value) > 1 else None
            else:
                self.series = None
                self.series_index = None
            return True
        if key == "title_sort":
            self.title_sort = value
            return True
        setattr(self, key, value)
        return True

    def smart_update(self, other, replace_metadata=False):
        """用 other 的非空字段更新 self（calibre 语义近似）：
        - replace_metadata=True：other 有值就覆盖；
        - 否则仅当 self 字段为空时填充；
        - 多值字段（tags/languages/identifiers）做并集。
        """
        if other is None:
            return
        multi = {"tags": list, "languages": list, "identifiers": dict}
        for field in ("title", "title_sort", "authors", "author_sort",
                      "tags", "rating", "publisher", "comments", "languages",
                      "identifiers", "series", "series_index", "pubdate",
                      "timestamp", "last_modified"):
            try:
                value = getattr(other, field)
            except AttributeError:
                continue
            if value is None or value == [] or value == {} or value == "":
                continue
            current = getattr(self, field, None)
            if field in multi:
                if current is None:
                    setattr(self, field, copy.copy(value))
                else:
                    try:
                        if isinstance(current, list):
                            merged = list(current)
                            for item in value:
                                if item not in merged:
                                    merged.append(item)
                            setattr(self, field, merged)
                        elif isinstance(current, dict):
                            merged = dict(current)
                            merged.update(value)
                            setattr(self, field, merged)
                    except Exception:
                        setattr(self, field, value)
                continue
            if replace_metadata or current is None:
                setattr(self, field, value)

    def is_null(self, field):
        """calibre Metadata.is_null：字段为空/未设置。"""
        try:
            value = getattr(self, field)
        except AttributeError:
            return True
        return value is None or value == "" or value == [] or value == {}

    def deepcopy(self, only_cover=False, only_other=False):
        """calibre Metadata.deepcopy：完整拷贝（封面数据按引用拷）。"""
        mi = Metadata(self.title, list(self.authors))
        for key, value in self.__dict__.items():
            if only_cover and key != "cover_data":
                continue
            if only_other and key == "cover_data":
                continue
            try:
                setattr(mi, key, copy.copy(value))
            except Exception:
                setattr(mi, key, value)
        return mi

    # ---- 兼容占位 ----

    def format_field(self, key, series_with_index=True):
        return None, False

    def to_html(self):
        return "<p>%s</p>" % (self.comments or "")

    def __str__(self):
        return "%s by %s" % (self.title, " & ".join(self.authors or []))

    def __repr__(self):
        return "Metadata(%r, %r)" % (self.title, self.authors)


def _(s):
    return s
