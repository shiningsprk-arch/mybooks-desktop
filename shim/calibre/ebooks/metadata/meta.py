# -*- coding: utf-8 -*-
"""calibre.ebooks.metadata.meta：get_metadata/set_metadata → ebook-meta.exe 桥（B 区）。

Spike 实测：ebook-meta 全 CLI 可用（epub/txt/fb2 get 318-365ms；set round-trip 624ms；
--comments/--date 选项名；fb2 lang/isbn 不落盘——由 mybooks supplement_fb2_fields 兜）。
"""
import os
import subprocess
import tempfile

from .. import authors_to_string, string_to_authors
from .book.base import Metadata


def _ebook_meta_bin():
    from ..._shim.channel import find_calibre_bin

    p = os.path.join(find_calibre_bin(), "ebook-meta.exe")
    return p if os.path.exists(p) else "ebook-meta"


def _run_ebook_meta(args, timeout=120):
    p = subprocess.run([_ebook_meta_bin()] + [str(a) for a in args],
                       capture_output=True, timeout=timeout)
    return (p.returncode,
            p.stdout.decode("utf-8", "replace"),
            p.stderr.decode("utf-8", "replace"))


def _parse_get_output(text):
    """ebook-meta 文本输出 → 字段 dict（本地化标签不可靠，按行 'K : V' 宽容解析）。"""
    fields = {}
    key_map = {
        "title": "title", "title sort": "title_sort", "author(s)": "authors",
        "publisher": "publisher", "tags": "tags", "series": "series",
        "languages": "languages", "rating": "rating", "published": "pubdate",
        "identifiers": "identifiers", "comments": "comments",
    }
    for line in text.splitlines():
        if ":" not in line:
            continue
        k, _, v = line.partition(":")
        k = k.strip().lower()
        v = v.strip()
        if k in key_map and v:
            fields[key_map[k]] = v
    return fields


def get_metadata(stream, stream_type="", use_libmspack=True,
                 use_libprs_metadata=True, **kwargs):
    """返回 Metadata；stream 支持路径或 file-like（落临时文件走 CLI）。"""
    if hasattr(stream, "read"):
        fd, path = tempfile.mkstemp(suffix="." + (stream_type or "bin").lstrip("."))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(stream.read())
            return get_metadata(path, stream_type)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
    rc, out, err = _run_ebook_meta([stream])
    if rc != 0:
        raise ValueError("ebook-meta failed: %s" % err[:300])
    fields = _parse_get_output(out)
    mi = Metadata(fields.get("title"))
    if "authors" in fields:
        mi.authors = string_to_authors(fields["authors"])
    if "publisher" in fields:
        mi.publisher = fields["publisher"]
    if "tags" in fields:
        mi.tags = [t.strip() for t in fields["tags"].split(",") if t.strip()]
    if "languages" in fields:
        mi.languages = [l.strip() for l in fields["languages"].split(",") if l.strip()]
    if "rating" in fields:
        try:
            mi.rating = float(fields["rating"].split(" ")[0]) * 2
        except ValueError:
            mi.rating = None
    if "identifiers" in fields:
        ident = {}
        for part in fields["identifiers"].split(","):
            if ":" in part:
                k, v = part.split(":", 1)
                ident[k.strip()] = v.strip()
        mi.identifiers = ident
    mi.comments = fields.get("comments")
    mi.series = fields.get("series")
    return mi


def set_metadata(stream, mi, stream_type=None):
    """写元数据；stream 为路径（file-like 先落临时文件）。"""
    if hasattr(stream, "read"):
        fd, path = tempfile.mkstemp(suffix="." + (stream_type or "bin").lstrip("."))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(stream.read())
            return set_metadata(path, mi, stream_type)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
    args = [stream]
    if getattr(mi, "title", None):
        args += ["--title", mi.title]
    authors = getattr(mi, "authors", None)
    if authors:
        args += ["--authors", authors_to_string(authors)]
    if getattr(mi, "tags", None):
        args += ["--tags", ",".join(mi.tags)]
    if getattr(mi, "rating", None):
        args += ["--rating", str(int(round(mi.rating / 2)))]
    if getattr(mi, "publisher", None):
        args += ["--publisher", mi.publisher]
    if getattr(mi, "languages", None):
        args += ["--language", mi.languages[0]]
    ident = getattr(mi, "identifiers", None) or {}
    if ident.get("isbn"):
        args += ["--isbn", ident["isbn"]]
    if getattr(mi, "pubdate", None):
        args += ["--date", mi.pubdate.strftime("%Y-%m-%d")]
    if getattr(mi, "comments", None):
        args += ["--comments", mi.comments]
    cover = getattr(mi, "cover_data", (None, None)) or (None, None)
    if cover[1]:
        cfd, cpath = tempfile.mkstemp(suffix="." + (cover[0] or "jpg"))
        try:
            with os.fdopen(cfd, "wb") as f:
                f.write(cover[1])
            args += ["--cover", cpath]
            rc, out, err = _run_ebook_meta(args)
        finally:
            try:
                os.remove(cpath)
            except OSError:
                pass
    else:
        rc, out, err = _run_ebook_meta(args)
    if rc != 0:
        raise ValueError("ebook-meta set failed: %s" % err[:300])
