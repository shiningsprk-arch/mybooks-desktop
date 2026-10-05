# -*- coding: utf-8 -*-
"""calibre.utils.localization：_/get_udc/lang_as_iso639_1。

_ 用 gettext 标准接口（桌面端按环境语言挂翻译，缺省恒等返回）；
get_udc 用户字符解码器——desktop 侧统一 UTF-8 优先，GBK/BIG5 兜底；
lang_as_iso639_1 按可观察口径：三位 ISO639-2 → 两位 ISO639-1，未知原样返回。
"""
import gettext as _gettext_module

_t = _gettext_module.NullTranslations()
_ngettext = _t.ngettext


def _(s):
    return _t.gettext(s)


def ngettext(singular, plural, n):
    return _ngettext(singular, plural, n)


def get_udc():
    return _UDC()


class _UDC:
    """用户字符解码器：utf-8 严格 → gbk → big5 → latin-1 链。"""

    def decode(self, data):
        for enc in ("utf-8", "gbk", "big5"):
            try:
                return data.decode(enc)
            except (UnicodeDecodeError, AttributeError):
                continue
        return data.decode("latin-1", "replace")

    def __call__(self, data):
        return self.decode(data)


_ISO639_2_TO_1 = {
    "zho": "zh", "chi": "zh", "eng": "en", "jpn": "ja", "kor": "ko",
    "rus": "ru", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de",
    "spa": "es", "ita": "it", "por": "pt", "bra": "pt", "nld": "nl",
    "dut": "nl", "pol": "pl", "tur": "tr", "swe": "sv", "nor": "no",
    "dan": "da", "fin": "fi", "ell": "el", "gre": "el", "heb": "he",
    "ara": "ar", "tha": "th", "vie": "vi", "ind": "id", "hun": "hu",
    "ces": "cs", "cze": "cs", "ron": "ro", "rum": "ro", "ukr": "uk",
}


def lang_as_iso639_1(lang_code):
    if not lang_code:
        return None
    lang_code = str(lang_code).lower()
    if len(lang_code) == 2:
        return lang_code
    return _ISO639_2_TO_1.get(lang_code)


def get_language(lang_code):
    return lang_code
