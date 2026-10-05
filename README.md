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
shim/           （Phase 1 起）shim calibre 包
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
