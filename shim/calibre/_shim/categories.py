# -*- coding: utf-8 -*-
"""get_categories 等价物：Category 对象（slots）+ 分类字典构建。

真值依据（WSL 7.6 探针）：
- dict 键序：authors, languages, series, formats, publisher, rating, news,
  tags, identifiers, #自定义列（建列序）
- 条目 repr = f"{name}:{count}:{id}:{state}:{category}:{search_expression}"
- as_dict 含 is_hierarchical('')/is_editable(True)/is_searchable(True)/
  id_set(set)/avg_rating/sort/use_sort_as_name(False)/original_name/original_categories
- rating 条目 name 用 ★ 星号（★*(值/2)，与 diff 对拍校准）
"""
import datetime

from .channel import get_channel


class Category:

    __slots__ = ("name", "original_name", "id", "count", "state",
                 "is_hierarchical", "is_editable", "is_searchable", "id_set",
                 "avg_rating", "sort", "use_sort_as_name", "category",
                 "search_expression", "original_categories", "text")

    def __init__(self, name, category, id=None, count=0, sort=None,
                 id_set=None, avg_rating=None):
        self.name = name
        self.original_name = name
        self.id = id
        self.count = count
        self.state = 0
        self.is_hierarchical = False
        self.is_editable = True
        self.is_searchable = True
        self.id_set = id_set or set()
        self.avg_rating = avg_rating
        self.sort = sort if sort is not None else name
        self.use_sort_as_name = False
        self.category = category
        self.search_expression = None
        self.original_categories = None
        self.text = None

    def __repr__(self):
        return "%s:%s:%s:%s:%s:%s" % (
            self.name, self.count, self.id, self.state, self.category,
            self.search_expression)

    def as_dict(self):
        return {
            "name": self.name, "original_name": self.original_name,
            "id": self.id, "count": self.count, "state": self.state,
            "is_hierarchical": self.is_hierarchical,
            "is_editable": self.is_editable,
            "is_searchable": self.is_searchable, "id_set": self.id_set,
            "avg_rating": self.avg_rating, "sort": self.sort,
            "use_sort_as_name": self.use_sort_as_name,
            "category": self.category,
            "search_expression": self.search_expression,
            "original_categories": self.original_categories,
        }


# get_categories 的键序（7.6 真值；#开头自定义列按建列序追加在标准分类后）
_CATEGORY_KEY_ORDER = [
    "authors", "languages", "series", "formats", "publisher", "rating",
    "news", "tags", "identifiers", "ondevice", "search",
]


def get_categories(channel, field_metadata):
    ch = channel
    out = {}
    # 键序 = 7.6 真值：authors, languages, series, formats, publisher, rating,
    # news, tags, identifiers, #自定义列（colnum 序）
    out["authors"] = _category_from_table(
        ch, "authors", "authors", "books_authors_link", "author",
        with_avg_rating=True)
    out["languages"] = _category_from_table(
        ch, "languages", "languages", "books_languages_link", "lang_code")
    out["series"] = _category_from_table(
        ch, "series", "series", "books_series_link", "series")
    out["formats"] = _formats_category(ch)
    out["publisher"] = _category_from_table(
        ch, "publisher", "publishers", "books_publishers_link", "publisher")
    out["rating"] = _rating_category(ch)
    out["news"] = []
    out["tags"] = _category_from_table(
        ch, "tags", "tags", "books_tags_link", "tag")
    out["identifiers"] = _identifiers_category(ch)
    # 自定义列：只有 is_category 的列出现在 get_categories（int/comments 型缺席）
    customs = sorted(
        ((k, v) for k, v in field_metadata.custom_field_metadata().items()
         if v.get("is_category")),
        key=lambda kv: kv[1]["colnum"])
    for key, meta in customs:
        out[key] = _custom_category(ch, key, meta)
    return out


def _identifiers_category(ch):
    """identifiers 分类：按 scheme 计数，条目 id=None（7.6 真值）。"""
    try:
        rows = ch.sql(
            "SELECT type, COUNT(DISTINCT book) FROM identifiers GROUP BY type")
    except Exception:
        return []
    items = []
    for scheme, count in rows:
        id_sets = {bid for bid, in ch.sql(
            "SELECT DISTINCT book FROM identifiers WHERE type=?", (scheme,))}
        items.append(Category(scheme, "identifiers", id=None, count=count,
                              sort=scheme, id_set=id_sets))
    return items


def _category_from_table(ch, category, table, link_table, fk_col,
                         with_avg_rating=False):
    from .channel import get_channel as _gc  # noqa: F401
    from ..utils.icu import sort_key as _sk

    try:
        rows = ch.sql(
            f"SELECT t.id, t.name, COUNT(DISTINCT l.book) FROM {table} t "
            f"JOIN {link_table} l ON l.{fk_col} = t.id "
            f"GROUP BY t.id")
    except Exception:
        return []
    avg = {}
    if with_avg_rating:
        try:
            for aid, avg_val in ch.sql(
                    "SELECT l.author, AVG(r.rating)/2.0 FROM books_authors_link l "
                    "JOIN books_ratings_link br ON br.book = l.book "
                    "JOIN ratings r ON r.id = br.rating GROUP BY l.author"):
                avg[aid] = avg_val
        except Exception:
            avg = {}
    id_sets = {}
    try:
        for aid, bid in ch.sql(
                f"SELECT {fk_col}, book FROM {link_table}"):
            id_sets.setdefault(aid, set()).add(bid)
    except Exception:
        pass
    items = []
    for tid, name, count in rows:
        # calibre 作者名管道约定：表内存 |，展示转回 ,
        display = name.replace("|", ",") if category == "authors" else name
        items.append(Category(display, category, id=tid, count=count,
                              sort=display, id_set=id_sets.get(tid),
                              avg_rating=avg.get(tid)))
    # 真值：条目按 ICU collation 次序（shim 用 sort_key 兜底，CJK 次序为已知差异）
    items.sort(key=lambda it: _sk(it.sort))
    return items


def _rating_category(ch):
    try:
        rows = ch.sql(
            "SELECT r.id, r.rating, COUNT(l.book) FROM ratings r "
            "JOIN books_ratings_link l ON l.rating = r.id GROUP BY r.id")
    except Exception:
        return []
    items = []
    for rid, value, count in rows:
        stars = int(value // 2)
        name = "\u2605" * stars
        id_sets = {bid for bid, in ch.sql(
            "SELECT book FROM books_ratings_link WHERE rating=?", (rid,))}
        items.append(Category(name, "rating", id=rid, count=count, sort=name,
                              id_set=id_sets))
    return items


def _formats_category(ch):
    try:
        rows = ch.sql(
            "SELECT d.format, COUNT(DISTINCT d.book) FROM data d "
            "GROUP BY d.format ORDER BY d.format")
    except Exception:
        return []
    items = []
    for fmt, count in rows:
        id_sets = {bid for bid, in ch.sql(
            "SELECT DISTINCT book FROM data WHERE format=?", (fmt,))}
        # 真值：formats 条目 id=None
        items.append(Category(fmt, "formats", id=None, count=count, sort=fmt,
                              id_set=id_sets))
    return items


def _custom_category(ch, key, meta):
    colnum = int(meta["colnum"])
    table = f"custom_column_{colnum}"
    link = f"books_custom_column_{colnum}_link"
    try:
        rows = ch.sql(
            f"SELECT t.id, t.value, COUNT(l.book) FROM {table} t "
            f"JOIN {link} l ON l.value = t.id GROUP BY t.id ORDER BY t.value")
    except Exception:
        return []
    items = []
    for tid, value, count in rows:
        id_sets = {bid for bid, in ch.sql(
            f"SELECT book FROM {link} WHERE value=?", (tid,))}
        items.append(Category(value, key, id=tid, count=count, sort=value,
                              id_set=id_sets))
    return items
