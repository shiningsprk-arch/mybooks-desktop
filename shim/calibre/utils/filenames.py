# -*- coding: utf-8 -*-
"""calibre.utils.filenames：ascii_filename / ascii_text（文件名安全化）。

语义锚点：非 ASCII 字符折叠为 ASCII 近似或删除；替换 Windows 保留名/非法字符；
ascii_filename 结果用于磁盘文件名，ascii_text 用于路径段以外的场景。
clean-room 按可观察行为重写：NFKD 分解 + 去组合符 + 常见映射 + 保底 _。
"""
import re
import unicodedata

_BAD_FS_CHARS = re.compile(r'[\\/:*?"<>|]+')
_LEADING_DOTS = re.compile(r"^[.\s]+")
_TRAILING_DOTS = re.compile(r"[.\s]+$")


def _strip_to_ascii(s):
    s = unicodedata.normalize("NFKD", s)
    out = []
    for ch in s:
        if ord(ch) < 128:
            out.append(ch)
        else:
            try:
                name = unicodedata.name(ch)
                part = name.split()[0].lower()
                if len(part) == 1 and part.isalnum():
                    out.append(part)
            except ValueError:
                pass
    return "".join(out)


def ascii_text(x):
    x = str(x)
    x = _strip_to_ascii(x)
    x = _BAD_FS_CHARS.sub("_", x)
    return x


def ascii_filename(x):
    x = str(x)
    x = _strip_to_ascii(x)
    x = _BAD_FS_CHARS.sub("_", x)
    x = _LEADING_DOTS.sub("", x)
    x = _TRAILING_DOTS.sub("", x)
    if x.upper() in {"CON", "PRN", "AUX", "NUL"} | {
        "COM%d" % i for i in range(1, 10)} | {"LPT%d" % i for i in range(1, 10)}:
        x += "_"
    return x or "_"
