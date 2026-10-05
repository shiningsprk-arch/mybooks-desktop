# -*- coding: utf-8 -*-
"""Spike 04 — 延迟基线 + 依赖 wheel 可用性。

- ajax 关键端点 20 次采样的 min/p50/p95/max
- 并发 10 线程 search（模拟 mybooks 书架页并发读）
- djvu-rs / pyicu 的 Windows wheel 是否存在（cp312/cp313）
产出 report/spike_04_latency.json
"""
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spike_lib as L  # noqa: E402

OUT = {"latency": {}, "concurrency": {}, "wheels": {}}


def main():
    L.banner("Spike 04 延迟基线 + wheel 可用性")
    proc, ready_ms = L.start_server()
    OUT["server_ready_ms"] = ready_ms
    try:
        r = L.get_json("/ajax/search/" + L.LIB_NAME + "?query=")
        # /ajax/search 返回 dict{book_ids,...} 而非裸数组（实测 9.6）
        all_ids = (r[1].get("book_ids") or []) if (r[0] == 200 and isinstance(r[1], dict)) else []
        probe_id = all_ids[0] if all_ids else "1"

        cases = [
            ("search 全量", f"/ajax/search/{L.LIB_NAME}?query="),
            ("search 带表达式", f"/ajax/search/{L.LIB_NAME}?query=" + L.quote('rating:>=1 and daysago:36500')),
            ("ajax/book", f"/ajax/book/{probe_id}/{L.LIB_NAME}"),
            ("ajax/books num=100", f"/ajax/books/{L.LIB_NAME}?sort_by=timestamp&num=100"),
            ("cover", f"/get/cover/{probe_id}?library_id={L.LIB_NAME}"),
            ("categories", f"/ajax/categories/{L.LIB_NAME}"),
        ]
        for name, path in cases:
            ts = []
            for _ in range(20):
                _, _, ms = L.get(path)
                ts.append(ms)
            OUT["latency"][name] = L.pctl(ts)
            print(f"[latency] {name:20} {OUT['latency'][name]}")

        # --- 并发 10×search ---
        def one(_):
            _, _, ms = L.get(f"/ajax/search/{L.LIB_NAME}?query=")
            return ms

        t0 = time.perf_counter()
        with ThreadPoolExecutor(10) as ex:
            mss = list(ex.map(one, range(10)))
        wall = round((time.perf_counter() - t0) * 1000)
        OUT["concurrency"] = {"threads": 10, "wall_ms": wall, "each_ms": mss}
        print(f"[并发10×search] 总 {wall}ms, 各线程 {mss}")
    finally:
        L.stop_server(proc)

    # --- wheel 可用性 ---
    wheels_dir = os.path.join(L.WORK, "wheels")
    shutil.rmtree(wheels_dir, ignore_errors=True)
    os.makedirs(wheels_dir, exist_ok=True)
    for pkg in ["djvu-rs", "pyicu"]:
        for pyver in ["312", "313"]:
            tag = f"{pkg}-cp{pyver}-win_amd64"
            for f in os.listdir(wheels_dir):
                os.remove(os.path.join(wheels_dir, f))
            r = os.system(
                f'python -m pip download "{pkg}" --no-deps -d "{wheels_dir}" '
                f"--platform win_amd64 --python-version {pyver} --only-binary=:all: -q "
                f"> {os.devnull} 2>&1"
            )
            got = os.listdir(wheels_dir)
            OUT["wheels"][tag] = {"rc": r, "wheel": got[0] if got and r == 0 else None}
            print(f"[wheel {'OK' if r == 0 else '!!'}] {tag:28} -> {OUT['wheels'][tag]['wheel'] or '无'}")

    L.save_report("spike_04_latency.json", OUT)
    print("\n[结论] 见 report/spike_04_latency.json")


if __name__ == "__main__":
    main()
