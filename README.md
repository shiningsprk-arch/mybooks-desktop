# mybooks-desktop

mybooks 的 Windows 原生桌面端（免 WSL、免单独安装 Calibre、跟随上游发版）。

立项计划见工作区 `docs/windows-desktop-port-plan-20261005.md`。

## 架构（路线三：纯原生 Windows 后端）

```
Tauri 壳
  └─ backend（PyInstaller onedir，Python + requirements 全套 + shim/calibre）
       ├─ tornado（webserver/* 零修改；path-calibre → shim）
       ├─ calibre-server.exe（常驻子进程，读 = HTTP ajax）
       ├─ calibredb.exe / ebook-meta.exe / ebook-convert.exe（写 / 元数据 / 转换）
       └─ ffmpeg.exe
捆绑：calibre portable + ffmpeg + VC 运行库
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
- 测试口径 CONF（REQUIRE_LOGIN 等四项）与 `BookDownload` 的 Windows root 补丁：
  见启动器注释（Phase 3 平台适配层应把 root 补丁固化）。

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

遗留 Phase 3：回收站恢复 `move_book_from_trash`、`remove_formats(db_only)`、
`delete_book(permanent)`、`create_book_entry(force_id)`、`metadata_to_opf` 完整 OPF、
D 区插件元数据（cbz/djvu/uvz）、prefs sidecar 不影响服务器。

