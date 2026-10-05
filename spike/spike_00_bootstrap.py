# -*- coding: utf-8 -*-
"""Spike 00 — 建临时书库（勿动真实书库）。

1. 清空并新建 spike/work/library
2. 本地 calibredb add 全部测试书（epub + txt）
3. 本地创建 mybooks 的 9 个自定义列（main.py 启动期同款，全部 is_multiple=False）
4. 播种搜索测试数据（#category/#book_count/#book_type/#translators/rating）
5. 记录 add 与建列耗时
"""
import glob
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spike_lib as L  # noqa: E402


def main():
    L.banner("Spike 00 建临时书库")
    if os.path.exists(L.LIBRARY):
        print(f"清空旧临时库 {L.LIBRARY}")
        shutil.rmtree(L.LIBRARY)
    os.makedirs(L.LIBRARY)

    books = sorted(glob.glob(os.path.join(L.TEST_BOOKS, "*.epub"))) + sorted(
        glob.glob(os.path.join(L.TEST_BOOKS, "*.txt"))
    )
    if not books:
        sys.exit(f"测试书目录没有书：{L.TEST_BOOKS}")
    print(f"待导入 {len(books)} 个文件")

    # --- 批量 add（一条命令全量） ---
    t0 = time.perf_counter()
    r = L.cli("calibredb.exe", ["--library-path", L.LIBRARY, "add"] + books, timeout=600)
    add_ms = round((time.perf_counter() - t0) * 1000)
    print(f"[add 批量 {len(books)} 本] rc={r['rc']} 耗时={add_ms}ms")
    if r["rc"] != 0:
        print(r["out"][-2000:])
        print(r["err"][-2000:])
        sys.exit("批量 add 失败")

    # --- 数书 ---
    ids = L.list_ids()
    print(f"[list] 库内 {len(ids)} 本, id={ids}")

    # --- 建 9 个自定义列（与 mybooks main.py 一致：is_multiple=False，即不加 --is-multiple） ---
    col_results = {}
    for label, name, dtype in L.CUSTOM_COLUMNS:
        r = L.cli("calibredb.exe", [
            "--library-path", L.LIBRARY, "add_custom_column", label, name, dtype,
        ])
        col_results[label] = r["rc"]
        print(f"[add_custom_column {label}/{dtype}] rc={r['rc']} {r['ms']}ms {r['err'].strip()[:120]}")

    r = L.cli("calibredb.exe", ["--library-path", L.LIBRARY, "custom_columns"])
    print("[custom_columns 现状]\n" + r["out"])

    # --- 播种搜索测试数据（打在第一本书上） ---
    # ⚠ calibredb set_custom 语法是 `column id value`（不是 column value id，实测踩坑）
    seed = {}
    if ids:
        b1 = ids[0]
        for label, value in [("category", "测试分类甲"), ("book_count", "3"),
                             ("book_type", "1"), ("translators", "译甲&译乙")]:
            r = L.cli("calibredb.exe", ["--library-path", L.LIBRARY, "set_custom", label, b1, value])
            seed[f"set_custom #{label}={value}"] = r["rc"]
        r = L.cli("calibredb.exe", ["--library-path", L.LIBRARY, "set_metadata", "--field", "rating:4", b1])
        seed["set_metadata rating=4"] = r["rc"]
        print(f"[播种 书id={b1}] {seed}")

    # --- 汇总 ---
    summary = {
        "calibre_bin": L.CALIBRE_BIN,
        "library": L.LIBRARY,
        "files_expected": len(books),
        "books_in_library": len(ids),
        "ids": ids,
        "custom_columns_rc": col_results,
        "seed_rc": seed,
        "add_batch_ms": add_ms,
    }
    L.save_report("spike_00_bootstrap.json", summary)
    cols_ok = all(v == 0 for v in col_results.values())
    print(f"\n[结论] {'OK' if len(ids) == len(books) and cols_ok else 'FAIL'}"
          f" —— 库 {len(ids)}/{len(books)} 本，自定义列 {'9/9' if cols_ok else '有失败'}")


if __name__ == "__main__":
    main()
