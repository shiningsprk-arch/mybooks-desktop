# -*- coding: utf-8 -*-
"""calibre.ebooks.metadata.book.base：Metadata POJO。

mybooks 消费面：属性读（title/authors/tags/rating/...）、create_book_entry(mi)、
books_with_same_title(mi)。只实现观察到的字段 + 宽容 __getattr__。
"""
import datetime


class Metadata:

    def __init__(self, title=None, authors=(), other=None, template_cache=None):
        self.title = title or _("(Unknown)")
        self.authors = list(authors) if authors and not isinstance(authors, str) \
            else ([authors] if isinstance(authors, str) and authors else [])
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

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return None

    def get(self, key, default=None):
        return getattr(self, key, default) if hasattr(self, key) else default

    @property
    def all_field_keys(self):
        return tuple(k for k in self.__dict__ if not k.startswith("_"))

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
