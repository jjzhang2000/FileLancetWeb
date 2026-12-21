<#
.SYNOPSIS
    清理 FileLancetWeb 项目内 .tmp 下的一次性产物（永久删除，不进回收站）。

.DESCRIPTION
    必须在沙箱外执行：沙箱内的删除会被重定向进回收站，所以本脚本会在删除前后统计
    回收站条目数（按各盘 $Recycle.Bin 下的 $I* 记录，避免 Shell 快照过期），
    差值不为 0 即判定失败。

    保留：browsers（浏览器二进制）、e2e（E2E 依赖）、fixtures（共享 fixture）、
          browser（固定复用的 Chrome profile）
    清理：其余全部（tmp、shots、pkg、下载残留等），以及保留目录内残留的
          playwright_* 碎片目录。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\clean-tmp.ps1
#>
[CmdletBinding()]
param(
    [string]$Root,
    [string[]]$Keep = @('browsers', 'e2e', 'fixtures', 'browser')
)

$ErrorActionPreference = 'Stop'

if (-not $Root) { $Root = Join-Path $PSScriptRoot '..\.tmp' }
$root = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
if ((Split-Path $root -Leaf) -ne '.tmp') { throw "拒绝执行：目标必须是项目内 .tmp 目录，实际为 $root" }
if (-not (Test-Path -LiteralPath $root -PathType Container)) {
    Write-Output "无需清理：$root 不存在"
    exit 0
}

function Get-RecycleCount {
    # 统计「$I 索引 + 对应 $R 数据」成对存在的回收站条目：Shell.Application 会
    # 返回过期快照，而孤立 $I 记录不算条目，两者都不能直接用来做前后对比。
    $total = 0
    foreach ($drive in Get-PSDrive -PSProvider FileSystem) {
        $root = Join-Path $drive.Root '$Recycle.Bin'
        if (-not (Test-Path -LiteralPath $root)) { continue }
        foreach ($sid in Get-ChildItem -LiteralPath $root -Force -Directory -ErrorAction SilentlyContinue) {
            foreach ($index in Get-ChildItem -LiteralPath $sid.FullName -Force -File -Filter '$I*' -ErrorAction SilentlyContinue) {
                $payload = Join-Path $sid.FullName ('$R' + $index.Name.Substring(2))
                if (Test-Path -LiteralPath $payload) { $total++ }
            }
        }
    }
    return $total
}

$script:removed = 0
$script:freed = 0

function Remove-Permanent {
    param([string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path)
    if (-not $full.StartsWith($root + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "拒绝删除越界路径：$full"
    }
    $item = Get-Item -LiteralPath $full -Force
    if ($item.PSIsContainer) {
        $size = (Get-ChildItem -LiteralPath $full -Recurse -Force -File -ErrorAction SilentlyContinue |
            Measure-Object -Property Length -Sum).Sum
        [System.IO.Directory]::Delete($full, $true)
    }
    else {
        $size = $item.Length
        [System.IO.File]::Delete($full)
    }
    $script:removed++
    if ($size) { $script:freed += $size }
}

$before = Get-RecycleCount
Write-Output "回收站基线：$before 条"

Get-ChildItem -LiteralPath $root -Force | ForEach-Object {
    if ($Keep -contains $_.Name) {
        # 保留目录内仍可能有 Playwright 碎片（profile 副本、下载包残留）
        Get-ChildItem -LiteralPath $_.FullName -Force -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -like 'playwright_*' } |
            ForEach-Object { Remove-Permanent $_.FullName }
        return
    }
    Remove-Permanent $_.FullName
}

$after = Get-RecycleCount
$delta = $after - $before
Write-Output ("已永久删除 {0} 项，释放 {1:N1} MB" -f $script:removed, ($script:freed / 1MB))
Write-Output "回收站：$before -> $after（差值 $delta）"
if ($delta -ne 0) {
    throw "删除被重定向进回收站（新增 $delta 条）。请在沙箱外执行本脚本。"
}
