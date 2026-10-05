# -*- coding: utf-8 -*-
"""calibre.ebooks.metadata.opf2：metadata_to_opf（干净房重写，OPF2 输出）。"""

from .. import authors_to_string, fmt_sidx

_OPF_TMPL = """<?xml version='1.0' encoding='utf-8'?>
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
%s%s</metadata>
"""


def metadata_to_opf(mi, default_lang=None, stream=None):
    parts = []
    title = getattr(mi, "title", None) or "(Unknown)"
    parts.append('  <dc:title>%s</dc:title>\n' % _esc(title))
    authors = getattr(mi, "authors", None) or []
    for i, a in enumerate(authors):
        parts.append('  <dc:creator opf:role="aut" opf:file-as="%s">%s</dc:creator>\n'
                     % (_esc(getattr(mi, "author_sort", None) or a), _esc(a)))
    if getattr(mi, "publisher", None):
        parts.append('  <dc:publisher>%s</dc:publisher>\n' % _esc(mi.publisher))
    comments = getattr(mi, "comments", None)
    if comments:
        parts.append('  <dc:description>%s</dc:description>\n' % _esc(comments))
    for tag in getattr(mi, "tags", None) or []:
        parts.append('  <dc:subject>%s</dc:subject>\n' % _esc(tag))
    pubdate = getattr(mi, "pubdate", None)
    if pubdate is not None:
        parts.append('  <dc:date opf:event="publication">%s</dc:date>\n'
                     % pubdate.strftime("%Y-%m-%d"))
    lang = None
    langs = getattr(mi, "languages", None) or []
    if langs:
        lang = langs[0]
    elif default_lang:
        lang = default_lang
    if lang:
        parts.append('  <dc:language>%s</dc:language>\n' % _esc(lang))
    for k, v in (getattr(mi, "identifiers", None) or {}).items():
        parts.append('  <dc:identifier opf:scheme="%s">%s</dc:identifier>\n'
                     % (_esc(k), _esc(v)))
    series = getattr(mi, "series", None)
    if series:
        idx = getattr(mi, "series_index", None)
        parts.append('  <meta name="calibre:series" content="%s"/>\n' % _esc(series))
        parts.append('  <meta name="calibre:series_index" content="%s"/>\n'
                     % _esc(fmt_sidx(idx)))
    rating = getattr(mi, "rating", None)
    if rating:
        parts.append('  <meta name="calibre:rating" content="%s"/>\n'
                     % float(rating / 2.0))
    cover = getattr(mi, "cover", None)
    if cover:
        parts.append('  <meta name="cover" content="%s"/>\n' % _esc(cover))
    xml = _OPF_TMPL % ("".join(parts), "")
    if stream is not None:
        data = xml.encode("utf-8")
        if hasattr(stream, "write"):
            stream.write(data)
        else:
            stream.write(bytes(data))
        return stream
    return xml


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))
