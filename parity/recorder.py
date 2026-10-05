# -*- coding: utf-8 -*-
"""WSL 侧录制器：真实 calibre 7.6 进程内跑固定操作集，输出 JSON 真值快照。

用法（WSL 内）：
  PARITY_LIBRARY=~/mb-parity/library76 \
  PARITY_OUT=/mnt/c/.../_spike-lib/parity/recorder76.json \
  ~/tbvenv/bin/python parity/recorder.py
"""
import json
import os
import sys


def main():
    library = os.environ.get("PARITY_LIBRARY")
    if not library:
        sys.exit("需要 PARITY_LIBRARY 环境变量（WSL 侧夹具书库路径）")
    out_path = os.environ.get("PARITY_OUT")
    if not out_path:
        sys.exit("需要 PARITY_OUT 环境变量（快照输出路径，gitignored 目录）")
    library = os.path.expanduser(library)

    # 与 mybooks main.py init_calibre() 相同的挂载方式（apt calibre 布局）
    sys.path.insert(0, "/usr/lib/calibre")
    sys.resources_location = "/usr/share/calibre"
    sys.extensions_location = "/usr/lib/calibre/calibre/plugins"
    sys.executables_location = "/usr/bin"
    sys.system_plugins_location = "/usr/share/calibre"

    from calibre.db.legacy import LibraryDatabase  # noqa: E402

    print(f"[recorder] 打开 {library}")
    db = LibraryDatabase(library)
    try:
        cache = db.new_api
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import opset  # noqa: E402

        result = opset.run_ops(db, cache, library_root=library)
        result["__meta__"]["calibre_version"] = "7.6.0"
        result["__meta__"]["side"] = "recorder"
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
        errors = [k for k, v in result.items() if isinstance(v, dict) and "__error__" in v]
        print(f"[recorder] 写 {out_path}（{len(result) - 1} 个操作，{len(errors)} 个异常）")
        if errors:
            for k in errors:
                v = result[k]
                print(f"  !! {k}: {v['__error__']}: {v['detail'][:160]}")
    finally:
        try:
            db.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
