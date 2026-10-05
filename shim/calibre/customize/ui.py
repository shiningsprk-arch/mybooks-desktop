# -*- coding: utf-8 -*-
"""calibre.customize.ui：元数据插件注册面（读路径所需的最小注册表）。

configure_plugins()（mybooks main.py:224）消费：
- metadata_readers() → 带 .file_types 的插件列表
- can_set_metadata("djvu") → bool
- metadata_plugins({"identify"}) → 带 .name/.prefs 的插件（其中 Amazon.com 可设 prefs）
- disable_plugin/enable_plugin('TXT to TXTZ')
D 区完整插件化（对接 mybooks 自带 cbz_meta/djvu_meta/uvz_meta）Phase 2。
"""


class _Prefs(dict):
    pass


class _PluginBase:

    def __init__(self, name, file_types=None, capabilities=()):
        self.name = name
        self.file_types = file_types or []
        self.capabilities = set(capabilities)
        self.prefs = _Prefs()
        self.enabled = True

    @property
    def can_identify(self):
        return "identify" in self.capabilities

    @property
    def can_download_cover(self):
        return "cover" in self.capabilities

    @property
    def can_set_metadata(self):
        return "write" in self.capabilities


_PLUGINS = [
    _PluginBase("Amazon.com", capabilities=("identify", "cover")),
    _PluginBase("Google Books", capabilities=("identify", "cover")),
    _PluginBase("Douban Books", capabilities=("identify",)),
    _PluginBase("Open Library", capabilities=("identify", "cover")),
    _PluginBase("Comic Book metadata (cbz)", file_types=["cbz"],
                capabilities=("read", "write")),
    _PluginBase("DjVu metadata (djvu)", file_types=["djvu"],
                capabilities=("read", "write")),
    _PluginBase("UVZ metadata (uvz)", file_types=["uvz"],
                capabilities=("read", "write")),
    _PluginBase("TXT to TXTZ", file_types=["txt"], capabilities=()),
]

_DISABLED = set()


def all_metadata_plugins():
    return list(_PLUGINS)


def metadata_plugins(capabilities=None):
    caps = set(capabilities or ())
    out = []
    for p in _PLUGINS:
        if not p.enabled:
            continue
        if caps and not caps.issubset(p.capabilities):
            continue
        out.append(p)
    return out


def metadata_readers():
    return [p for p in _PLUGINS
            if p.enabled and p.file_types and "read" in p.capabilities]


def can_set_metadata(fmt):
    fmt = str(fmt).lower().lstrip(".")
    return any(fmt in p.file_types and "write" in p.capabilities
               for p in _PLUGINS if p.enabled)


def get_file_type_metadata(stream, ext, *args, **kwargs):
    """上传链读文件内嵌元数据——Phase 2 接 ebook-meta 桥；现返回空 Metadata。"""
    from ..ebooks.metadata.book.base import Metadata

    return Metadata()


def disable_plugin(name):
    _DISABLED.add(name)
    for p in _PLUGINS:
        if p.name == name:
            p.enabled = False


def enable_plugin(name):
    _DISABLED.discard(name)
    for p in _PLUGINS:
        if p.name == name:
            p.enabled = True
