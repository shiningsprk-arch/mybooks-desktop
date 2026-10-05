# -*- coding: utf-8 -*-
"""Spike 03 — ebook-meta / ebook-convert 通道验证（B 区格式元数据 + 转换链）。

- ebook-meta 读（epub/txt/fb2）、--to-opf 结构化读
- ebook-meta 写 round-trip（title/authors/tags/rating/publisher/isbn/language/pubdate/comment/cover）
- --get-cover 封面提取
- fb2 读写边界（本机 9.6，报告标注与钉版 7.6 需复核）
- ebook-convert epub→azw3 计时
产出 report/spike_03_ebookmeta.json
"""
import glob
import os
import shutil
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spike_lib as L  # noqa: E402

OUT = {"help": {}, "get": {}, "set_roundtrip": {}, "fb2": {}, "convert": {}}

MIN_FB2 = """<?xml version="1.0" encoding="utf-8"?>
<FictionBook xmlns="http://www.gribuser.ru/xml/fictionbook/2.0">
  <description>
    <title-info>
      <book-title>Spike FB2 测试书</book-title>
      <author><first-name>名甲</first-name><last-name>姓乙</last-name></author>
      <lang>ru</lang>
    </title-info>
    <publish-info>
      <isbn>9780000000009</isbn>
      <publisher>Spike出版社</publisher>
    </publish-info>
  </description>
  <body><section><p>第一段测试文字。</p><p>第二段测试文字。</p></section></body>
</FictionBook>
"""

DC = "{http://www.idpf.org/2007/opf}"


def opf_get(opf_path, *keys):
    """从 ebook-meta --to-opf 的产物里取 dc 字段（宽容解析）。"""
    tree = ET.parse(opf_path)
    root = tree.getroot()
    vals = {}
    for key in keys:
        hit = None
        for el in root.iter():
            tag = el.tag.rsplit("}", 1)[-1]
            if tag == key and hit is None:
                hit = "".join(el.itertext()).strip() or "(空)"
        vals[key] = hit
    return vals


def main():
    L.banner("Spike 03 ebook-meta / ebook-convert")
    work = os.path.join(L.WORK, "ebookmeta")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)

    epubs = sorted(glob.glob(os.path.join(L.TEST_BOOKS, "*.epub")))
    epub = epubs[0]
    print(f"[样本] {os.path.basename(epub)}")

    # --- help 快照（选项面证据） ---
    for exe, arg in [("ebook-meta.exe", "-h"), ("ebook-convert.exe", "-h")]:
        r = L.cli(exe, [arg])
        OUT["help"][exe] = r["out"][:4000]
    has = lambda opt: opt in OUT["help"]["ebook-meta.exe"]

    # --- 读（epub / txt / fb2） ---
    r = L.cli("ebook-meta.exe", [epub])
    OUT["get"]["epub"] = {"rc": r["rc"], "ms": r["ms"], "text": r["out"][:800]}
    print(f"[get epub] rc={r['rc']} {r['ms']}ms\n{r['out'][:400]}")

    txt = os.path.join(L.TEST_BOOKS, "盗墓笔记.txt")
    r = L.cli("ebook-meta.exe", [txt])
    OUT["get"]["txt"] = {"rc": r["rc"], "ms": r["ms"], "text_head": r["out"][:300]}
    print(f"[get txt] rc={r['rc']} {r['ms']}ms")

    fb2 = os.path.join(work, "spike.fb2")
    with open(fb2, "w", encoding="utf-8") as f:
        f.write(MIN_FB2)
    r = L.cli("ebook-meta.exe", [fb2])
    OUT["get"]["fb2"] = {"rc": r["rc"], "ms": r["ms"], "text": r["out"][:800]}
    print(f"[get fb2] rc={r['rc']} {r['ms']}ms\n{r['out'][:400]}")

    # --- --to-opf 结构化读 ---
    opf = os.path.join(work, "meta.opf")
    r = L.cli("ebook-meta.exe", [epub, "--to-opf", opf])
    ok = r["rc"] == 0 and os.path.exists(opf)
    vals = opf_get(opf, "title", "creator", "subject", "publisher", "date", "language", "identifier") if ok else {}
    OUT["get"]["to_opf"] = {"rc": r["rc"], "exists": ok, "fields": vals, "ms": r["ms"]}
    print(f"[to-opf] rc={r['rc']} {vals}")

    # --- 写 round-trip（epub） ---
    scratch = os.path.join(work, "scratch.epub")
    shutil.copy(epub, scratch)
    before = os.path.getsize(scratch)
    r = L.cli("ebook-meta.exe", [
        scratch,
        "--title", "Spike改题",
        "--authors", "作者甲&作者乙",
        "--tags", "标签甲,标签乙",
        "--rating", "4",
        "--publisher", "Spike出版社",
        "--isbn", "9780000000001",
        "--language", "zh",
        "--date", "2020-01-02",
        "--comments", "<p>简介<b>加粗</b>测试</p>",
    ])
    after = os.path.getsize(scratch)
    opf2 = os.path.join(work, "meta2.opf")
    L.cli("ebook-meta.exe", [scratch, "--to-opf", opf2])
    vals2 = opf_get(opf2, "title", "creator", "subject", "publisher", "language", "identifier", "date") if os.path.exists(opf2) else {}
    OUT["set_roundtrip"] = {"rc": r["rc"], "ms": r["ms"], "size_before": before, "size_after": after,
                            "fields_after": vals2, "help_has_comment_opt": has("--comment")}
    print(f"[set round-trip] rc={r['rc']} {r['ms']}ms size {before}->{after}\n    写后={vals2}")

    # --- --get-cover ---
    cover_jpg = os.path.join(work, "cover.jpg")
    r = L.cli("ebook-meta.exe", [epub, "--get-cover", cover_jpg])
    ok = r["rc"] == 0 and os.path.exists(cover_jpg) and os.path.getsize(cover_jpg) > 500
    OUT["get"]["get_cover"] = {"rc": r["rc"], "ok": ok, "bytes": os.path.getsize(cover_jpg) if os.path.exists(cover_jpg) else 0}
    print(f"[get-cover] rc={r['rc']} {'OK' if ok else '!!'}")

    # --- fb2 写边界（9.6 实测；钉版 7.6 需复核） ---
    for opt, val in [("--title", "FB2改题"), ("--authors", "译丙"), ("--language", "zh"),
                     ("--isbn", "9780000000088"), ("--tags", "fb2标签"), ("--publisher", "FB2社")]:
        r = L.cli("ebook-meta.exe", [fb2, opt, val])
        if r["rc"] != 0:
            print(f"[fb2 set !!] {opt} rc={r['rc']} {r['err'][:120]}")
    opf3 = os.path.join(work, "meta3.opf")
    L.cli("ebook-meta.exe", [fb2, "--to-opf", opf3])
    vals3 = opf_get(opf3, "title", "creator", "language", "identifier", "subject", "publisher") if os.path.exists(opf3) else {}
    OUT["fb2"] = {"set_then_read": vals3, "note": "9.6 实测；mybooks 钉 7.6 需复核；mybooks 自带 supplement_fb2_fields 补 lang/isbn"}
    print(f"[fb2 写回读] {vals3}")

    # --- ebook-convert epub→azw3 ---
    out_azw3 = os.path.join(work, "out.azw3")
    r = L.cli("ebook-convert.exe", [epub, out_azw3], timeout=600)
    ok = r["rc"] == 0 and os.path.exists(out_azw3) and os.path.getsize(out_azw3) > 1000
    OUT["convert"] = {"rc": r["rc"], "ms": r["ms"], "ok": ok,
                      "in_bytes": os.path.getsize(epub),
                      "out_bytes": os.path.getsize(out_azw3) if os.path.exists(out_azw3) else 0}
    print(f"[convert azw3] rc={r['rc']} {r['ms']}ms "
          f"{os.path.getsize(epub)//1024}KB -> {os.path.getsize(out_azw3)//1024 if os.path.exists(out_azw3) else 0}KB")

    L.save_report("spike_03_ebookmeta.json", OUT)
    print("\n[结论] 见 report/spike_03_ebookmeta.json")


if __name__ == "__main__":
    main()
