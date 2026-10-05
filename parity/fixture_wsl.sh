#!/usr/bin/env bash
# 在 WSL 里用真实 calibre 7.6 构建对拍夹具库并跑录制器。
# 环境变量：
#   BOOKS_DIR      （必填）测试书目录（/mnt/c/... 路径），内容仅本地使用
#   PARITY_LIB     （可选）WSL 侧夹具书库路径，默认 ~/mb-parity/library76
#   PARITY_OUT     （可选）快照输出路径，默认 /mnt/c/.../_spike-lib/parity/recorder76.json 由调用方传
set -euo pipefail

LIB="${PARITY_LIB:-$HOME/mb-parity/library76}"
BOOKS="${BOOKS_DIR:?需要 BOOKS_DIR 指向测试书目录}"
REPO="${PARITY_REPO:?需要 PARITY_REPO 指向 mybooks-desktop 仓（/mnt/c/... 路径）}"

echo "== 夹具库：$LIB =="
rm -rf "$(dirname "$LIB")"
mkdir -p "$LIB"

echo "== add 测试书 =="
calibredb --library-path "$LIB" add "$BOOKS"/*.epub "$BOOKS"/*.txt >/dev/null

echo "== 建 mybooks 9 自定义列（is_multiple=False 口径，不加 --is-multiple）=="
calibredb --library-path "$LIB" add_custom_column category "Book Category" text >/dev/null
calibredb --library-path "$LIB" add_custom_column folder "Book Folder" text >/dev/null
calibredb --library-path "$LIB" add_custom_column book_count "Physical Book Count" int >/dev/null
calibredb --library-path "$LIB" add_custom_column book_type "Book Type" int >/dev/null
calibredb --library-path "$LIB" add_custom_column location "Location" text >/dev/null
calibredb --library-path "$LIB" add_custom_column ext_link "External Link" text >/dev/null
calibredb --library-path "$LIB" add_custom_column dynamic_cover "Dynamic Cover" int >/dev/null
calibredb --library-path "$LIB" add_custom_column translators "Translator" text >/dev/null
calibredb --library-path "$LIB" add_custom_column catalog "Catalog" comments >/dev/null

echo "== 播种（书 id=1）=="
calibredb --library-path "$LIB" set_custom category 1 "测试分类甲" >/dev/null
calibredb --library-path "$LIB" set_custom book_count 1 "3" >/dev/null
calibredb --library-path "$LIB" set_custom book_type 1 "1" >/dev/null
calibredb --library-path "$LIB" set_custom translators 1 "译甲&译乙" >/dev/null
calibredb --library-path "$LIB" set_metadata --field rating:4 1 >/dev/null

echo "== 书数量 =="
calibredb --library-path "$LIB" list --for-machine --fields id | grep -c '"id"' || true

echo "== 跑录制器 =="
PARITY_LIBRARY="$LIB" ~/tbvenv/bin/python "$REPO/parity/recorder.py"
