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
    from ..._shim.channel import _calibre_child_env

    p = subprocess.run([_ebook_meta_bin()] + [str(a) for a in args],
                       capture_output=True, timeout=timeout,
                       stdin=subprocess.DEVNULL,
                       env=_calibre_child_env(),
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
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
        "author sort": "author_sort",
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


def _split_series(val):
    """'Series #1.5' → ('Series', 1.5)；无 index 时返回 (val, None)。"""
    import re

    m = re.match(r"^(.*?)(?:\s*#([0-9.]+))?$", str(val).strip())
    if not m:
        return str(val), None
    try:
        return m.group(1), (float(m.group(2)) if m.group(2) else None)
    except ValueError:
        return m.group(1), None


def _read_cover(stream_path):
    fd, cpath = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    try:
        rc, _out, _err = _run_ebook_meta(
            [stream_path, "--get-cover", cpath], timeout=60)
        if rc == 0 and os.path.exists(cpath) and os.path.getsize(cpath) > 0:
            with open(cpath, "rb") as f:
                return f.read() or None
    except Exception:
        pass
    finally:
        try:
            os.remove(cpath)
        except OSError:
            pass
    return None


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
        # ebook-meta 输出 'Name [sort]' 形态，去掉方括号里的排序串
        raw = fields["authors"]
        names = []
        import re

        for part in raw.split("&"):
            part = part.strip()
            m = re.match(r"^(.*?)\s*\[[^\]]*\]\s*$", part)
            names.append((m.group(1) if m else part).strip())
        mi.authors = [n for n in names if n]
    if "author_sort" in fields:
        mi.author_sort = fields["author_sort"]
    if "title_sort" in fields:
        mi.title_sort = fields["title_sort"]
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
                ident[k.strip().lower()] = v.strip()
        mi.identifiers = ident
    mi.comments = fields.get("comments")
    if "series" in fields:
        sname, sidx = _split_series(fields["series"])
        mi.series = sname
        mi.series_index = sidx
    if "pubdate" in fields:
        import datetime

        raw = fields["pubdate"]
        dt = None
        try:
            dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = datetime.datetime.strptime(raw[:10], "%Y-%m-%d")
            except ValueError:
                dt = None
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            mi.pubdate = dt
    cover = _read_cover(stream)
    if cover:
        mi.cover_data = ("jpeg", cover)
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
    if getattr(mi, "title_sort", None):
        args += ["--title-sort", mi.title_sort]
    authors = getattr(mi, "authors", None)
    if authors:
        args += ["--authors", authors_to_string(authors)]
    if getattr(mi, "series", None):
        args += ["--series", mi.series]
        if getattr(mi, "series_index", None) is not None:
            args += ["--index", mi.series_index]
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
