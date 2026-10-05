# -*- coding: utf-8 -*-
"""prefs 门面：读以 metadata.db preferences 表为准，写落 sidecar 覆盖层。

config_calibre() 会写 trash 过期 prefs——不直写 calibre 的 db（避免与
calibre-server 的写窗口竞争），sidecar 在读时覆盖同名键。
"""
import json
import os

OVERRIDES = ".shim-prefs-overrides.json"


class PrefsFacade(dict):
    """dict 子类：支持 in/[]/赋值；加载时 db preferences + sidecar 覆盖。"""

    def __init__(self, channel):
        super().__init__()
        self._ch = channel
        self.reload()

    def _sidecar_path(self):
        return os.path.join(self._ch.library, OVERRIDES)

    def reload(self):
        super().clear()
        self.update(self._ch.load_prefs())
        path = self._sidecar_path()
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    self.update(json.load(f))
            except Exception:
                pass

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        overrides = {}
        path = self._sidecar_path()
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    overrides = json.load(f)
            except Exception:
                overrides = {}
        overrides[key] = value
        with open(path, "w", encoding="utf-8") as f:
            json.dump(overrides, f, ensure_ascii=False)

    def set(self, key, value):
        self[key] = value

    def get(self, key, default=None):
        return dict.get(self, key, default)
