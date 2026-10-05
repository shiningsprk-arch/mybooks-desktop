# -*- coding: utf-8 -*-
"""对拍序列化协议：把 calibre API 返回的任意对象转成可 diff 的 JSON。

两侧（WSL 真实 calibre / Windows shim）必须用同一套规则，否则 diff 噪声淹没信号。
路径归一化：反斜杠→斜杠、剥掉书库根前缀（相对化），两侧库目录不同但内部结构相同。
"""
import datetime
import hashlib


def to_jsonable(obj, library_root=None, _depth=0):
    if _depth > 8:
        return {"__truncated__": "depth"}
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, bytes):
        return {"__bytes__": {"md5": hashlib.md5(obj).hexdigest(), "size": len(obj)}}
    if isinstance(obj, datetime.datetime):
        return {"__dt__": obj.isoformat()}
    if isinstance(obj, datetime.date):
        return {"__date__": obj.isoformat()}
    if isinstance(obj, (set, frozenset)):
        items = [to_jsonable(x, library_root, _depth + 1) for x in obj]
        try:
            return {"__set__": sorted(items, key=lambda x: (x is None, str(x)))}
        except TypeError:
            return {"__set__": sorted((str(x) for x in items))}
    if isinstance(obj, dict):
        return {
            str(k): to_jsonable(v, library_root, _depth + 1) for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(x, library_root, _depth + 1) for x in obj]
    if isinstance(obj, str):  # pragma: no cover - isinstance str 上面已返回
        return obj
    # 一般对象：走 __dict__，过滤下划线私货
    d = getattr(obj, "__dict__", None)
    if d is not None:
        return {
            "__obj__": type(obj).__name__,
            **{
                k: to_jsonable(v, library_root, _depth + 1)
                for k, v in d.items()
                if not k.startswith("_")
            },
        }
    return repr(obj)


def norm_path(p, library_root=None):
    """路径归一：反斜杠→/，剥库根前缀。library_root 传 None 则只做分隔符归一。"""
    if not isinstance(p, str):
        return p
    s = p.replace("\\", "/")
    if library_root:
        root = library_root.replace("\\", "/").rstrip("/") + "/"
        if s.startswith(root):
            s = s[len(root):]
    return s


def deep_norm_paths(x, library_root):
    """对已 jsonable 的结构递归归一路径字符串。"""
    if isinstance(x, dict):
        return {k: deep_norm_paths(v, library_root) for k, v in x.items()}
    if isinstance(x, list):
        return [deep_norm_paths(v, library_root) for v in x]
    if isinstance(x, str):
        # 只归一看起来像绝对路径的字符串
        if (":" in x[:3] or x.startswith("/")) and ("/" in x or "\\" in x):
            return norm_path(x, library_root)
        return x
    return x
