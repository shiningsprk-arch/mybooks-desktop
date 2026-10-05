# -*- coding: utf-8 -*-
"""Windows 侧运行器：shim 门面跑同一份操作集，输出与录制器同构 JSON。

用法（Windows）：
  set PARITY_LIBRARY=C:\...\_spike-lib\library76
  set PARITY_OUT=C:\...\_spike-lib\parity\shim.json
  python parity\runner.py
"""
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIM = os.path.join(REPO, "shim")
sys.path.insert(0, SHIM)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import opset  # noqa: E402
from calibre.db.legacy import LibraryDatabase  # noqa: E402


def main():
    library = os.environ.get("PARITY_LIBRARY")
    if not library:
        sys.exit("需要 PARITY_LIBRARY（Windows 侧夹具书库路径）")
    out_path = os.environ.get("PARITY_OUT")
    if not out_path:
        sys.exit("需要 PARITY_OUT（快照输出路径）")

    db = LibraryDatabase(library)
    try:
        result = opset.run_ops(db, db.new_api, library_root=library)
        result["__meta__"]["calibre_version"] = "7.6.0-shim"
        result["__meta__"]["side"] = "shim"
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, sort_keys=True)
        errors = [k for k, v in result.items() if isinstance(v, dict) and "__error__" in v]
        print(f"[shim-runner] 写 {out_path}（{len(result) - 1} 个操作，{len(errors)} 个异常）")
        for k in errors:
            print(f"  !! {k}: {result[k].get('__error__')}: {result[k].get('detail','')[:160]}")
    finally:
        db.channel.stop_server()
        db.close()


if __name__ == "__main__":
    main()
