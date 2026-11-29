# Windows 本机测试：下载实验曲库数据（私有 Release，需要先 `gh auth login` 用你自己的 GitHub）。
# 用法（仓库根目录 PowerShell）:
#   powershell -ExecutionPolicy Bypass -File tools\corpus\get_explib.ps1         # 目录库 + 默认「两音+轮廓」谱
#   powershell -ExecutionPolicy Bypass -File tools\corpus\get_explib.ps1 -All    # 再加 原样 / 只留最高音
# 数据放 dist\explib-data（不在 web\ 静态根里）；然后：
#   py -3 server\explib_server.py --data dist\explib-data      → 浏览器开 http://127.0.0.1:8777/
param([switch]$All, [string]$DbTag = "explib-2026-11-08c", [string]$ScoreTag = "explib-2026-11-08b",
      [string]$Repo = "coco23888/rocom-handpan")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$data = Join-Path $root "dist\explib-data"
$dlDb = Join-Path $root "dist\explib-dl\db"; $dlSc = Join-Path $root "dist\explib-dl\scores"
New-Item -ItemType Directory -Force -Path $data, $dlDb, $dlSc | Out-Null
gh release download $DbTag -R $Repo -D $dlDb -p "explib-server.sqlite.gz" -p "SHA256SUMS.txt" --clobber
$pats = @("explib-core*.zip", "SHA256SUMS.txt")
if ($All) { $pats += "explib-full-*.zip"; $pats += "explib-melody-*.zip" }
foreach ($p in $pats) { gh release download $ScoreTag -R $Repo -D $dlSc -p $p --clobber }
function Check($dir) {
  foreach ($line in Get-Content (Join-Path $dir "SHA256SUMS.txt")) {
    $parts = $line -split "\s+"; $f = Join-Path $dir $parts[1]
    if (-not (Test-Path $f)) { continue }
    if ((Get-FileHash -Algorithm SHA256 $f).Hash.ToLower() -ne $parts[0]) { throw "SHA256 不符: $($parts[1])" }
    Write-Host "校验通过 $($parts[1])"
  }
}
Check $dlDb; Check $dlSc
$in = [IO.File]::OpenRead((Join-Path $dlDb "explib-server.sqlite.gz"))
$out = [IO.File]::Create((Join-Path $data "explib-server.sqlite"))
$gz = New-Object IO.Compression.GZipStream($in, [IO.Compression.CompressionMode]::Decompress)
$gz.CopyTo($out); $gz.Close(); $out.Close(); $in.Close()
foreach ($z in Get-ChildItem $dlSc -Filter "explib-*.zip") { Expand-Archive -Force -Path $z.FullName -DestinationPath $data }
Write-Host "完成：$data 。运行  py -3 server\explib_server.py --data dist\explib-data  后开 http://127.0.0.1:8777/ → 社区曲库面板底部「实验曲库 ›」。"
