# -*- coding: utf-8 -*-
"""calibre.ebooks.metadata.book.base：Metadata POJO。

mybooks 消费面（v4.8 实际调用 + Phase 2 写路径需要）：
- 属性读（title/authors/tags/rating/...）、`set(field, val, extra=)`、
  `smart_update(other, replace_metadata=)`、`is_null(field)`、`deepcopy()`、
  `cover_data` 二元组、`get(key, default)`；
- 自定义列：user_metadata 字典（get/set_user_metadata、get_all_user_metadata、
  get_extra），`mi.set('#label', val, extra=)` / `mi.get('#label')` 语义与真值一致；
- 标识符：get_identifiers/set_identifiers + isbn 属性走 identifiers。
真 calibre 对未定义属性抛 AttributeError；这里用显式可空白名单保持该语义。
"""
import copy
import datetime

_NULLABLE_FIELDS = {
    "title", "title_sort", "authors", "author_sort", "author_sort_map", "tags",
    "rating", "publisher", "comments", "languages", "identifiers", "series",
    "series_index", "pubdate", "timestamp", "last_modified", "uuid", "path",
    "book_id", "id", "cover", "cover_data", "has_cover", "format_metadata",
    "formats", "application_id", "user_metadata", "isbn", "author_map",
    "link_maps", "category_urls", "user_categories", "main_format",
    "other_formats", "pages",
}

# 真值 NULL_VALUES（is_null 判定用；title/author_sort 的 Unknown 视为空）
_NULL_VALUES = {
    "title": "Unknown", "author_sort": "Unknown", "language": "und",
    "tags": [], "identifiers": {}, "languages": [], "authors": ["Unknown"],
    "author_sort_map": {}, "cover_data": (None, None), "user_metadata": {},
    "user_categories": {}, "link_maps": {}, "device_collections": [],
}


def _(s):
    return s


class Metadata:

    def __init__(self, title=None, authors=(), other=None, template_cache=None):
        self.title = title or _("Unknown")
        if isinstance(authors, str):
            self.authors = [authors] if authors else []
        else:
            self.authors = list(authors or [])
        self.author = list(self.authors)
        self.author_sort = None
        self.author_sort_map = {}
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
        self.id = None
        self.cover = None
        self.cover_data = (None, None)
        self.has_cover = ""
        self.format_metadata = {}
        self.formats = None
        self.application_id = None
        self.user_metadata = {}

    # ---- 属性语义 ----

    def __getattr__(self, name):
        # 仅在常规属性查找失败时调用
        um = self.__dict__.get("user_metadata") or {}
        if name in um:
            return um[name].get("#value#")
        if name.startswith("#") and name.endswith("_index"):
            base = name[:-6]
            if base in um:
                return um[base].get("#extra#")
        if name in _NULLABLE_FIELDS:
            return None
        raise AttributeError(name)

    def get(self, key, default=None):
        """真值：仅属性不存在时返回 default；值存在但为 None 时返回 None。"""
        try:
            return getattr(self, key)
        except AttributeError:
            return default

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

    @isbn.setter
    def isbn(self, val):
        """真值：isbn 是 top-level identifier，赋值直接写 identifiers。"""
        if not isinstance(self.__dict__.get("identifiers"), dict):
            self.identifiers = {}
        if val:
            self.identifiers["isbn"] = val
        else:
            self.identifiers.pop("isbn", None)

    @property
    def language(self):
        """真值：language = languages[0]，空为 'und'。"""
        langs = self.__dict__.get("languages") or []
        return langs[0] if langs else "und"

    @language.setter
    def language(self, val):
        if val and str(val).lower() != "und":
            self.languages = [val]
        else:
            self.languages = []

    # ---- calibre 方法面 ----

    def set(self, key, val, extra=None):
        """calibre Metadata.set：isbn→identifiers、series 元组拆分、
        user_metadata 键写 #value#/#extra#。"""
        value = val
        if key in self.user_metadata:
            self.user_metadata[key]["#value#"] = value
            self.user_metadata[key]["#extra#"] = extra
            return True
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
        - 多值字段（tags/languages/identifiers）做并集。"""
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
        """calibre Metadata.is_null：未知/假值/空值（title=Unknown 也算空）。"""
        try:
            val = getattr(self, field)
        except AttributeError:
            return True
        try:
            return not val or val == _NULL_VALUES.get(field)
        except Exception:
            return val is None

    def deepcopy(self, only_cover=False, only_other=False):
        """calibre Metadata.deepcopy：完整拷贝（封面数据按引用拷）。"""
        mi = Metadata(self.title, list(self.authors))
        for key, value in self.__dict__.items():
            if only_cover and key != "cover_data":
                continue
            if only_other and key == "cover_data":
                continue
            if key == "user_metadata":
                mi.user_metadata = copy.deepcopy(value)
                continue
            try:
                setattr(mi, key, copy.copy(value))
            except Exception:
                setattr(mi, key, value)
        return mi

    # ---- 自定义列 ----

    def set_user_metadata(self, field, metadata):
        if field is None or not str(field).startswith("#"):
            raise AttributeError("Custom field name %r must begin with '#'"
                                 % (field,))
        if metadata is None:
            return
        m = dict(metadata)
        if "#value#" not in m:
            if m.get("datatype") == "text" and m.get("is_multiple"):
                m["#value#"] = []
            else:
                m["#value#"] = None
        self.user_metadata[field] = m

    def set_all_user_metadata(self, metadata):
        if metadata is None:
            return
        um = {}
        for key, meta in metadata.items():
            m = dict(meta)
            if "#value#" not in m:
                if m.get("datatype") == "text" and m.get("is_multiple"):
                    m["#value#"] = []
                else:
                    m["#value#"] = None
            um[key] = m
        self.user_metadata = um

    def get_user_metadata(self, field, make_copy):
        m = self.user_metadata.get(field)
        if m is None:
            return None
        return copy.deepcopy(m) if make_copy else m

    def get_all_user_metadata(self, make_copy):
        if not make_copy:
            return self.user_metadata
        return copy.deepcopy(self.user_metadata)

    def get_extra(self, field, default=None):
        m = self.user_metadata.get(field)
        if m is None:
            raise AttributeError(
                "Metadata object has no attribute named: " + repr(field))
        return m.get("#extra#", default)

    def custom_field_keys(self):
        return iter(self.user_metadata)

    # ---- 标识符 ----

    def get_identifiers(self):
        return copy.deepcopy(self.identifiers or {})

    def set_identifiers(self, identifiers):
        cleaned = {str(k).lower(): v for k, v in (identifiers or {}).items()
                   if k and v}
        self.identifiers = cleaned

    def set_identifier(self, typ, val):
        typ = str(typ or "").lower()
        if not typ:
            return
        self.identifiers.pop(typ, None)
        if val:
            self.identifiers[typ] = val

    def has_identifier(self, typ):
        return typ in (self.identifiers or {})

    # ---- 兼容占位 ----

    def format_field(self, key, series_with_index=True):
        return None, False

    def to_html(self):
        return "<p>%s</p>" % (self.comments or "")

    def __str__(self):
        return "%s by %s" % (self.title, " & ".join(self.authors or []))

    def __repr__(self):
        return "Metadata(%r, %r)" % (self.title, self.authors)
