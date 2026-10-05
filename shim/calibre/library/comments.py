# -*- coding: utf-8 -*-
"""calibre.library.comments：comments_to_html（clean-room：纯文本/半结构化 → HTML）。

语义锚点（mybooks OPDS/详情页消费）：输入是用户简介（可能已是 HTML 片段）；
真 calibre 对纯文本按空行分段、单换行 <br />、包 <p>；已是 HTML 则原样保留。
实现按可观察行为：检测 '<' 标签特征 → 已是 HTML 原样返回；否则分段包裹。
"""
import re

_TAG_RE = re.compile(r"<\s*[a-zA][^>]*>")


def comments_to_html(comments, orig=None):
    if not comments:
        return ""
    c = str(comments)
    if _TAG_RE.search(c):
        return c  # 已含 HTML 标签：按真行为原样透传
    parts = re.split(r"\n\s*\n", c.strip())
    out = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        body = part.replace("\n", "<br />")
        out.append("<p>%s</p>" % _esc_min(body))
    return "\n".join(out)


def _esc_min(s):
    return s.replace("&", "&amp;")
