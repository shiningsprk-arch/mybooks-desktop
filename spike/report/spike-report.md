# mybooks Windows 桌面端 — Phase 0 Spike 报告

> 2026-10-05。环境：Windows 10/11 本机 + `D:\download\calibre`（**calibre 9.6** frozen 桌面版，全套 CLI 可用）+ 15 本测试书（14 epub + 1 txt）。
> 临时书库 `<工作区>\_spike-lib\library`（gitignored，一次性）。
> 原始数据：`report/spike_0{0-4}_*.json`（gitignored，含真实书名，不入库）。
> ⚠ 本机 9.6 实测；**mybooks 生产钉 calibre 7.6 portable，Phase 4 打包前须在 7.6 上复核 ajax 字段与 CLI 行为**。

## 结论：GO（无 kill 项）

三条 kill criteria 全部通过：ajax 字段覆盖充足、写延迟全部 <2s、未见无法弥合的语义差异。
唯一的版本注意点：本机验证在 9.6 上完成，7.6 复核列入 Phase 4 前置任务。

## 1. 关键数字

| 项 | 结果 | 目标 | 判定 |
|---|---|---|---|
| calibre-server 冷启动→就绪 | ~1.0s | — | ✓ |
| ajax 全端点延迟（20 次采样） | p50 13–32ms / p95 ≤33ms | <100ms | ✓ |
| 并发 10×search | 总 12ms | — | ✓ |
| calibredb set_metadata（远程，含 spawn） | 547–580ms | <2s | ✓ |
| calibredb set_custom（远程） | ~505ms | <2s | ✓ |
| calibredb add_format（远程上传） | 1.64s | <2s | ✓ |
| calibredb add 单本 / 带元数据 | 698 / 712ms | <2s | ✓ |
| calibredb add 批量 3 本 | 3.5s ≈ 1.17s/本 | 摊薄可接受 | ✓ |
| calibredb remove --permanent | 580ms | <2s | ✓ |
| ebook-meta get（epub/txt/fb2） | 318–365ms | — | ✓ |
| ebook-meta set round-trip（epub，10 字段） | 624ms，ISBN/语言写回验证 | — | ✓ |
| ebook-convert epub(292KB)→azw3(498KB) | ~2.1s | — | ✓ |
| fetch-ebook-metadata（ISBN→Google） | 3.9s，返回 title/authors/publisher/comments | — | ✓（identify 桥可用） |
| djvu-rs Windows wheel | **0.39.0 cp312/cp313 都有**（钉版 >=0.37,<0.40 范围内） | — | ✓ 风险解除 |
| pyicu Windows wheel | **无**（0.40.x 才开始带 win wheel，钉 pyicu 无解） | — | ⚠ 走 Python 默认 collation 兜底（计划已预判） |

## 2. ajax 能力矩阵（读路径）

| 能力 | 端点 | 实测 |
|---|---|---|
| 书列表（分页） | `GET /ajax/books/{lib}?sort_by=timestamp&num=100` | ✓ 29 键/本 |
| 单本元数据 | `GET /ajax/book/{id}/{lib}` | ✓ 29 键 |
| mybooks 需要的字段 | title/title_sort/authors/author_sort(+map)/tags/rating/publisher/comments/identifiers/languages/pubdate/timestamp/last_modified/series(+index)/cover/thumbnail/formats/**format_metadata**/main_format/**user_metadata**/user_categories/uuid | 全覆盖 |
| 每格式路径+大小+mtime | `format_metadata.{fmt}.path/size/mtime`（**绝对路径**） | ✓ —— 磁盘直读连路径计算都省了 |
| 自定义列值 | `user_metadata['#label']['#value#']`（9 列全在） | ✓ |
| 分类树 | `GET /ajax/categories/{lib}` | ✓ **含自定义列分类**（Book Category/Translator 在列）；条目带 hex-encoded url `/ajax/category/{hex}/{lib}` |
| 搜索表达式 | `GET /ajax/search/{lib}?query=`（返回 dict 带 `book_ids`，**非裸数组**） | ✓ 全透传：title/authors/tags 精确+contains、`rating:>=4`、`#category:"=…"`、`#book_count:>=1`、`#book_type:=1`、`A and B` 组合 |
| 相对日期 | `date:>36500daysago` ✓（`daysago:36500` 裸值 ✗ 返回 0；mybooks 未用 daysago，仅信息项） | ✓ |
| 非法表达式 | `foo:::bar` → HTTP 200 + 0 结果（**不报错**）——shim 错误语义要自己包一层 | ⚠ 记录 |
| 封面/缩略图 | `GET /get/cover/{id}?library_id=` ✓、`/get/thumb/{id}` ✓（旧式 `?id=` 路由 404） | ✓ |
| 格式文件 | `GET /get/epub/{id}?library_id=` ✓（`/get/fmt-epub/{id}` 404，格式名直连） | ✓ |

`ajax/book` 无顶层 `size`/`format_details` 键，但 `format_metadata` 完整覆盖（size+path+mtime），无缺口。

## 3. 写路径（calibredb --with-library http://…/#lib，服务端 --enable-local-write）

| mybooks 需求 | calibredb 通道 | 实测 |
|---|---|---|
| set_field（title/tags/rating） | `set_metadata --field k:v` | ✓ 547ms |
| set_field（自定义列 49×） | `set_custom <col> <id> <value>`（**参数序 = column id value**） | ✓ ~505ms，text/int/comments 三型都过 |
| create_book_entry | `add --duplicates --title --authors A&B --tags --series --series-index` | ✓ 712ms，全字段回读正确（authors 按 & 拆分 ✓） |
| import_book | `add [--duplicates] <files...>` | ✓ 单本 698ms / 批量 1.17s/本 |
| add_format / remove_formats | `add_format` / `remove_format` | ✓ 1.64s / 618ms |
| delete_book | `remove --permanent` | ✓ 580ms |
| books_with_same_title | ajax search `title:"=X"` | ✓ |
| rename_items（批量改名标签/作者） | **calibredb 无 rename 命令**（子命令清单核实） | ⚠ 缺口：逐本 set_metadata 循环，或停服本地直接改库，或探 `/cdb/cmd` RPC |
| create_custom_column（启动期 9 列） | `add_custom_column` **仅本地模式**（远程 rc=1） | ⚠ shim 首跑流程：起 server 前先本地建列 |
| 内部 RPC | `/cdb/cmd/list`、`/cdb/cmd/set_metadata` 返回 400 "args are not valid encoded data"（端点存在、非 401） | 机会项：Phase 1 逆出编码可绕过 spawn 开销（非依赖项） |

写并发语义：服务器带 `--enable-local-write` 时本机免鉴权可写；mybooks 侧保持单写队列串行化即可（计划 §5 既定）。

## 4. 格式元数据与转换（B 区）

- `ebook-meta` get/set round-trip 全过（epub + fb2）。选项名注意：`--comments`（非 --comment）、`--date`（非 --pubdate）、`--authors` 用 & 分隔。
- epub round-trip 验证 ISBN `isbn:9780000000001` 与语言 `zh-CN` 真实写进包内。
- **fb2 写边界（9.6 复现 7.6 已知行为）**：title/authors/tags/publisher 写入；**language/isbn 不落盘** → mybooks 自带 `supplement_fb2_fields`（lxml 后处理）仍然必要，架构不受影响。
- `ebook-convert` epub→azw3 ~2.1s（292KB 样本），转换链通道可用。

## 5. identify 路线定夺

- **主路线（定）**：clean-room 直连 **Google Books API**（mybooks `plugins/meta/calibre/api.py` 实际只用 Google(ISBN)+Amazon 两源；Google 侧结构化 JSON 简单可靠）。
- **兜底（已验证可用）**：`fetch-ebook-metadata.exe --isbn …` 桥（3.9s 出结果，文本解析 + `Using proxies` 行过滤）。Amazon 侧如需保留走此桥，不走爬虫重写。

## 6. 坑清单（shim/打包必须吸收）

1. **书库路径 <75 字符**（calibre 全平台硬限）：`%LOCALAPPDATA%\MyBooks\library` 对长用户名会炸——首跑向导必须校验长度并允许自定义库路径。
2. **calibredb 远程模式 stdout 尾部追加 `Using proxies: {...}`**（读 Windows 系统代理，`NO_PROXY` 环境变量无效）——所有 stdout 解析用 `raw_decode`/行过滤，不能裸 `json.loads`。
3. **calibredb add 默认查重跳过**——shim 必须显式 `--duplicates`（mybooks 有自己的查重/合并逻辑）。
4. **set_custom 参数序 = `column id value`**（文档直觉常写反）。
5. `/ajax/search` 返回 dict（`book_ids` 键）非裸数组；非法搜索表达式返回空结果而非错误。
6. `/get/epub/{id}` 是格式文件路由（`/get/fmt-epub/{id}` 404）；cover 旧式 `?id=` 路由已删。
7. 远程 `add_custom_column` 不可用 → 首跑先本地建 9 列再起 server。
8. CLI 输出本地化（中文 Windows 出中文 usage/错误）——脚本别匹配英文措辞，匹配 rc。
9. 相对日期语法 `date:>Ndaysago`；`daysago:N` 裸值恒 0 结果。
10. pyicu 无 win wheel → `sort_key` 走 Python 默认 collation（对拍时排序语义差异要登记，仅影响同分次序）。
11. proxy 探测行说明 calibre 会尝试走系统代理——对 127.0.0.1 目标 Windows 默认 bypass，实测无延迟影响；如遇用户全局 VPN 异常，shim 可按需处理。

## 7. 对 Phase 计划的修订建议

- Phase 1 读路径：直接以 `format_metadata` 为文件路径来源（原计划"磁盘布局计算"可简化）。
- Phase 2 写路径：rename_items 缺口方案二选一（逐本 set_metadata 循环 <N 本可接受；或停服本地改库）。
- Phase 4 打包：calibre portable 7.6 上复核 §2/§3 矩阵（spike 脚本可直接重跑：`SPIKE_CALIBRE_BIN` 指向 portable 解包目录即可）。
- 风险登记簿更新：djvu-rs 风险**解除**（0.39.0 cp312/cp313 wheel 在钉版内）；icu 排序风险维持（无 wheel）。
