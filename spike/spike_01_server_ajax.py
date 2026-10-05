# -*- coding: utf-8 -*-
"""Spike 01 — calibre-server ajax 能力矩阵。

验证（对照 mybooks 读路径需求）：
- /ajax/library-info /ajax/books /ajax/book /ajax/categories
- 搜索表达式透传：title/authors/tags/rating、daysago 相对日期、自定义列 #foo、组合 and
- 二进制端点：cover / thumbnail / 格式文件（新旧两种路由风格都探）
- 关键端点延迟采样
产出 report/spike_01_ajax.json
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spike_lib as L  # noqa: E402

OUT = {"server": {}, "endpoints": {}, "search": {}, "binary": {}, "latency": {}}


def probe_search(name, query):
    st, body, ms = L.get_json(f"/ajax/search/{L.LIB_NAME}?query=" + L.quote(query))
    # ⚠ /ajax/search 返回 dict{total_num, book_ids, ...} 而非裸数组（实测 9.6）
    if st == 200 and isinstance(body, dict) and "book_ids" in body:
        print(f"[search OK] {name!r:40} -> {len(body['book_ids'])} ids, {ms}ms")
        OUT["search"][name] = {"query": query, "rc": "OK", "n": len(body["book_ids"]),
                               "ids": body["book_ids"][:10], "ms": ms}
    else:
        head = (body if isinstance(body, str) else str(body))[:200] if body else ""
        print(f"[search !!] {name!r:40} -> status={st} {head}")
        OUT["search"][name] = {"query": query, "rc": f"HTTP {st}", "body_head": head, "ms": ms}


def main():
    L.banner("Spike 01 calibre-server ajax 能力矩阵")
    proc, ready_ms = L.start_server()
    OUT["server"] = {"version": "9.6(本机)", "ready_ms": ready_ms, "port": L.PORT}
    print(f"[server] 就绪 {ready_ms}ms")
    try:
        # --- library-info ---
        st, body, ms = L.get_json("/ajax/library-info")
        print(f"[library-info] {st} {ms}ms -> {str(body)[:300]}")
        OUT["endpoints"]["library-info"] = {"status": st, "ms": ms, "body": body}

        # --- ajax/books 分页列表 ---
        ids = []
        st, body, ms = L.get_json(f"/ajax/books/{L.LIB_NAME}?sort_by=timestamp&num=100")
        if st == 200 and isinstance(body, dict):
            ids = list(body.keys())
            first = body[ids[0]] if ids else {}
            print(f"[ajax/books] {st} {ms}ms -> {len(ids)} 本; 单本键数={len(first)}")
            OUT["endpoints"]["ajax_books"] = {
                "status": st, "ms": ms, "n_books": len(ids),
                "book_keys": sorted(first.keys()) if first else [],
                "first_book": first,
            }
        else:
            OUT["endpoints"]["ajax_books"] = {"status": st, "body_head": str(body)[:300]}
            print(f"[ajax/books] !! status={st}")
        if not ids:
            sys.exit("ajax/books 拿不到书列表，后续探测无意义（库为空或端点不可用）")

        # --- ajax/book 单本 ---
        st, book, ms = L.get_json(f"/ajax/book/{ids[0]}/{L.LIB_NAME}") if ids else (404, None, 0)
        if st == 200 and book:
            OUT["endpoints"]["ajax_book"] = {"status": st, "ms": ms, "keys": sorted(book.keys()), "body": book}
            print(f"[ajax/book/{ids[0]}] {st} {ms}ms 键数={len(book)}")
            # mybooks 关心的字段在场性
            need = ["title", "authors", "author_sort", "tags", "rating", "publisher",
                    "comments", "identifiers", "languages", "pubdate", "timestamp",
                    "last_modified", "series", "series_index", "cover", "formats",
                    "format_details", "size", "user_metadata", "uuid"]
            presence = {k: (k in book) for k in need}
            OUT["endpoints"]["ajax_book_needfields"] = presence
            missing = [k for k, v in presence.items() if not v]
            print(f"[mybooks 需要的字段缺失] {missing if missing else '无——全覆盖'}")
        else:
            print(f"[ajax/book] !! status={st}")

        # --- ajax/categories ---
        st, cats, ms = L.get_json(f"/ajax/categories/{L.LIB_NAME}")
        if st == 200 and isinstance(cats, list):
            cat_names = [c.get("name") for c in cats][:30]
            col_names = {name for _, name, _ in L.CUSTOM_COLUMNS} | {"Book Category", "Book Folder",
                        "Physical Book Count", "Book Type", "Location", "External Link",
                        "Dynamic Cover", "Translator", "Catalog"}
            has_custom = [c.get("name") for c in cats if c.get("name") in col_names]
            print(f"[ajax/categories] {st} {ms}ms -> {len(cats)} 类；含自定义列 {has_custom}")
            OUT["endpoints"]["ajax_categories"] = {
                "status": st, "ms": ms, "n": len(cats), "names": cat_names,
                "custom_column_categories": has_custom, "first_cat": cats[0] if cats else None,
                "sample_custom_cat": next((c for c in cats if c.get("name") in col_names), None),
            }
        else:
            print(f"[ajax/categories] !! status={st}")

        # --- 搜索表达式矩阵（动态取书1的 author/tag/title 构造真实查询） ---
        author = tag = title = None
        if book:
            a = book.get("authors") or []
            t = book.get("tags") or []
            author = a[0] if a else None
            tag = t[0] if t else None
            title = book.get("title") or ""
        probe_search("全部(空 query)", "")
        if len(title) >= 1:
            # contains 式：取标题中间一截，避开整题命中混淆
            fragment = title[max(0, len(title) // 2 - 1): len(title) // 2 + 1]
            probe_search("title contains", f"title:{fragment}")
            probe_search("title 精确", f'title:"={title}"')
        if author:
            probe_search("authors 精确", f'authors:"={author}"')
        if tag:
            probe_search("tags 精确", f'tags:"={tag}"')
        probe_search("daysago 裸值(信息项)", "daysago:36500")
        probe_search("date 相对日期变体(信息项)", "date:>36500daysago")
        probe_search("rating>=4", "rating:>=4")
        probe_search("自定义列 #category 精确", '#category:"=测试分类甲"')
        probe_search("自定义列 #book_count int", "#book_count:>=1")
        probe_search("自定义列 #book_type int", "#book_type:=1")
        if tag:
            probe_search("组合 and", f'tags:"={tag}" and rating:>=1')
        probe_search("非法表达式", "foo:::bar")

        # --- 二进制端点 ---
        def probe_bin(name, path):
            st, data, ms = L.get(path)
            size = len(data) if isinstance(data, bytes) else 0
            ok = st == 200 and size > 100
            print(f"[bin {'OK' if ok else '!!'}] {name:24} {path} -> {st}, {size}B, {ms}ms")
            OUT["binary"][name] = {"path": path, "status": st, "bytes": size, "ms": ms, "ok": ok}

        probe_bin("cover 新路由", f"/get/cover/{ids[0]}?library_id={L.LIB_NAME}")
        probe_bin("cover 旧路由(id=)", f"/get/cover?id={ids[0]}&library_id={L.LIB_NAME}")
        probe_bin("thumbnail", f"/get/thumb/{ids[0]}?library_id={L.LIB_NAME}")
        for name, path in [
            ("fmt-epub 小写", f"/get/fmt-epub/{ids[0]}?library_id={L.LIB_NAME}"),
            ("fmt/1/epub", f"/get/fmt/{ids[0]}/epub?library_id={L.LIB_NAME}"),
            ("epub 直连", f"/get/epub/{ids[0]}?library_id={L.LIB_NAME}"),
            ("fmt-EPUB 大写", f"/get/fmt-EPUB/{ids[0]}?library_id={L.LIB_NAME}"),
        ]:
            st2, data2, ms2 = L.get(path)
            size2 = len(data2) if isinstance(data2, bytes) else 0
            print(f"[bin] {name:14} {path} -> {st2}, {size2}B")
            OUT["binary"][name] = {"path": path, "status": st2, "bytes": size2, "ok": st2 == 200 and size2 > 100}

        # format_metadata 细节（size/path 覆盖度）
        if book:
            print(f"[format_metadata] {json.dumps(book.get('format_metadata'), ensure_ascii=False)[:500]}")
            OUT["endpoints"]["format_metadata"] = book.get("format_metadata")

        # --- 延迟采样 ---
        samples = {}
        for name, path, reps in [
            ("library-info", "/ajax/library-info", 5),
            ("ajax/books?num=100", f"/ajax/books/{L.LIB_NAME}?sort_by=timestamp&num=100", 5),
            ("ajax/book", f"/ajax/book/{ids[0]}/{L.LIB_NAME}", 10),
            ("ajax/search(全量)", f"/ajax/search/{L.LIB_NAME}?query=", 10),
            ("cover", f"/get/cover/{ids[0]}?library_id={L.LIB_NAME}", 10),
        ]:
            ts = []
            for _ in range(reps):
                _, _, ms = L.get(path)
                ts.append(ms)
            samples[name] = L.pctl(ts)
            print(f"[latency] {name:22} {L.pctl(ts)}")
        OUT["latency"] = samples
    finally:
        L.stop_server(proc)
    L.save_report("spike_01_ajax.json", OUT)
    print("\n[结论] 见 report/spike_01_ajax.json")


if __name__ == "__main__":
    main()
