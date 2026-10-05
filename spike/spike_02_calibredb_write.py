# -*- coding: utf-8 -*-
"""Spike 02 — calibredb 远程写 round-trip（对照 mybooks 写路径需求）。

服务器以 --enable-local-write 起在本机；所有写经 `calibredb --with-library http://…` 远程通道。
逐操作计时（含进程 spawn 开销），写后用 ajax 读回验证。
探：set_metadata / set_custom / add_format / remove_format / add(单个+批量) / remove /
    add_custom_column(预期远程不可用) / rename 能力缺口 / /cdb/cmd 内部端点。
产出 report/spike_02_write.json
"""
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spike_lib as L  # noqa: E402

OUT = {"commands": [], "ops": {}, "verify": {}, "notes": []}


def remote(*args):
    return ["--with-library", L.LIB_URL] + list(args)


def op(name, args, timeout=300):
    r = L.cli("calibredb.exe", args, timeout)
    head = (r["out"] or r["err"]).strip()[:300]
    print(f"[op {'OK' if r['rc'] == 0 else '!!'}] {name:36} rc={r['rc']} {r['ms']:>6}ms  {head[:160]}")
    OUT["ops"][name] = {"rc": r["rc"], "ms": r["ms"], "out_head": r["out"][:500], "err_head": r["err"][:500]}
    return r


def verify(name, book_id, fields):
    """ajax 读回单本，校验字段值。"""
    st, body, ms = L.get_json(f"/ajax/book/{book_id}/{L.LIB_NAME}")
    got = {}
    if st == 200 and body:
        for f in fields:
            got[f] = body.get(f)
    OUT["verify"][name] = {"book_id": book_id, "got": got, "ajax_ms": ms}
    print(f"    └ 验证 id={book_id}: {got} ({ms}ms)")
    return body


def main():
    L.banner("Spike 02 calibredb 远程写 round-trip")
    proc, ready_ms = L.start_server()
    try:
        # --- calibredb 子命令清单（判断 rename 等能力缺口） ---
        h = L.cli("calibredb.exe", ["-h"])
        cmds = []
        for ln in h["out"].splitlines():
            s = ln.strip()
            if s and " " not in s and s.isidentifier() and not s.startswith("-"):
                cmds.append(s)
        OUT["commands"] = cmds
        print(f"[calibredb 子命令] {cmds}")
        OUT["notes"].append("rename 类命令: " + ([c for c in cmds if "rename" in c] or ["无——rename_items 无远程通道"]).__str__())

        ids = []
        ids = L.list_ids(remote=True)
        b2 = ids[1] if len(ids) > 1 else ids[0]
        print(f"[库内 {len(ids)} 本] 用 id={b2} 做写实验")

        # --- 读 ---
        op("list(远程)", remote("list", "--for-machine", "--fields", "id,title"))
        op("show_metadata(远程)", remote("show_metadata", b2))

        # --- set_metadata：title/tags/rating ---
        op("set_metadata title/tags/rating", remote(
            "set_metadata", "--field", "title:Spike改题",
            "--field", "tags:甲标签,乙标签", "--field", "rating:3", b2))
        verify("set_metadata", b2, ["title", "tags", "rating"])

        # --- set_custom：自定义列（mybooks 高频 49× set_field 通道；语法 = column id value） ---
        op("set_custom category", remote("set_custom", "category", b2, "写测试分类"))
        op("set_custom book_count(int)", remote("set_custom", "book_count", b2, "5"))
        op("set_custom catalog(comments)", remote("set_custom", "catalog", b2, "目录备注文字"))
        verify("set_custom", b2, ["user_metadata"])

        # --- add_format / remove_format ---
        txt = os.path.join(L.TEST_BOOKS, "盗墓笔记.txt")
        op("add_format txt", remote("add_format", b2, txt))
        book = verify("add_format", b2, ["formats", "format_details"])
        op("remove_format txt", remote("remove_format", b2, "txt"))
        verify("remove_format", b2, ["formats"])

        # --- add：单本 vs 批量（import_book / create_book_entry 通道） ---
        epubs = sorted(glob.glob(os.path.join(L.TEST_BOOKS, "*.epub")))
        op("add 单本(--duplicates)", remote("add", "--duplicates", epubs[0]))
        ids2 = L.list_ids(remote=True)
        new_single = sorted(set(ids2) - set(ids))
        print(f"    └ 新增 id={new_single}")

        t0 = time.perf_counter()
        op("add 批量3本", remote("add", "--duplicates") + epubs[1:4])
        batch_ms = round((time.perf_counter() - t0) * 1000)
        ids3 = L.list_ids(remote=True)
        new_batch = sorted(set(ids3) - set(ids2))
        print(f"    └ 批量新增 id={new_batch}（3 本共 {batch_ms}ms ≈ {batch_ms // 3}ms/本）")
        OUT["ops"]["add 批量3本"]["batch_total_ms"] = batch_ms
        OUT["ops"]["add 批量3本"]["new_ids"] = new_batch

        # --- add 带元数据（create_book_entry 语义） ---
        op("add 带元数据", remote("add", "--duplicates", "--title", "Spike建书", "--authors", "作者A&作者B",
                                  "--tags", "建书,测试", "--series", "测试丛书", "--series-index", "1",
                                  epubs[4]))
        ids4 = L.list_ids(remote=True)
        new_meta = sorted(set(ids4) - set(ids3))
        if new_meta:
            verify("add 带元数据", new_meta[0], ["title", "authors", "tags", "series", "series_index"])

        # --- remove（delete_book 通道） ---
        doomed = (new_meta or []) + new_batch + new_single
        if doomed:
            op("remove 删除新建书", remote("remove", "--permanent", *doomed))
            ids5 = L.list_ids(remote=True)
            print(f"    └ 删后剩 {len(ids5)} 本（删前 {len(ids4)}）")
            OUT["verify"]["remove"] = {"before": len(ids4), "after": len(ids5)}

        # --- 远程 add_custom_column（预期不可用 → 启动期建列须本地通道，shim 注意点） ---
        op("add_custom_column 远程(预期失败)", remote("add_custom_column", "spikeprobe", "Spike Probe", "text"))

        # --- /cdb/cmd 内部 RPC 端点（calibredb 远程模式的底层通道；若可直接用可省 spawn 开销） ---
        for path in ["/cdb/get-library-info", "/cdb/cmd/list", "/cdb/cmd/set_metadata"]:
            st, data, ms = L.get(path)
            head = data[:120].decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
            print(f"[cdb] {path:28} -> {st} {head[:100]}")
            OUT["notes"].append(f"/cdb 探测 {path} -> {st}")

        # --- 延迟对照：写一次 vs 同信息 ajax 读；并验证 NO_PROXY 缓解 ---
        ts = []
        for i in range(3):
            r = L.cli("calibredb.exe", remote("set_metadata", "--field", f"tags:循环{i}", b2))
            ts.append(r["ms"])
        proxy_seen = "Using proxies" in r["out"]
        OUT["ops"]["set_metadata×3 重复(系统代理)"] = {"ms_list": ts, "proxy_line": proxy_seen}
        print(f"[latency] set_metadata×3 {L.pctl(ts)} proxy行={proxy_seen}")

        ts2 = []
        noproxy = {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        for i in range(3, 6):
            r = L.cli("calibredb.exe", remote("set_metadata", "--field", f"tags:循环{i}", b2), env_extra=noproxy)
            ts2.append(r["ms"])
        proxy_seen2 = "Using proxies" in r["out"]
        OUT["ops"]["set_metadata×3 重复(NO_PROXY)"] = {"ms_list": ts2, "proxy_line": proxy_seen2}
        print(f"[latency] set_metadata×3 NO_PROXY {L.pctl(ts2)} proxy行={proxy_seen2}")
        print(f"    └ 对照 ajax 读 verify 的 {OUT['verify']['set_metadata']['ajax_ms']}ms")
    finally:
        L.stop_server(proc)
    L.save_report("spike_02_write.json", OUT)
    print("\n[结论] 见 report/spike_02_write.json")


if __name__ == "__main__":
    main()
