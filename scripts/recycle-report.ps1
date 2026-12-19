<#
.SYNOPSIS
    统计回收站条目并按来源/时段归类，用于临时文件治理的回归检查。

.DESCRIPTION
    通过 Shell.Application 的 NameSpace(10) 读取回收站条目（不直接数 $I* 文件），
    输出总量、按小时分布、按来源分类（数量/占用/时间跨度）以及 Top 来源与最大条目。
    只读操作，不删除任何条目。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\recycle-report.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\recycle-report.ps1 -Hours 12 -Top 10
#>
[CmdletBinding()]
param(
    [int]$Hours = 0,
    [int]$Top = 20
)

$ErrorActionPreference = 'Stop'

$repo = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..')).TrimEnd('\')
$tempRoot = [System.IO.Path]::GetFullPath($env:TEMP).TrimEnd('\')
$localAppData = [System.IO.Path]::GetFullPath($env:LOCALAPPDATA).TrimEnd('\')
$utcOffset = [System.TimeZoneInfo]::Local.GetUtcOffset([datetime]::UtcNow)

$shell = New-Object -ComObject Shell.Application
$folder = $shell.NameSpace(10)
$items = @($folder.Items())

$rows = foreach ($item in $items) {
    $from = $null
    try { $from = $item.ExtendedProperty('System.Recycle.DeletedFrom') } catch { }
    if (-not $from) { try { $from = $folder.GetDetailsOf($item, 1) } catch { } }
    $deleted = $null
    try { $deleted = $item.ExtendedProperty('System.Recycle.DateDeleted') } catch { }
    $size = $null
    try { $size = $item.ExtendedProperty('System.Size') } catch { }
    if ($null -eq $size) { $size = 0 }
    if ($deleted -is [datetime]) { $local = $deleted.ToLocalTime() } else { $local = $null }
    [pscustomobject]@{
        Name    = $item.Name
        From    = $from
        Size    = [int64]$size
        Deleted = $local
    }
}
$rows = @($rows)
if ($Hours -gt 0) {
    $cut = (Get-Date).AddHours(-$Hours)
    $rows = @($rows | Where-Object { $_.Deleted -and $_.Deleted -ge $cut })
}

$totalMB = if ($rows.Count) { ($rows | Measure-Object Size -Sum).Sum / 1MB } else { 0 }
Write-Output ("回收站条目：{0} 条，合计 {1:N1} MB" -f $rows.Count, $totalMB)
if ($rows.Count -eq 0) { return }

$oldest = ($rows | Sort-Object Deleted | Select-Object -First 1).Deleted
$newest = ($rows | Sort-Object Deleted | Select-Object -Last 1).Deleted
Write-Output ("时间范围：{0:yyyy-MM-dd HH:mm} -> {1:yyyy-MM-dd HH:mm}（本地时间）" -f $oldest, $newest)

function Get-OriginCategory {
    param($Row)
    $from = [string]$Row.From
    $name = [string]$Row.Name
    if ($name -like '__PSScriptPolicyTest_*') { return 'PS-策略测试脚本(每进程必产生)' }
    if ($from -like '*npm-cache\_logs*') { return 'npm-日志' }
    if ($from -like '*npm-cache*') { return 'npm-缓存中间文件' }
    if ($from -like '*.vite-temp*') { return 'vite-依赖预构建中间文件' }
    if ($from -like '*node_modules*') { return 'node_modules-其他' }
    if ($from -like '*\.tmp\browsers*') { return '浏览器-安装/更新' }
    if ($from -like '*\.tmp\browser*') { return '浏览器-profile 缓存' }
    if ($from -like '*\.tmp\pkg*') { return '打包-产物与上传包' }
    if ($from -like '*\.tmp\shots*') { return '截图-临时' }
    if ($from -like '*.tmp\e2e*') { return 'E2E-依赖' }
    if ($from -like '*.tmp\fixtures*') { return '测试-fixture' }
    if ($from -like '*\.tmp*') { return '项目-.tmp 其他' }
    if ($from -like '*\frontend\dist*') { return '构建-旧 dist 产物' }
    if ($from -like '*\.data*') { return '运行时-.data 数据' }
    if ($from -like '*\.git*') { return 'git-临时文件' }
    if ($from -like '*.screenshots*') { return '截图-保留目录' }
    if ($from -eq $tempRoot -and $name -like 'tmp*') { return '%TEMP%-临时文件(python 等)' }
    if ($from -like "$tempRoot\tmp*") { return '%TEMP%-临时文件(python 等)' }
    if ($from -eq $tempRoot) { return '%TEMP%-根目录其他' }
    if ($from -like "$localAppData\*") { return '%LOCALAPPDATA%-其他' }
    if ($from -like "$repo*") { return '项目内-其他' }
    return '其他'
}

function ConvertTo-NormalizedPath {
    param([string]$Path)
    if (-not $Path) { return '(未知)' }
    $x = $Path
    $x = $x -replace 'playwright_chromiumdev_profile-[A-Za-z0-9]+', 'playwright_chromiumdev_profile-*'
    $x = $x -replace 'playwright-artifacts-[A-Za-z0-9]+', 'playwright-artifacts-*'
    $x = $x -replace 'playwright-download-[A-Za-z0-9]+', 'playwright-download-*'
    $x = $x -replace '__PSScriptPolicyTest_[A-Za-z0-9_.]+', '__PSScriptPolicyTest_*'
    $x = $x -replace '\\tmp[A-Za-z0-9_]{6,}', '\tmp*'
    $x = $x -replace '\\[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}', '\<guid>'
    $x = $x -replace '\.pkg-[A-Za-z0-9]+', '.pkg-*'
    return $x
}

Write-Output ''
Write-Output '=== 按删除时间（小时） ==='
$rows | Where-Object { $_.Deleted } | Group-Object { $_.Deleted.ToString('MM-dd HH') } | Sort-Object Name | ForEach-Object {
    '{0}  n={1,5}  {2,9:N1} MB' -f $_.Name, $_.Count, ((($_.Group | Measure-Object Size -Sum).Sum) / 1MB)
}

$categorized = $rows | ForEach-Object {
    [pscustomobject]@{ Cat = (Get-OriginCategory $_); Size = $_.Size; Deleted = $_.Deleted }
}

Write-Output ''
Write-Output '=== 按来源分类（按占用降序） ==='
$categorized | Group-Object Cat | Sort-Object { ($_.Group | Measure-Object Size -Sum).Sum } -Descending | ForEach-Object {
    $mb = ($_.Group | Measure-Object Size -Sum).Sum / 1MB
    $share = if ($totalMB -gt 0) { $mb / $totalMB * 100 } else { 0 }
    $first = ($_.Group | Sort-Object Deleted | Select-Object -First 1).Deleted
    $last = ($_.Group | Sort-Object Deleted | Select-Object -Last 1).Deleted
    '{0,-28} n={1,5}  {2,9:N1} MB  {3,5:N1}%  {4:MM-dd HH:mm} -> {5:MM-dd HH:mm}' -f $_.Name, $_.Count, $mb, $share, $first, $last
}

Write-Output ''
Write-Output "=== Top $Top 原始路径（归一化后按数量） ==="
$rows | Group-Object { ConvertTo-NormalizedPath $_.From } | Sort-Object Count -Descending | Select-Object -First $Top | ForEach-Object {
    '{0,5}  {1,9:N1} MB  {2}' -f $_.Count, ((($_.Group | Measure-Object Size -Sum).Sum) / 1MB), $_.Name
}

Write-Output ''
Write-Output '=== 最大 10 个条目 ==='
$rows | Sort-Object Size -Descending | Select-Object -First 10 | ForEach-Object {
    '{0,10:N0} KB  {1}  << {2}' -f ($_.Size / 1KB), $_.Name, $_.From
}
