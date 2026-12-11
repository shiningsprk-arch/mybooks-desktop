# MyBooks Desktop

Windows 原生桌面版 **MyBooks**：不用 Docker、不用 WSL、不用单独安装 calibre，下载安装包即可使用。

[![build-windows](https://github.com/shiningsprk-arch/mybooks-desktop/actions/workflows/build-windows.yml/badge.svg)](https://github.com/shiningsprk-arch/mybooks-desktop/actions/workflows/build-windows.yml)

## 功能亮点

- **开箱即用**：安装包自带 calibre 7.6、FFmpeg 和 Python 运行环境；WebView2 使用系统组件，缺失时安装器会自动补装。
- **完整的 MyBooks**：书库管理、元数据编辑、格式转换、书单/标签/作者、阅读统计、用户与权限、工具箱等服务器版功能全部保留。
- **内置 MyReader 阅读器**：EPUB / PDF / FB2 / CBZ 直接在桌面端阅读，不依赖浏览器插件。
- **独立阅读窗口**：点开一本书会新开窗口，书库和详情页留在原窗口，可同时阅读多本。
- **顶部导航条**：主窗口顶栏右侧有返回 / 前进 / 刷新 / 重启服务四个按钮，支持 `Alt+←`、`Alt+→`。
- **Edge TTS 朗读**：支持在线语音朗读和词级高亮（需要联网）。
- **EPUB / TXT → 有声书**：管理员可一键生成 MP3 有声书；只有 TXT 的书会先自动转成 EPUB。
- **局域网访问**：手机、平板、其他电脑可以通过局域网 IP 访问书库。
- **HTTPS**：一键开启 HTTPS，自动生成自签证书；也可以在设置页上传自己的证书，保存后立即生效。
- **常驻托盘**：关闭窗口不退出，后台扫描、同步、转码继续运行；支持开机自启和阻止系统休眠。
- **自动恢复**：后端或阅读器异常时自动重启，托盘里也可以手动重启服务。
- **OPDS / WebDAV**：电纸书、阅读器 App、同步工具可以直接连接。

## 下载安装

前往 [Releases](https://github.com/shiningsprk-arch/mybooks-desktop/releases) 下载最新的 `MyBooks-Desktop-Setup-*.exe`（目前为开发预览版）。

**系统要求**

- Windows 10 2004（build 19041）及以上，或 Windows 11
- 64 位系统
- Microsoft Edge WebView2（Windows 11 通常已自带；安装器在缺失时会自动在线安装）
- 约 1.5 GB 磁盘空间（安装包约 400 MB，安装后程序约 1.1 GB，书库另计）

**安装位置**

- 程序：`%LOCALAPPDATA%\Programs\MyBooks`
- 数据：`<安装目录>\data`
- 书库：`<安装目录>\library`
- 如果安装路径过长，书库会自动放到 `%USERPROFILE%\MyBooks Library`

卸载或升级**不会删除** `data` 和 `library`，重装后会继续使用原来的书库和管理员账号。

**从旧版 WSL2 迁移**

如果你之前用过 WSL2 版 MyBooks Service，新版安装器检测到旧数据后，会在完成页提供「迁移旧版 WSL2 数据」；也可以从开始菜单运行同名快捷方式，或手动执行 `<安装目录>\tools\migrate-from-wsl2.ps1`。书库、账号、书单、阅读记录和站点设置会复制到桌面版，旧数据保持不动。详细说明见 [docs/migrate-from-wsl2.md](docs/migrate-from-wsl2.md)。

## 快速上手

1. 安装并启动 MyBooks。
2. 首次启动确认端口等选项，然后进入 MyBooks 初始化页面，创建管理员账号。
3. 通过「上传图书」或「扫描目录」导入书籍。
4. 点开一本书开始阅读；阅读窗口可以同时打开多个。
5. 关闭主窗口后程序会收进托盘，右键托盘图标可以打开菜单。

## 使用说明

### 阅读与导航

- 在书库点击图书会打开**新的阅读窗口**，主窗口不会被替换。
- 主窗口顶栏右侧有「返回 / 前进 / 刷新 / 重启服务」按钮。
- 阅读窗口是独立窗口，不显示这排按钮；主窗口支持 `Alt+←` / `Alt+→` 前进后退。

### 局域网访问

1. 右键托盘图标，勾选「允许局域网访问」。
2. 服务会自动重启并监听所有网卡。
3. 其他设备访问 `http://<本机局域网IP>:8080`。

首次开启时 Windows 可能弹出防火墙提示，请允许**专用网络**；如果没有弹窗且其他设备无法访问，需要在 Windows 防火墙里手动放行 MyBooks。

### 启用 HTTPS

1. 右键托盘图标，勾选「启用 HTTPS」。
2. 没有证书时会自动生成自签证书，本机访问 `https://127.0.0.1:8080`。
3. 局域网其他设备首次访问会提示证书不受信任，需要手动信任。
4. 想使用正式证书：在 MyBooks 设置页上传证书和私钥，保存后立即热加载，无需重启。

自签证书只适合家庭/局域网使用；对外网开放建议使用正式证书。

### 朗读与有声书

- **朗读**：在 MyReader 阅读器里选择文本或开启朗读，使用 Edge 在线语音（需要联网）。
- **有声书**：管理员在书籍详情页选择「转有声书」。EPUB 直接转换；TXT 会先用 calibre 转成 EPUB 再生成音频。
- 生成的音频保存在 `<安装目录>\data\audios\<书籍ID>`。

### 托盘菜单

右键托盘图标可以使用：

- 打开主界面
- 在浏览器打开
- 允许局域网访问
- 启用 HTTPS
- 开机自动启动
- 阻止系统休眠
- 重启服务
- 退出

左键单击或双击托盘图标可以直接唤起主窗口。

### OPDS / WebDAV

| 功能 | 地址 | 说明 |
|---|---|---|
| OPDS | `http://<主机>:8080/opds` | 电纸书/阅读器 App 添加书库 |
| WebDAV | `http://<主机>:8080/books/` | 文件管理器、同步工具挂载 |

两者都使用 MyBooks 的账号登录。OPDS 默认允许未登录浏览；需要强制登录时在 MyBooks 设置里打开 OPDS 认证。

## 数据与备份

| 内容 | 位置 |
|---|---|
| 程序 | `%LOCALAPPDATA%\Programs\MyBooks` |
| 配置、日志、缓存、音频 | `<安装目录>\data` |
| 书库（书籍文件 + metadata.db） | `<安装目录>\library` |
| 桌面端选项 | `%APPDATA%\top.mybooks.desktop\desktop.json` |

备份时复制 `data` 和 `library` 两个目录即可。迁移到新电脑时把这两个目录放到新安装的对应位置，再启动 MyBooks。

## 常见问题

**安装时 Windows 提示“未知发布者”？**
安装包暂未做代码签名，SmartScreen 提示属于正常现象，选择“仍要运行”即可。

**局域网设备访问不了？**
先确认托盘里「允许局域网访问」已勾选，再检查 Windows 防火墙是否放行了 MyBooks，并确认设备在同一网段。

**HTTPS 打开提示证书不安全？**
使用的是自动生成的自签证书。本机可以在浏览器里继续访问；局域网设备需要手动信任，或上传正式证书。

**朗读/有声书失败？**
Edge TTS 需要联网访问微软在线语音服务。检查网络、代理或防火墙后重试。

**安装包为什么这么大？**
安装包内置了 calibre 7.6 和 FFmpeg，压缩后约 400 MB；安装后程序约 1.1 GB，属于正常范围。

**怎么彻底重置？**
退出 MyBooks，删除 `<安装目录>\data` 和 `<安装目录>\library`，重新启动后会进入全新初始化。**这会删除所有书籍、账号和阅读记录**，操作前请先备份。

## 已知限制

- 暂未接入自动更新，升级需要下载新安装包覆盖安装（数据会保留）。
- Windows 10 2004 以下的系统无法安装（安装器会直接拒绝）。没有网络时安装器无法自动补装 WebView2，需要先手动安装 Runtime。
- 静默安装（`/SILENT`）时若缺少 WebView2 且自动安装失败，安装器会以退出码 7 结束；无人值守部署请先推送 WebView2 Runtime。
- 桌面端使用内置 HTTPS，不包含 nginx 的 HTTP/2、gzip 压缩、子路径反向代理等服务器能力；需要这些能力请使用 Docker/服务器版 MyBooks。
- 局域网/远程访问需要这台 Windows 电脑保持开机并运行 MyBooks。

## 反馈

- 问题与建议：[Issues](https://github.com/shiningsprk-arch/mybooks-desktop/issues)
- 上游项目：[PoxenStudio/mybooks](https://github.com/PoxenStudio/mybooks)
- 阅读器：[PoxenStudio/myreader](https://github.com/PoxenStudio/myreader)

## 开发

安装包由 GitHub Actions 构建，完整构建、测试和打包命令见 [`.github/workflows/build-windows.yml`](.github/workflows/build-windows.yml) 与 `tools/`。

## 许可证

本仓库原创代码以 **BSD-2-Clause** 发布，全文见 [LICENSE](LICENSE)；MyReader 静态导出补丁等 AGPL-3.0 衍生内容的范围见 [NOTICE.md](NOTICE.md)。

安装包分发的第三方组件保持各自许可，包括 calibre（GPL-3.0）、FFmpeg（GPL-3.0-or-later）、MyReader（AGPL-3.0）、edge-tts（GPL-3.0）等。来源与合规说明见 [`installer/licenses/NOTICE.txt`](installer/licenses/NOTICE.txt)。
