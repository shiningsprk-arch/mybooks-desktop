# -*- coding: utf-8 -*-
"""calibre.ebooks.metadata：fmt_sidx / check_isbn / authors_to_string。"""


def fmt_sidx(val, fmt="%.2f", is_multiple=False, join=", ", max=10000.0):
    """series_index 显示格式化：整数不带小数，浮点按 fmt。"""
    if val is None:
        return ""
    try:
        f = float(val)
    except (TypeError, ValueError):
        return str(val)
    if f == int(f) and f < max:
        return "%d" % int(f)
    return fmt % f


def _isbn13_checksum_ok(digits):
    total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(digits[:12]))
    return (10 - total % 10) % 10 == int(digits[12])


def _isbn10_checksum_ok(digits):
    total = 0
    for i, ch in enumerate(digits[:9]):
        total += int(ch) * (10 - i)
    total += 10 if digits[9] in "Xx" else int(digits[9])
    return total % 11 == 0


def check_isbn(isbn):
    """校验并归一 ISBN（去连字符/空格）；无效返回 None。"""
    if not isbn:
        return None
    isbn = str(isbn).replace("-", "").replace(" ", "")
    if not isbn:
        return None
    if len(isbn) == 13 and isbn.isdigit():
        return isbn if _isbn13_checksum_ok(isbn) else None
    if len(isbn) == 10 and isbn[:-1].isdigit() and (isbn[-1].isdigit() or isbn[-1] in "Xx"):
        return isbn if _isbn10_checksum_ok(isbn) else None
    return None


def authors_to_string(authors):
    """作者列表 → 'A & B' 形态（calibre 惯例 & 分隔）。"""
    if isinstance(authors, str):
        return authors
    return " & ".join(authors or [])


def string_to_authors(author_string):
    if not author_string:
        return []
    return [a.strip() for a in author_string.split("&") if a.strip()]
