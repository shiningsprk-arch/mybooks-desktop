# -*- coding: utf-8 -*-
# mybooks-desktop 安装包第三方组件获取（Windows / CI 使用）。
#
# 产物（默认 dist/vendor，供 tools/stage_release.py 组装）：
#   calibre/    calibre portable 7.6 解包后的 Calibre 目录（含 calibre-server.exe）
#   ffmpeg/     ffmpeg.exe（+ ffprobe.exe）
#   licenses/   GPL-3.0 全文 + 第三方来源说明
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File installer/fetch_vendor.ps1
#   powershell ... -CalibreVersion 7.6.0 -Stage dist/vendor
param(
    [string]$Stage = "",
    [string]$CalibreVersion = "7.6.0"
)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
if (-not $Stage) { $Stage = Join-Path $Repo "dist\vendor" }
$Stage = [System.IO.Path]::GetFullPath($Stage)
$Work = Join-Path $env:TEMP ("mybooks-vendor-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $Work | Out-Null
New-Item -ItemType Directory -Force -Path $Stage | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $Stage "calibre") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $Stage "ffmpeg") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $Stage "licenses") | Out-Null

function Get-File([string]$Url, [string]$OutFile) {
    Write-Host "[vendor] download $Url"
    # curl.exe 在 Windows 10+ 自带，重定向/断点行为比 Invoke-WebRequest 稳
    & curl.exe -L --fail --retry 3 --retry-delay 2 -o $OutFile $Url
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $OutFile)) {
        throw "下载失败：$Url"
    }
}

# ---------------- calibre portable ----------------
$calibreExe = Join-Path $Work "calibre-portable-installer.exe"
Get-File "https://download.calibre-ebook.com/$CalibreVersion/calibre-portable-installer-$CalibreVersion.exe" $calibreExe
$extractDir = Join-Path $Work "calibre-extract"
New-Item -ItemType Directory -Force -Path $extractDir | Out-Null
Write-Host "[vendor] extract calibre portable (silent)"
$proc = Start-Process -FilePath $calibreExe -ArgumentList "/S" -WorkingDirectory $extractDir -Wait -PassThru
Write-Host "[vendor] calibre installer exit=$($proc.ExitCode)"
$server = Get-ChildItem -Path $extractDir -Recurse -Filter "calibre-server.exe" -ErrorAction SilentlyContinue |
    Select-Object -First 1
if (-not $server) {
    # 兜底：NSIS 自解压有时忽略 /S 的工作目录，再扫一遍临时目录
    $server = Get-ChildItem -Path $Work -Recurse -Filter "calibre-server.exe" -ErrorAction SilentlyContinue |
        Select-Object -First 1
}
if (-not $server) {
    throw "calibre portable 解包后找不到 calibre-server.exe（/S 静默安装可能失败）"
}
$calibreRoot = Split-Path -Parent $server.FullName
Write-Host "[vendor] calibre root: $calibreRoot"
Copy-Item -Path (Join-Path $calibreRoot "*") -Destination (Join-Path $Stage "calibre") -Recurse -Force
# calibre portable 的 COPYRIGHT/许可文件（存在就带进 licenses）
foreach ($name in @("COPYRIGHT", "LICENSE", "LICENSE.txt", "COPYING")) {
    $p = Join-Path $calibreRoot $name
    if (Test-Path $p) { Copy-Item $p (Join-Path $Stage "licenses\CALIBRE-$name") -Force }
}

# ---------------- ffmpeg ----------------
$ffzip = Join-Path $Work "ffmpeg.zip"
Get-File "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" $ffzip
$ffDir = Join-Path $Work "ffmpeg"
Expand-Archive -Path $ffzip -DestinationPath $ffDir -Force
$ff = Get-ChildItem -Path $ffDir -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1
if (-not $ff) { throw "ffmpeg zip 里没有 ffmpeg.exe" }
Copy-Item $ff.FullName (Join-Path $Stage "ffmpeg\ffmpeg.exe") -Force
$fp = Get-ChildItem -Path $ffDir -Recurse -Filter "ffprobe.exe" | Select-Object -First 1
if ($fp) { Copy-Item $fp.FullName (Join-Path $Stage "ffmpeg\ffprobe.exe") -Force }
# gyan essentials 是 GPL 构建：带 LICENSE（zip 顶层通常有 LICENSE 文本）
$ffLicense = Get-ChildItem -Path $ffDir -Recurse -Include "LICENSE", "LICENSE.txt", "COPYING.GPLv3" |
    Select-Object -First 1
if ($ffLicense) { Copy-Item $ffLicense.FullName (Join-Path $Stage "licenses\FFMPEG-$($ffLicense.Name)") -Force }

# ---------------- 许可证文本 ----------------
Get-File "https://www.gnu.org/licenses/gpl-3.0.txt" (Join-Path $Stage "licenses\GPL-3.0.txt")

# ---------------- 来源说明 ----------------
@"
calibre $CalibreVersion (portable, unmodified)
  binary:  https://download.calibre-ebook.com/$CalibreVersion/calibre-portable-installer-$CalibreVersion.exe
  source:  https://github.com/kovidgoyal/calibre/tree/v$CalibreVersion
  license: GPL-3.0 (see GPL-3.0.txt); bundled as a separate program, unmodified.

FFmpeg (gyan.dev essentials build, GPL)
  binary:  https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip
  source:  https://www.gyan.dev/ffmpeg/builds/#git-master-builds (build scripts/links)
  license: GPL-3.0-or-later (see FFMPEG-* license files); invoked as a separate
           executable for WMA -> MP3 conversion.
"@ | Set-Content -Path (Join-Path $Stage "licenses\THIRD-PARTY-SOURCES.txt") -Encoding UTF8

Write-Host "[vendor] OK -> $Stage"
