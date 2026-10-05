# -*- coding: utf-8 -*-
"""对拍 diff：字段级比较两份快照，输出差异报告。

已知差异（白名单，随对拍迭代更新）：
- 文本排序次序（icu vs Python collation，pyicu 无 win wheel）
"""
import json
import os
import sys

# 白名单：op 名 → 该 op 差异降级为 KNOWN（随对拍迭代更新，报告注明依据）
KNOWN_DIVERGENT = {
    # 文件 mtime 基于的量：库在 WSL→Windows 拷贝时 mtime 必然变化
    "legacy_cover_last_modified_1": "封面 mtime，随库拷贝变化",
    # calibre last_modified() 非 MAX(books.last_modified)，亚秒级差
    "db_last_modified": "last_modified 来源未定，仅亚秒级差",
    # ICU collation vs Python collation：CJK 次序差异（pyicu 无 win wheel）
    "cache_get_categories": "分类条目按 ICU collation 次序（CJK）",
    "sort_timestamp_desc_ids": "同秒并列书序（ICU 无关，待查）",
    "sort_timestamp_asc_ids": "同秒并列书序（ICU 无关，待查）",
}


def deep_diff(a, b, path=""):
    """yield (path, kind, a侧, b侧)。kind: missing/type/value/set。"""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k not in a:
                yield (f"{path}.{k}", "missing_in_recorder", None, b[k])
            elif k not in b:
                yield (f"{path}.{k}", "missing_in_shim", a[k], None)
            else:
                yield from deep_diff(a[k], b[k], f"{path}.{k}")
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            yield (f"{path}[len]", "value", len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            yield from deep_diff(x, y, f"{path}[{i}]")
    elif isinstance(a, dict) or isinstance(b, dict):
        yield (path, "type", _t(a), _t(b))
    elif isinstance(a, list) or isinstance(b, list):
        yield (path, "type", _t(a), _t(b))
    else:
        if a != b:
            yield (path, "value", a, b)


def _t(x):
    return type(x).__name__


def main():
    rec_path, shim_path = sys.argv[1], sys.argv[2]
    with open(rec_path, encoding="utf-8") as f:
        rec = json.load(f)
    with open(shim_path, encoding="utf-8") as f:
        shim = json.load(f)

    ops = sorted(set(rec) | set(shim))
    report = []
    total_diff_ops = 0
    total_known = 0
    for op in ops:
        if op == "__meta__":
            continue
        if op not in rec or op not in shim:
            report.append((op, [("op", "missing_side",
                                 _t(rec.get(op)), _t(shim.get(op)))]))
            total_diff_ops += 1
            continue
        r, s = rec[op], shim[op]
        diffs = list(deep_diff(r, s, op))
        if not diffs:
            continue
        if op in KNOWN_DIVERGENT:
            total_known += 1
            report.append((op + f"  [KNOWN: {KNOWN_DIVERGENT[op]}]", diffs[:8]))
        else:
            total_diff_ops += 1
            report.append((op, diffs[:10]))

    print(f"== 对拍 diff：{len(ops) - 1} 个操作，{total_diff_ops} 个有差异，{total_known} 个已知差异 ==\n")
    for op, diffs in report:
        print(f"-- {op}")
        for path, kind, a, b in diffs:
            sa = json.dumps(a, ensure_ascii=False)
            sb = json.dumps(b, ensure_ascii=False)
            lim = 160
            print(f"   [{kind}] {path}\n"
                  f"       7.6: {sa[:lim]}\n"
                  f"       shim: {sb[:lim]}")
    with open(sys.argv[3] if len(sys.argv) > 3 else os.path.join(
            os.path.dirname(rec_path), "diff-report.md"), "w", encoding="utf-8") as f:
        f.write(f"# 对拍 diff 报告\n\n{len(ops)-1} ops, {total_diff_ops} diff, {total_known} known\n\n")
        for op, diffs in report:
            f.write(f"## {op}\n\n")
            for path, kind, a, b in diffs:
                f.write(f"- [{kind}] `{path}`\n  - 7.6: `{json.dumps(a, ensure_ascii=False)[:300]}`\n"
                        f"  - shim: `{json.dumps(b, ensure_ascii=False)[:300]}`\n")
            f.write("\n")


if __name__ == "__main__":
    main()
