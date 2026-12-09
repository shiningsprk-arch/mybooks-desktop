# mybooks-desktop

[![build-windows](https://github.com/shiningsprk-arch/mybooks-desktop/actions/workflows/build-windows.yml/badge.svg)](https://github.com/shiningsprk-arch/mybooks-desktop/actions/workflows/build-windows.yml)

mybooks 的 Windows 原生桌面端（免 WSL、免单独安装 Calibre、跟随上游发版）。

立项计划见工作区 `docs/windows-desktop-port-plan-20261005.md`。

## 许可证

本仓（shim / backend / Tauri 壳 / 打包脚本）以 **AGPL-3.0** 发布，全文见
[LICENSE](LICENSE)。

分发的第三方组件保持各自许可：calibre 7.6 为 **GPL-3.0**（未修改的独立程序，
以 `calibre-server.exe`/`calibredb.exe` 等 CLI 方式调用）、FFmpeg 为
**GPL-3.0-or-later**（独立进程，WMA→MP3）、上游 MyBooks 为 **BSD-2-Clause**
（代码未修改，经上游 `--path-calibre` 挂载点加载 shim）。合规说明与来源见
`installer/licenses/NOTICE.txt`；安装包内会带 GPL 全文与 calibre 源码地址。

## 架构（纯原生 Windows 后端）

```
Tauri 壳（tray/单实例/健康检查/首启向导）
  └─ backend（PyInstaller onedir，Python + requirements 全套 + shim/calibre）
       ├─ tornado（webserver/* 零修改；path-calibre → shim）
       ├─ calibre-server.exe（常驻子进程，读 = HTTP ajax；bridge 用户插件 =
       │   UTF-8 路径命名 + 回收站/永久删除/db_only/force_id/prefs 扩展命令）
       ├─ calibredb.exe / ebook-meta.exe / ebook-convert.exe（写 / 元数据 / 转换）
       └─ ffmpeg.exe
捆绑：calibre portable 7.6 + ffmpeg + VC 运行库
构建：GitHub Actions windows-latest（前端 build-spa → PyInstaller → Tauri →
      Inno Setup）；本机只做 backend/Tauri 冒烟，见 .github/workflows/build-windows.yml
```

核心思路：**上游代码零修改**。mybooks `webserver/main.py` 的 `init_calibre()`
本就把 `--path-calibre` 目录插入 `sys.path` 再 `import calibre` —— 把该配置指向
本仓的 `shim/calibre` 包即可。shim 用子进程通道（calibre-server/calibredb）
实现 mybooks 用到的 calibre API 面，不复制 GPL 代码（clean-room）。

## 目录

```
spike/          Phase 0 可行性探针（本机 Windows calibre CLI + 临时书库）
shim/           shim calibre 包（Phase 1：A/C 区读路径 + v4.8 兼容面）
parity/         WSL 真值录制器 / Windows 运行器 / 字段级 diff（核心资产）
tests/          shim 单测 + 夹具库冒烟
tools/          Windows/WSL 集成测试启动器
installer/      （Phase 4 起）Inno Setup 打包
```

## Spike 使用

```powershell
# 环境变量（本机路径不入库）
set SPIKE_CALIBRE_BIN=D:\download\calibre
set SPIKE_TEST_BOOKS=C:\path\to\测试用书

python spike/spike_00_bootstrap.py    # 建临时书库（勿指向真实书库）
python spike/spike_01_server_ajax.py  # calibre-server ajax 能力矩阵
python spike/spike_02_calibredb_write.py  # calibredb 远程写 round-trip
python spike/spike_03_ebookmeta_convert.py # ebook-meta / ebook-convert
python spike/spike_04_latency_wheels.py    # 延迟基线 + wheel 可用性
```

结果 JSON 落 `spike/report/*.json`（gitignored），人工汇总在 `spike/report/spike-report.md`。

## Phase 1 联调（Windows + shim ↔ WSL 真 calibre 基线）

```powershell
# 一次性：Windows venv（Python 3.13）+ mybooks requirements + 两个系统级替代依赖
python -m venv ..\_spike-lib\venv-win
..\_spike-lib\venv-win\Scripts\pip install --no-cache-dir -r ..\mybooks源码\mybooks-latest\requirements.txt
# mybooks Docker 用 apt 的 python3-opencc；桌面端用 pip 替代 + pypinyin 做 ICU 转写
..\_spike-lib\venv-win\Scripts\pip install opencc-python-reimplemented pypinyin

# 跑 mybooks 自带 HTTP 测试套件（handler 级验收；全量需 libcalibre CLI 在 D:\download\calibre）
..\_spike-lib\venv-win\Scripts\python -u tools\run_mybooks_tests_win.py "tests/test_main.py" -q

# WSL 基线对照（真 calibre 7.6）
wsl -d Ubuntu-24.04 -- bash -c 'MYBOOKS_CLONE="/mnt/c/.../mybooks源码/mybooks-latest" ~/mbvenv/bin/python "/mnt/c/.../mybooks-desktop/tools/run_mybooks_tests_wsl.py" tests/test_main.py -q'
```

**验收基线（2026-12-04，mybooks v4.8.x）**：Windows+shim 与 WSL 真 calibre 的
`test_main.py` 全量结果**逐一相同**（16 failed / 49 passed / 1 skipped，失败均为上游
测试漂移）；读路径子集 22 passed / 3 failed 同基线；OPDS 8/8 绿。

启动器关键环境处理（均为联调实测）：
- `PYTHONPATH` 指向 `shim/`（等价 WSL 的 `/usr/lib/calibre` 提前可导入）；calibre
  子进程由 shim 自动剥离该变量。
- `subst X:` 把工作区目录映射成盘符并 `chdir X:\`——mybooks 测试硬编码 `/tmp`、`/data`。
- `SHIM_CALIBRE_CONFIG_DIR` / `SHIM_CALIBRE_CACHE_DIR`：calibre 子进程配置/缓存必须
  可写，否则 calibre-server 在 `XMLConfig.commit` 无限重试、永不监听。
- 测试口径 CONF（REQUIRE_LOGIN 等四项）与 `BookDownload` 的 Windows root 处理：
  见启动器与 `shim/calibre/_shim/platform_win.py`（Phase 3 已固化为平台适配层）。

## Phase 2 写路径（2026-12-05 完成）

**写通道 = calibre-server 的 `/cdb/*` JSON 端点**（不经 calibredb spawn）——与
calibredb/GUI 同一条服务器 Cache 实现路径，目录改名、sort/author_sort 维护、FTS、
封面/格式落盘语义全部由 calibre 自己保证：

| 操作 | 端点 |
|---|---|
| 单书多字段（含 cover base64、added/removed_formats） | `POST /cdb/set-fields/{id}` |
| 空书目（Metadata CANARY wrapper） | `POST /cdb/cmd/add/0` → `['empty', mi]` |
| 删书（垃圾桶） | `POST /cdb/delete-books/{ids}` |
| 自定义列/系列 | 同 set-fields，`#label` / `#label_index` |

`Channel.write_lock`（RLock）串行化所有写；`write_seq` 驱动读缓存失效（行缓存按
`(db_mtime, write_seq)` 失效）。JSON 协议沿用 calibre `serialize.CANARY`（datetime /
set / Metadata 包装），JSON 请求头即可被服务器接受（无需 msgpack）。

实现面：
- `Cache`：`set_field`（series "Name [1.5]" 拆写 index）、`remove_formats`、
  `rename_items`（逐书值替换，merge/大小写语义）、`set_cover`、`set_metadata`、
  `has_format`、回收站 `list_trash_entries`/`delete_trash_entry`。
- `LibraryDatabase`：`set_metadata`（7.6 逐字段规则：force_changes/identifiers 合并/
  user_metadata + #col_index extra）、`set_tags`、`set_custom`、`set_cover`、
  `delete_book`、`add_format`（流/路径双形态）、`import_book`、`create_book_entry`。
- 读侧同步补齐（Phase 1 review P0/P1）：prefs 动态 FIELD_MAP（10+ 列尾部槽位）、
  自定义 series `#x_index`→link.extra、`Metadata.isbn` 赋值/`language`、get_metadata
  `cover_as_data`、`formats(verify_formats)`、categories 语言显示名/评分合并、
  `books_with_same_title` 走 icu_lower、gdad `prefix/authors_as_string/
  convert_to_local_tz`、PATH_LIMIT=40/75 等。

**验收（2026-12-05）**：
- `tests/` 35 passed（含 `test_shim_write.py` 11 项写 round-trip + 10 列/自定义
  series 回归）。
- mybooks `tests/test_calibre_fast.py` 25 passed（真实写语义：set_field/set_metadata/
  set_cover + 行缓存跟随）；test_main 两侧 16 failed/49 passed/1 skipped 同集。
- 对拍 34 op：0 未解释差异，2 known（db mtime 随库拷贝、封面 mtime）。
- 写相关套件（upload/admin/core_api/scan/word_count/catalog/folder）Windows 侧
  只剩与 WSL 基线同源的失败（上游测试漂移/测试库 WAL 状态耦合；`tests/library/*.db-wal`
  会让旧行重放，启动器默认保留历史行为，`MYBOOKS_TEST_CLEAN_WAL=1` 可强制清）。

遗留 Phase 3（2026-12-05 已处理大部分，见下节）：回收站恢复
`move_book_from_trash`、`remove_formats(db_only)`、`delete_book(permanent)`、
`create_book_entry(force_id)`、`metadata_to_opf` 完整 OPF、D 区插件元数据
（cbz/djvu/uvz）、prefs sidecar 不影响服务器。

## Phase 3 平台适配（2026-12-05）

**平台适配层**：`shim/calibre/_shim/platform_win.py` 的 `install()`（启动器/后端
入口在 import webserver 后调用一次，幂等）：
- tornado `StaticFileHandler` 路径校验：mybooks 的 `BookDownload.initialize`
  用 POSIX `root="/"`，而 `parse_url_path()` 返回书库真实绝对路径；tornado 6.6
  的 `_check_in_root` 会按盘符判 403。适配层只对「调用方给出且确实存在的绝对
  文件路径」放行（权限校验已由 BookDownload 完成）；兼容 tornado ≤6.5 的
  classmethod 形态。
- `os.getloadavg`（Windows 无此函数，perf_monitor 只捕获 OSError）→ 零值；
  `os.getuid/geteuid` → 0；shim 根目录的 `pwd.py` 让 webdav 的顶层
  `import pwd` 可导入（chown 失败只记 warning）。
- calibre 子进程环境补 `PYTHONUTF8=1` / `PYTHONIOENCODING=utf-8`（CLI 输出
  中文书名/作者不再按 cp936 乱码）。

**inotify_simple（Windows）**：`shim/inotify_simple.py`，watchdog 后端
（ReadDirectoryChangesW；`requirements-desktop.txt`）+ 无 watchdog 时的 0.2s
轮询兜底。严格按「直接父目录 watch」投递事件、rename 用同一 cookie 配对、
watch 自身删除投 DELETE_SELF——与内核 inotify 语义一致。16 项单测覆盖
CREATE/CLOSE_WRITE/DELETE/子目录/rename/watch 删除/close/轮询后端。

**监控导入 E2E**（`tests/test_e2e_monitor_import.py`，经
`tools/run_mybooks_tests_win.py` 单跑）：真实 `MonitorService` → 放一本自造
EPUB 到监控目录 → `ScanService` 自动 `import_book` → 书库可查到标题；约 20s，
结束后清理书目录。注意该测试不能与 `test_main.py` 同进程连跑（共享全局 app/
service 状态）。

**D 区格式插件元数据**：`calibre.customize.ui.get_file_type_metadata` 不再返回
空 Metadata——`channel.ensure_metadata_plugins()` 把上游 `calibre/plugins`
构建出的 cbz/djvu/uvz zip 注册进 calibre 配置（复制到 `<config>/plugins/`，
并写 `customize.py.json` 的 `plugins`——calibre 不扫描目录，只认这个配置），
再走 ebook-meta 桥读内嵌元数据/封面。插件源查找顺序：
`SHIM_CALIBRE_PLUGINS_DIR` → `sys.system_plugins_location`（mybooks 的
`--path-system-plugins`）→ `<shim>/system-plugins`。无插件源时仍回空 Metadata，
保留 mybooks 自己的文件名编目兜底。

**OPF 导出**：`metadata_to_opf` 重写为完整 OPF 2.0 package（metadata +
guide；application_id/uuid/book_producer 补默认值、creator file-as、
series/rating/timestamp/title_sort/user_metadata、封面 guide reference），
`/get/opf` 导出不再只有 metadata 片段。

**Phase 2 review P0/P1 修复**（子代理对抗 review + 回归测试）：
- **书库目录名带空格**：server 的 `library_id = basename.replace(' ','_')`
  （`srv/library_broker.py`）。原实现用原始 basename → `/cdb/cmd/add` 404
  （导入全挂）、`/ajax/search` 404 被吞成空集。现按该规则计算，复用外部
  server 时以 `/ajax/library-info` 返回的实际 id 为准（value 是 basename）。
- `allow_case_change=False`：服务器 set-fields 端点无此参数；shim 在写前按现有
  item 名做大小写规范化（tags/authors/series/publisher/自定义 text·series·
  enumeration），不再把共享 item 的大小写全局改掉。
- `set_metadata` 作者清空 → `["Unknown"]`（原 `_("Unknown")` 未定义会 NameError）。
- GIF/BMP/WebP 封面先经 Pillow 转 JPEG（服务器只收 jpeg/png；原实现整批
  set-fields 400，连同批其它字段一起丢失）。
- `create_book_entry` 判重改用 Unicode lower（SQLite lower 只折 ASCII，
  西里尔/重音标题会漏判）；`remove_formats` 返回值只含实际删除的格式；
  `string_to_authors` 支持 `&&` 字面量与 `and/with` 拆分；复用外部 server
  退出后自愈重启并重试一次。
- 新增回归：空格库导入+搜索、tags 大小写、空作者、GIF 封面、非 ASCII 判重、
  OPF、插件元数据（共 61 passed / 1 skipped）。

**API 面第二份 review P0/P1（子代理静态审查 + 真值实测，全部已修）**：
- **`meta.set_metadata(stream, …)` 数据丢失**：旧实现把 file-like 写入临时文件后
  删除，原文件零修改但返回成功；mybooks 的「保存元数据到文件」全是
  `open(path,'rb+')`。现直接对真实路径跑 ebook-meta；BytesIO 等非磁盘流写入后
  回写 buffer。`get_metadata` 也会恢复调用方 stream 位置。
- **`get_udc().decode(str)`**：旧实现只接受 bytes，mybooks `utils.ascii_text`
  走 fallback 把中文 `title_sort` 写成 `????`；现返回 ICU Any-Latin 转写
  （与 `filenames.ascii_text` 同口径，`世界文学 → 'Shi Jie Wen Xue '`）。
- **`get_item_id("languages", code)`**：旧实现拿显示名比较，`'zho'` 查不到、
  `'Chinese'` 反而命中（真值相反）；语言分类页因此恒空。现直接比 `lang_code`。
- **`Metadata.smart_update`**：补齐 cover_data 复制（autofill/扫描版插件封面之前
  被丢弃）、replace=True 的 tags/identifiers/user_metadata 全量替换、非 replace
  的 tags/user_metadata 大小写不敏感合并、comments 取更长、languages/series_index
  规则；`Metadata` 默认 authors/author_sort 对齐真值 `['Unknown']`。
- **`get_metadata`**：补文件名 `'Title - Author'` 兜底（无内嵌元数据时不再
  title=Unknown）、`use_libprs_metadata` 时同名 `.opf` sidecar 优先。
- **`set_metadata(ignore_errors=True)`**：改为逐字段写入、单字段失败继续（真值
  protected_set_field 语义）；`force_changes` 批量路径仍非单事务（低优先遗留）。
- **`Cache.all_field_names(field)`**：改为真值签名（tags/authors/formats 等集合），
  WebDAV 标签/作者目录不再恒空；`Cache.get_metadata` 第二位置参恢复为
  `get_cover`；`legacy.get_metadata(index_is_id=False)` 按当前 data 行序取 id。
- **`can_set_metadata` 矩阵**对齐真值（epub/azw3/mobi/azw/pdf/fb2/rtf/odt/htmlz/
  docx/pdb=True；txt/cbz/djvu/uvz=False）；D 区插件只读，不再给「可写」假入口。
- 低风险真值：`fmt_sidx(None)='1'`、`authors_to_string` 转义 `&&`、
  `comments_to_html` 空串/`<p class="description">`/转义、`as_utc(assume_utc=True)`、
  `fromtimestamp(ctime, as_utc=True)`、`parse_date(default=None)`、`get_lang`。

**验收（2026-12-05，第二份 review 后）**：shim `tests/` **107 passed / 1 skipped**
（含 bridge 13 项、djvu 4 项、platform_win 8 项含 HTTP 安全回归、写端点占用重试 5 项）；
E2E 监控导入 1 passed（19.5s）；mybooks `test_calibre_fast.py` 25 passed；`test_main.py`
仍为 16 failed/49 passed/1 skipped 且失败集与基线相同。

**server 侧 bridge 插件（Phase 3.5：让「只对 mybooks 主进程生效」的设置落到
calibre-server 子进程）**：`shim/calibre/_shim/server_plugin.py` 在 spawn server
前被打成 `<calibre-config>/plugins/mybooks_bridge.zip`，并合并进
`customize.py.json` 的 `plugins`（calibre 不扫描插件目录，只认这份配置）。
calibre-server 导入 `calibre.customize.ui` 时会在模块级执行
`initialize_plugins()`，因此插件代码真正跑在 **server 进程**里：

- **书库路径/文件名命名**：patch `calibre.db.backend.DB.construct_path_name` /
  `construct_file_name`。`BOOK_NAMES_FORMAT=utf8`（mybooks 默认）→ 保留 Unicode、
  按 4 字节/字符预算截断（mybooks `utf8_construct_path_name` 口径；Windows
  `PATH_LIMIT=40` 时文件名预算夹到 5，避免 mybooks 原公式在 Windows 上抛
  `ValueError`）；其他值 → stock 命名 + 首字母顶层目录（mybooks
  `bind_topdir_book_names` 语义）。模式由 mybooks 对
  `cache.backend.construct_path_name` 的赋值经 shim DB 的 property setter 记录
  到 Channel，spawn 时以 `MYBOOKS_BOOK_NAMES_FORMAT` 注入插件。
- **补充 stock HTTP 没有的写命令**（注入 `calibre.db.cli.cmd_mybooks_*` 后经
  `/cdb/cmd/{name}/0` 调用）：`mybooks_restore_book`（回收站恢复，calibre
  自己的 `Cache.move_book_from_trash`）、`mybooks_remove_permanent`
  （`remove_books(permanent=True)`）、`mybooks_remove_formats_db_only`
  （只删 DB 记录、保留文件）、`mybooks_create_book_entry`（force_id）、
  `mybooks_set_prefs`（server 进程内写 DBPrefs）、`mybooks_ping`（能力探测）。
- **prefs 对 server 生效**：`config_calibre()` 写的 `expire_old_trash_after`
  （7 天）在 server 未启动时直接写 metadata.db 的 `preferences` 表（calibre
  DBPrefs 同款 JSON），server 启动后自然读到；server 已启动时走
  `mybooks_set_prefs` 在进程内写 DBPrefs（内存缓存 + DB 同时更新）。sidecar
  `.shim-prefs-overrides.json` 仅在两种写路径都失败时兜底。
- **djvu 内嵌元数据**：`get_file_type_metadata(stream, 'djvu')` 不再走
  ebook-meta（frozen calibre 没有 djvu_rs），改由 **backend 进程**的 djvu_rs
  直读（`shim/calibre/_shim/djvu_meta.py`）：title/author/subject/publisher/
  year/keywords/series/ISBN/language/identifier:* + 首页 JPEG 封面，字段映射
  对齐 mybooks 自带 djvu_meta 插件；cbz/uvz 仍走纯 Python 插件 + ebook-meta。

**Phase 3 已知遗留（bridge 后更新）**：
- 运行期新增自定义列：calibre 的 `singleinstance('db')` 是用户级全局互斥体，
  server 在跑时本地 calibredb 建列必失败（mybooks 只在启动早期建列，暂不阻塞）。
- 复用「外部 calibre-server」时不会加载 bridge 插件（插件只写进本进程 spawn 的
  server 配置）；生产默认自起 server，不受影响。
- 低优先 review 项未做：`Metadata` 的 `tags/languages=None` → NULL_VALUES 归一
  （mybooks 编辑流主要传 `[]`）、`rename_items` 标准字段（tags/authors/series；
  mybooks 只用 `#folder`）、`set_metadata` 服务器端逐字段提交非原子（真值单事务）
  与批量 set_field 的逐书 HTTP 往返、回收站条目 cover_path/孤儿过滤。
- 主进程 UTF-8 mode：calibre 子进程已强制 UTF-8；后端主进程 Phase 4 用
  `-X utf8` 启动（当前联调环境 locale 下无乱码）。

## Phase 4 打包与壳（2026-12-05 起）

**目标产物** = 单安装包（免 WSL、免单独装 calibre），安装后桌面快捷方式启动
Tauri 壳 → 拉起 PyInstaller backend → WebView2 打开本机 webserver。

### 目录

```
backend/            PyInstaller 入口（mybooks_backend.py + desktop_env.py + myreader_static_server.py）
installer/          backend.spec / mybooks-desktop.iss / fetch_vendor.ps1 / licenses
desktop/            Tauri 2 壳（Rust）+ 首启向导页（纯 HTML，无前端构建）
tools/build_myreader_static.py  MyReader 静态导出（patch overlay，产物 build/myreader-static）
tools/build_backend.py   构建 backend onedir + 生成 calibre 插件 zip（含 myreader-static）
tools/stage_release.py   组装 Inno 输入目录
.github/workflows/build-windows.yml   CI 全流程出包
```

### backend 引导（backend/desktop_env.py）

上游 Docker 布局（`/data/...`）与 Windows 单用户安装的差异全部在启动器里消化：

- **数据目录**：安装目录下的 `data\`（默认 `%LOCALAPPDATA%\Programs\MyBooks\data`），
  **书库**：安装目录下的 `library\`；calibre 在 Windows 硬性要求书库路径 < 75 字符，
  安装路径过长时自动退回 `%USERPROFILE%\MyBooks Library`。卸载不删 data/library，
  首启向导不再要求填写任何路径。
- **设置注入**：每次启动原子重写 `<data>/settings/manual.py`（`settings_path`/
  `html_path`/`with_library`/`user_database`/`TOOL_ROOT`/`CACHE_DIR`/…）。
  mybooks 的安装页/设置页会整份重写 `auto.py`，路径键放 `manual.py` 才不会被抹掉；
  启动器还会在 import webserver 前把 `auto`/`manual` 按路径预装进 `sys.modules`，
  避免系统里恰好存在的 `/data/books/settings`（Windows 上 `C:\data\...`）串配置。
  桌面端默认使用随包的 MyReader 静态阅读器（`EPUB_VIEWER=PDF_READER=MyReader`）；
  静态产物缺失或静态服务器启动失败时自动回退 `EPUB_VIEWER=epubjs.html` /
  `PDF_READER=pdfjs.html`。
- **上游硬编码路径补丁**（`patch_upstream_paths`，import webserver 后、make_app 前）：
  `resource_service.RESOURCES_DIR`、`cover_background.COVER_BACKGROUND_DIR`、
  `TrashManager.UPLOAD_TRASH_PATH`、`admin.LOG_PATH`、`constants.PROFILE_LOG_PATH`、
  `BaseTool.TOOL_DATA_ROOT`、`scan.SERVER_BROWSE_ROOT`（桌面单用户允许浏览用户主目录）、
  `webmain.CUSTOM_COVER_IMAGE`。
- **首次运行**：`ensure_library` 用 `calibredb --with-library <lib> list` 建空书库
  （不依赖进程退出——建库后 calibredb 可能卡在 close）；`_db_ready` 缺 `readers`
  表时以子进程 `--syncdb` 建表（与 Docker `server.py --syncdb` 同路径）。
- **生命周期**：写 `<data>/backend.json`（pid/port/control_port/token），本地控制端口
  提供 `/health` 与带 token 的 `/shutdown`；SIGTERM/SIGINT 走 IOLoop.stop；退出时
  atexit 停 calibre-server 并删状态文件。上游 `main()` 在 IOLoop 退出后会 import
  `flask.ext.sqlalchemy`（Docker 同样没装 flask）——启动器注入 no-op 模块 +
  `Application.import_name`，保证优雅退出码 0。
- **静态根安全**（Phase 3 review P0）：`platform_win.install()` 只包装
  `BookDownload.initialize`，每次请求把 `self.root` 设为当前书库目录；**不再**
  全局 patch `StaticFileHandler`（旧实现可被 SPA catch-all 的 `/C%3A/...` 读取任意
  文件，已加真实 HTTP 回归测试）。
- **SPA history fallback**：桌面端 `SpaStaticHandler` 补了 nginx 等价的
  `try_files $uri /index.html`（`desktop_env.spa_fallback_allowed`），刷新/直达
  `/book/1` 不再 404；`/api|/get|/read|/readerx|/opds|/webdav` 与静态资源前缀
  不回退（`/series/Vol.1` 这类带点分类页仍正常回退）。
- **设置保存不再触发整进程重启**：上游在 `VERSION == "v0.0.1"` 时把 Tornado
  `autoreload` 打开，保存设置重写 `settings/auto.py` 会触发 `re-exec`；frozen 后
  argv 带的是上游 tornado 参数，argparse 直接报未识别参数，壳再健康重启。
  桌面端把 `tornado.autoreload.start` patch 成 no-op；只有少数 restart-required
  设置走 `SettingSaver.restart_async`，并改为 `IOLoop.stop`（atexit 正常停
  calibre-server），不再 `os._exit(0)`。
- **内置阅读器静态资源**：Tornado `Application` 会按 `static_path` 自动注册
  `/static/` 前缀的 StaticFileHandler，root 是 `app/dist`，导致
  `/static/epubreader/*` 被映射到 `app/dist/epubreader/*` 而 404。桌面端把
  `static_url_prefix` 挪到 `/__mybooks_static__/`，`/static/*` 由
  `SpaStaticHandler`（root=app/dist）正确服务。
- **MyReader 静态阅读器**（`backend/myreader_static_server.py`）：安装包内是
  MyReader v0.10.0 的 `next build` 静态导出（`output: 'export'`，无 Node 运行时），
  由独立 Tornado 线程托管默认 `127.0.0.1:9100`（`MYBOOKS_READER_PORT` 可改，
  占用时自动换空闲端口）。MyBooks `SpaStaticHandler` 把 `/readerx/*` 302 到该端口；
  非 MyReader 路径（`/book/*`、`/api/*`、`/get/*`、`/opds*` 等）反代回 MyBooks。
  `/api/mybooks/*` 兼容层补齐静态导出缺失的 Next API：whoami/local-file(HEAD+Range,
  epub/pdf/fb2/cbz)/proxy/cover/avatar/site-dict/mydict/baike/download/client-log。
  `runtime-config.js` 由静态构建生成并实际加载，`apiBaseUrl`/`nodeBaseUrl` 为空串
  （同源 `/api`），不会回退到 web.mybooks.top/node.mybooks.top；`/reader?ids=` 由
  `ReaderAccessGuard` 做 whoami 门禁（app-router 页面同样生效）。
  `/mydict/*` 是安全边界：Host 白名单（默认仅 loopback + 实际端口，
  `MYBOOKS_READER_ALLOWED_ORIGINS` 可加 LAN / 反代 origin）、Origin/Sec-Fetch-Site 同源、
  写操作要求 JSON 与 MyBooks 登录（账号须 `canRead && isActive`）、资源响应只回白名单头
  （不透传 Set-Cookie/ACAO）。LAN / 反代场景下该变量要同时列出阅读器 origin
  （如 `http://192.168.5.20:9100`）和浏览器可见的 MyBooks origin
  （如 `http://192.168.5.20:8080`）；后者会映射到内部 MyBooks origin
  （proxy/download/site-dict）。
  origin 的 scheme 取 `X-Forwarded-Proto`（TLS 在反代终止）；无端口的 loopback
  默认端口 origin **不会**隐式放行，反代必须把 `http://host` / `https://host`
  显式加入 `MYBOOKS_READER_ALLOWED_ORIGINS`，避免 raw client 用 `Host: localhost`
  绕过监听端口校验。
  guest/share 访客拒绝字典设置同步（避免共用 999999 文件互读 MyDict token）。
  Tauri 壳每 5s 读控制端 `/health`：MyBooks 正常但 `reader` 不健康（`reader_port`
  非空且 probe 失败）时走现有后端重启路径（连续 2 次失败才重启）；静态层缺失时
  `reader_port` 为 null，不会误判。
- **MyReader 静态构建**（`tools/build_myreader_static.py`）：对 MyReader 固定
  commit `968cc685593c2d51a357943aab84f0de0b40bb4f` 应用
  `tools/myreader_static/patches/*.patch`（`NEXT_OUTPUT_EXPORT`、webpack
  构建、`/reader?ids=` 路由、runtime-config 生成并加载、CBZ），构建后还原源码；
  校验 `readerx/open.html`、`reader.html`、`reader.txt`、`_next/static/chunks`、
  `vendor/pdfjs`、`runtime-config.js`，并拒绝 stale `sw.js`/`swe-worker-*`。
  产物 `build/myreader-static`（约 50 MB，513 文件），不入库。
- **calibre 写完 500 重试**：Windows 上 calibre 改 title/authors 前会检查书目录
  文件占用；阅读器/扫描/杀软短暂持有 TXT 句柄时 calibre-server 回 500（响应体
  为空，细节在 `.shim-logs/calibre-server.log`）。`Channel._write_post` 等一拍读
  server 日志，确认 `WinError 32` 后指数退避重试（20s 总 deadline；`/cdb/cmd/add`
  非幂等不重试）。
- **EPUB/PDF/FB2/CBZ 阅读 E2E**：真实 frozen backend + 真实 calibre 书库验证
  `/read/1` → `/readerx/open` → MyReader 静态服务器；`local-file` 对四种格式
  返回正确 MIME 并支持 HEAD/Range。另用 Playwright（本机 Chromium）跑真实
  MyReader JS 流程并截图确认四种格式正文渲染（截图不入库）。
- **重装重置数据**：卸载会保留 `{app}\data` 与 `{app}\library`，升级/重装会沿用
  旧库和 `auto.py`（包括管理员密码）；需要全新初始化时手动删除这两个目录再安装。
- **阅读链接**：Tauri 注入脚本对 `/read/<id>` 这类后端路由不再走前端 router
  （上游 generic `/:meta/:name?` 会接住并请求 `/api/read/1` → 404），改为整页导航；
  主窗口的 `on_navigation`/`on_new_window` 会拦截它并打开**独立阅读窗口**，
  书库/详情页留在原窗口，可同时打开多本。

### Phase 5（2026-12-09）：导航、局域网/HTTPS/常驻、TTS 与有声书

- **顶部导航条**：注入脚本在 Vuetify `v-app-bar` 内加「返回 / 前进 / 刷新 / 重启服务」
  四个按钮（Alt+←/→ 快捷键；重启带确认）。Vue 重渲染删掉节点时 MutationObserver
  自动补回；按钮只在 `http(s)` 页面出现，首启向导页不显示。
- **阅读新窗口**：`/read/<id>`、`/readerx/*`、`/reader/*` 在主窗口被拦截，改用
  独立 `reader-N` Tauri 窗口打开；主窗口正常接收后端重启/崩溃后的重新导航。
- **局域网访问**：托盘勾选「允许局域网访问」后，backend 绑定 `0.0.0.0:8080`，
  MyReader 静态层绑定 `0.0.0.0:9100`；`desktop_tls.lan_origins()` 自动把所有本机
  网卡地址加入 reader 的 Host/Origin 白名单（不再需要手工填
  `MYBOOKS_READER_ALLOWED_ORIGINS`）。手机/平板访问 `http://<局域网IP>:8080`。
  Windows 首次监听会弹防火墙授权，需允许专用网络。
- **HTTPS**：托盘勾选「启用 HTTPS」后 backend 在**同一端口**直接以 TLS 监听
  （`tornado.httpserver.HTTPServer(ssl_options=...)`，不依赖 nginx）；MyReader
  静态层复用同一个 `SSLContext`。证书缺失时用 `cryptography` 自动生成自签证书
  （SAN 覆盖 localhost/127.0.0.1/本机所有网卡，10 年有效），Tauri WebView2 用
  `--ignore-certificate-errors` 接受本机自签证书；局域网其他浏览器需手动信任。
  设置页「更新 SSL 证书」现在**真正生效**：上游 `SSLHandlerLogic` 的
  `nginx -t`/`service nginx reload` 被替换为 `SSLContext.load_cert_chain()` 热加载，
  不重启服务、不断开现有连接；未启 HTTPS 时上传也会保存，供下次开启使用。
- **常驻**：托盘新增「开机自动启动」「阻止系统休眠」（`SetThreadExecutionState`，
  10s 续期）；关闭主窗口仍是收进托盘、后端/calibre/扫描/同步继续跑；健康检查失败
  连续 2 次自动重启（含 MyReader 静态层）。设置写入 `desktop.json`，重启后保持。
- **Edge TTS 朗读**：CI 从上游 `third-party/edge-tts` submodule（GPL-3.0，独立包）
  安装并打进 backend；MyReader 的 Edge TTS 先走 wss，失败后走
  `/api/mybooks/proxy/tts/edge` → MyBooks `/api/tts/edge`（服务端 `edge_tts`
  代理，返回 MP3 + `X-TTS-Word-Boundaries`）。桌面端不再缺依赖，朗读/词级高亮可用
  （需要联网）。
- **EPUB/TXT → 有声书**：上游 `webserver/epub_to_audio` submodule（MIT）随包分发；
  `EpubToAudioWorker` 的 `python3 main.py` 在 frozen 后端改为
  `mybooks-backend.exe --epub-to-audio-worker` 隐藏模式（runpy 加载源码）。
  只有 TXT 的书在管理员点「转有声书」时先由 calibre `ebook-convert` 生成临时
  EPUB（异步线程执行，不阻塞 IOLoop；按 TXT mtime 缓存），再走原 EPUB→音频链路。
  输出在 `<data>/audios/<book_id>`，需要联网调用 Edge TTS。
- **P2/P3 修复**：MyDict 资源转发支持 Range/206/Content-Range；非法端口返回 400；
  字典设置拒绝 NaN/Infinity；封面/头像响应加 `CSP: sandbox`；代理把上游
  `Location: http://127.0.0.1:<port>/...` 改写为浏览器可见 origin；CI 下载的
  MyReader artifact 校验全部关键文件并拒绝 stale service worker。
- **审查后加固**：MyDict `query`/`res`/`server-query`/`server-vocab` 全部要求
  真实 MyBooks 账号（guest 不再能借公开书单的隐式 guest 身份使用字典中继）；
  LAN 来源同样。TXT→EPUB 改为唯一临时文件 + zip/EPUB 结构校验 + 原子
  `os.replace` + 每本书锁，避免超时/并发留下半成品缓存。frozen worker 入口调用
  `multiprocessing.freeze_support()`，并把 cwd 切到数据目录
  （`audiobook_generator` 的 `logs/` 是相对 cwd 的）；`ebook-convert` 子进程
  剥离 `_PYI_*`/`PYTHONPATH`，TEMP 不可写时回退到 `<data>/calibre-tmp`。
  Tauri 为主窗口 remote origin 生成最小 app ACL：`default` 给本地首启页，
  `remote` 只给 `http(s)://127.0.0.1:*`/`localhost` 的
  `allow-restart-backend`（不含 `core:default`）；主窗口导航只允许 Tauri 页面和
  当前 backend/reader 端口，其他 loopback 服务/外链交系统浏览器。
  WebView2 参数保留 wry 默认项；阅读器窗口也应用 `MYBOOKS_WEBVIEW_DATA_DIR`。
  自签证书改为 leaf（`ca=False` + KeyUsage/EKU），用
  `data/ssl/.mybooks-self-signed` 标记区分自签/用户证书；SAN 不覆盖当前网卡/
  主机名时自动重生成，用户上传的证书不会被覆盖。转发到 MyBooks 的
  `X-Forwarded-*` 只信任回环反代来源，直连 LAN 请求由阅读器生成真实值。


### 构建与打包

```powershell
# 上游语音/有声书子模块（HTTPS URL，CI 只拉这两个）
git -C ..\mybooks源码\mybooks-latest submodule update --init third-party/edge-tts webserver/epub_to_audio
python -m pip install ..\mybooks源码\mybooks-latest\third-party\edge-tts

# MyReader 静态导出（首次/上游变更后；需 Node 24 + pnpm 11，产物不入库）
python tools\build_myreader_static.py --source ..\myreader --out build\myreader-static

# backend（本机冒烟用；正式产物走 CI）
..\_spike-lib\venv-win\Scripts\python.exe tools\build_backend.py --mybooks ..\mybooks源码\mybooks-latest --myreader-static build\myreader-static
.\dist\mybooks-backend\mybooks-backend.exe --print-layout

# 壳（需要 MSVC Build Tools；本机未装时交给 CI；MinGW 开发检查见下）
cd desktop\src-tauri; cargo check; tauri build --no-bundle

# 本机无 MSVC 时的 GNU 检查（需 rustup toolchain stable-x86_64-pc-windows-gnu）
cargo +stable-x86_64-pc-windows-gnu check
cargo +stable-x86_64-pc-windows-gnu test

# 组装 + Inno（CI）
powershell -File installer\fetch_vendor.ps1 -Stage dist\vendor
python tools\stage_release.py --shell desktop\src-tauri\target\release\mybooks-desktop.exe
ISCC.exe /DMyAppVersion=0.1.0 /DSourceDir=<abs>\dist\stage installer\mybooks-desktop.iss
```

- **PyInstaller**（`installer/backend.spec`）：`shim/` 作为**数据目录**（不是 PYZ，
  bridge 插件要按磁盘路径读 `server_plugin.py`）；`webserver` 代码进 PYZ、i18n/
  resources/toolbox 数据走 `collect_data_files`；`app/dist` 与 `system-plugins`
  一起落 `_internal`；`excludes=calibre/inotify_simple/pwd`（运行时由 shim 提供）；
  pyzbar 的 DLL 用 `collect_dynamic_libs` 显式收集。含 MyReader 静态树后产物约 310 MB。
- **Tauri 壳**（`desktop/`）：单实例（第二次启动唤起窗口）、托盘（左键/双击直接
  唤起主窗口，右键菜单：打开/浏览器打开/重启服务/退出）、关闭窗口=收进托盘、
  5s 健康检查（失败 2 次自动重启 backend；mybooks 安装页完成后的 `os._exit(0)`
  也靠它拉起）、首启向导写 `%APPDATA%\top.mybooks.desktop\desktop.json`、开机自启
  用官方 autostart 插件。
  backend 拿 `MYBOOKS_PARENT_PID`，每 3s 探活壳进程——壳崩溃后端与 calibre-server
  一起退出，不留孤儿。窗口在 setup 里显式创建（`MYBOOKS_WEBVIEW_DATA_DIR` 可改
  WebView2 用户数据目录，便于受限环境/测试）。
- **安装器**（`installer/mybooks-desktop.iss`）：`{localappdata}\Programs\MyBooks`，
  最低权限安装；卸载先 taskkill 壳/backend/calibre-server；`data\` / `library\` 保留。
- **第三方**（`installer/fetch_vendor.ps1`）：calibre portable 7.6.0 自动化安装
  （该安装器没有 `/S`，`argv[1]` 即目标目录，且要求 `<target>\Calibre Portable`
  全路径 <59 字符，故用 `C:\mb-calibre-portable` 短路径再拷进 stage）、ffmpeg
  essentials、GPL-3.0 全文与来源说明；calibre 以**未修改的独立程序**分发（GPL-3
  合规见 `installer/licenses/NOTICE.txt`）。

### CI（GitHub Actions，安装包只在这里编译）

`.github/workflows/build-windows.yml`（`workflow_dispatch` 或 `v*` tag）：
`myreader-static` job（Node 24 + pnpm 11 + MyReader v0.10.0 + patches）先产出
`build/myreader-static` artifact；`build` job checkout 上游 mybooks ref → 初始化
`third-party/edge-tts` + `webserver/epub_to_audio` 两个 HTTPS submodule → Python
3.13 + mybooks requirements + requirements-desktop + `pip install third-party/edge-tts`
→ Node 18 `npm ci && npm run build-spa` → 下载并**逐项校验** MyReader artifact →
`tools/build_backend.py --myreader-static` → Rust + `tauri build --no-bundle` →
`fetch_vendor.ps1` → `tools/make_test_fixture.py`（用解包出的 7.6 calibredb 现场建
6 本合成书 + 9 个自定义列 + 种子值）→ **`pytest tests`**（`SHIM_CALIBRE_BIN` 指向
calibre 7.6，跑完整 shim 矩阵，含 smoke/写 round-trip/bridge/MyReader 静态层/TLS/
有声书命令重写）→ `stage_release.py` → `choco install innosetup` → ISCC → 上传
artifact。缓存 pip/npm/pnpm/cargo，避免重复解析依赖。

**首次全绿（2026-12-05）**：[run 47497316413](https://github.com/shiningsprk-arch/mybooks-desktop/actions/runs/47497316413)
（19 分钟，含 7.6 测试矩阵与 ISCC），产物
`MyBooks-Desktop-Setup-0.1.0-dev.5.exe`（artifact 约 382 MB，含 calibre 7.6 +
backend + ffmpeg；manual run 的版本号是 `0.1.0-dev.<run_number>`，tag 构建用 tag 版本）。
首次跑顺前修掉的三处一次性问题：calibre portable 安装器没有 `/S`（`argv[1]` 才是
目标目录，且路径 <59 字符）、Inno 缺 `SetupIconFile`、Inno 官方不带
`ChineseSimplified.isl`（已随仓）。

**安装后实测修复（2026-12-05，未发新版）**：
- **遗留 calibre-server 孤儿**：安装页完成时 mybooks `os._exit(0)` 重启 backend，
  atexit 不执行 → calibre-server 残留并占全局互斥体，之后所有写操作报
  “另一个 calibre-server 正在运行”。修复：子进程挂 Windows Job Object
  （`KILL_ON_JOB_CLOSE`，backend 怎么死都会被系统回收）+ 启动时用 psutil 按
  「命令行包含本书库路径」回收无 pid 文件的孤儿（pid 文件仅兜底）。
- **`target="_blank"` 链接无反应**：Tauri/WebView2 默认 Deny 新窗口。页面注入脚本
  把同源 `_blank` 交给 Nuxt router 客户端跳转（`/book/1` 这类动态路由整页加载会
  404），外链交系统默认浏览器；Rust `on_new_window` 兜底。
- **新导入的书首页不显示（最长 5 分钟）**：上游推荐特征快照 TTL=300s 且异步重建。
  desktop 在首页请求时检测 `metadata.db` 变化并同步重建推荐索引，导入后第一次
  首页请求即可看到新书（含封面/缩略图）。

### Phase 4 已知遗留

- 本机没有 MSVC Build Tools / Inno Setup：Tauri 壳已用 MinGW GNU target
  `cargo check/build` 通过并实测拉起 frozen backend（本机 `%LOCALAPPDATA%` 不可写，
  用 `MYBOOKS_WEBVIEW_DATA_DIR` 把 WebView2 用户数据改到可写目录）；**CI 已用
  windows-latest + MSVC + choco innosetup 出包成功**。
- CI 首次可能踩的上游点：Nuxt2 `npm run build-spa` 的 eslint/Node 版本、calibre
  portable 解包路径、Inno `ChineseSimplified.isl` 是否随包。均为一次性适配（已解决）。
- WebView2 依赖：安装器按 Win10 19041+ 设计（系统自带 Edge WebView2）；更老系统
  需要额外 bootstrapper（Tauri 配置已留 `webviewInstallMode`，Inno 侧尚未接）。
- 自动更新（Tauri updater）未接；Phase 5 与 Release 一起做。
- 首启向导只展示安装目录下的 `data\` / `library\` 位置和开机自启开关，不再要求输入路径。

