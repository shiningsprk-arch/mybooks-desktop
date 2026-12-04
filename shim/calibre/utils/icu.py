# -*- coding: utf-8 -*-
"""calibre.utils.icu 等价物（无 pyicu 时的 Python 兜底，风险登记簿既定项）。

ICU 排序键与 Python collation 对 CJK/重音的次序不同——已列入风险登记簿
「icu sort_key 语义差」，对拍时按已知差异白名单处理。
"""
import unicodedata


def sort_key(s):
    if s is None:
        return b""
    if isinstance(s, bytes):
        return s
    return unicodedata.normalize("NFC", str(s)).casefold().encode("utf-8", "replace")


def lower(s):
    """calibre.utils.icu.lower：ICU 小写（无 ICU 时用 casefold 兜底）。"""
    if s is None:
        return ""
    return unicodedata.normalize("NFC", str(s)).casefold()


def collator():
    return None


def primary_sort_key(s):
    return sort_key(s)


def latin_sort_key(s):
    return sort_key(s)


def english_sort_key(s):
    return sort_key(s)


def lang_as_iso639_1_missing():
    return None
