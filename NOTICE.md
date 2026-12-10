# NOTICE

本仓库原创代码以 **BSD-2-Clause** 发布，全文见 [LICENSE](LICENSE)。

以下内容不属于上述 BSD-2 授权范围，各自保持原有许可：

## 1. MyReader 静态导出补丁（AGPL-3.0）

`tools/myreader_static/patches/*.patch` 是针对 [PoxenStudio/myreader](https://github.com/PoxenStudio/myreader)
（AGPL-3.0）源码的静态导出构建补丁，属于 MyReader 的衍生作品，按
**AGPL-3.0** 提供（全文见 `installer/licenses/MYREADER-AGPL-3.0.txt`）。
由这些补丁构建出的 MyReader 静态站点产物同样为 AGPL-3.0。

## 2. Lato 字体（OFL-1.1）

`backend/fonts/Lato-*.ttf` 为 Google Fonts 提供的 Lato 字体，按
**SIL Open Font License 1.1** 提供（全文见 `installer/licenses/LATO-OFL-1.1.txt`，
来源与 SHA-256 见 `backend/fonts/SOURCE.txt`）。

## 3. 上游 MyBooks 补丁（BSD-2-Clause）

`installer/patches/0001-converter-error-handling.patch`、
`installer/patches/0002-appdialog-host.patch` 针对
[PoxenStudio/mybooks](https://github.com/PoxenStudio/mybooks)（BSD-2-Clause）
应用，随 MyBooks 代码以 BSD-2-Clause 提供。

## 4. 安装包捆绑的第三方程序

安装包分发的 calibre（GPL-3.0）、FFmpeg（GPL-3.0-or-later）、MyReader
静态产物（AGPL-3.0）、edge-tts（GPL-3.0）、Microsoft Edge WebView2
Bootstrapper（Microsoft 许可）等均为独立组件，许可与来源见
`installer/licenses/NOTICE.txt` 及构建时生成的 `THIRD-PARTY-SOURCES.txt`。

## 5. 历史版本

v0.0.1～v0.0.5-dev 曾以 AGPL-3.0 发布；已发布版本对其接收者仍适用当时的
AGPL-3.0 授权。本仓库自本次变更起，原创代码改用 BSD-2-Clause。
