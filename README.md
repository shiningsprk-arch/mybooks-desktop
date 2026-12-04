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

