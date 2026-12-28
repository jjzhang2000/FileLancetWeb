<#
.SYNOPSIS
    一轮内跑完后端单测、前端构建（可选 E2E），并报告本轮新增的回收站条目。

.DESCRIPTION
    存在的意义是把原本需要多次 powershell.exe 启动的探测合并到同一个进程：
    每次 powershell.exe 启动都会在 %TEMP% 生成 1-2 个 __PSScriptPolicyTest_*，
    沙箱内这些文件会变成回收站条目。
    同时把 TMP/TEMP/PLAYWRIGHT_BROWSERS_PATH 统一指到项目 .tmp，避免脚本把临时
    文件写到项目之外。

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify-round.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify-round.ps1 -WithE2E -MaxDelta 250
#>
[CmdletBinding()]
param(
    [switch]$SkipTests,
    [switch]$SkipBuild,
    [switch]$WithE2E,
    [int]$MaxDelta = 500
)

$ErrorActionPreference = 'Stop'

$repo = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..')).TrimEnd('\')
$tmpDir = Join-Path $repo '.tmp\tmp'
New-Item -ItemType Directory -Force -Path $tmpDir, (Join-Path $repo '.tmp\shots') | Out-Null

$env:TMP = $tmpDir
$env:TEMP = $tmpDir
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $repo '.tmp\browsers'

function Get-RecycleCount {
    # 按各盘 $Recycle.Bin 下「$I 记录 + 对应 $R 数据」成对存在的条目计数：
    # 比 Shell.Application 稳定（后者会返回过期快照），也不会把清空后残留的
    # 孤立 $I 索引记录算成条目。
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

function Invoke-Step {
    param([string]$Title, [string]$WorkDir, [scriptblock]$Action)
    Write-Output "--- $Title ---"
    Push-Location $WorkDir
    try { & $Action } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "$Title 失败（exit $LASTEXITCODE）" }
}

$before = Get-RecycleCount
Write-Output "回收站基线：$before 条"

if (-not $SkipTests) {
    Invoke-Step '后端单测' (Join-Path $repo 'backend') { python -m unittest discover -s tests }
}
if (-not $SkipBuild) {
    Invoke-Step '前端构建' (Join-Path $repo 'frontend') { npm run build }
}

$preview = $null
$backend = $null
try {
    if ($WithE2E) {
        Write-Output '--- E2E 冒烟（临时启动 vite preview）---'
        # 结构 E2E 需要真实后端：先探测 8000 是否已有后端，没有再本进程内起一个
        $backendReady = $false
        try {
            $health = Invoke-WebRequest 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 2
            $backendReady = $health.StatusCode -eq 200
        }
        catch { }
        if (-not $backendReady) {
            $backend = Start-Process -FilePath 'python' `
                -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000' `
                -WorkingDirectory (Join-Path $repo 'backend') -PassThru -WindowStyle Hidden
            for ($i = 0; $i -lt 40; $i++) {
                Start-Sleep -Milliseconds 500
                try {
                    $health = Invoke-WebRequest 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 2
                    if ($health.StatusCode -eq 200) { $backendReady = $true; break }
                }
                catch { }
            }
            if (-not $backendReady) { throw '后端未在 20 秒内就绪（127.0.0.1:8000）' }
        }
        $preview = Start-Process -FilePath 'node' `
            -ArgumentList 'node_modules\vite\bin\vite.js', 'preview', '--port', '4173', '--strictPort' `
            -WorkingDirectory (Join-Path $repo 'frontend') -PassThru -WindowStyle Hidden
        $ready = $false
        for ($i = 0; $i -lt 20; $i++) {
            Start-Sleep -Milliseconds 500
            try {
                $response = Invoke-WebRequest 'http://localhost:4173/filelancet/' -UseBasicParsing -TimeoutSec 3
                if ($response.StatusCode -eq 200) { $ready = $true; break }
            }
            catch { }
        }
        if (-not $ready) { throw 'vite preview 未在 20 次探测内就绪' }
        Invoke-Step 'E2E 冒烟' (Join-Path $repo 'frontend') { npm run e2e }
        Invoke-Step 'E2E 英文冒烟' (Join-Path $repo 'frontend') { npm run e2e:i18n }
        Invoke-Step 'E2E 节点框' (Join-Path $repo 'frontend') { npm run e2e:node-box }
        Invoke-Step 'E2E EPUB 预览' (Join-Path $repo 'frontend') { npm run e2e:epub-preview }
        Invoke-Step 'E2E PDF 预览' (Join-Path $repo 'frontend') { npm run e2e:pdf-preview }
        Invoke-Step 'E2E 图片预览缓存' (Join-Path $repo 'frontend') { npm run e2e:image-preview }
        Invoke-Step 'E2E BMP/PSD 结构' (Join-Path $repo 'frontend') { npm run e2e:bmp-psd }
    }
}
finally {
    if ($preview -and -not $preview.HasExited) { Stop-Process -Id $preview.Id -Force -ErrorAction SilentlyContinue }
    if ($backend -and -not $backend.HasExited) { Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue }
}

$after = Get-RecycleCount
$delta = $after - $before
Write-Output ''
Write-Output "回收站：$before -> $after（本轮新增 $delta 条）"
if ($delta -gt $MaxDelta) {
    throw "本轮新增 $delta 条，超过上限 $MaxDelta。请检查是否有逐文件删除或重复的一次性生成。"
}
Write-Output "OK：本轮增量在 $MaxDelta 条以内（沙箱内运行时即为条目下限，沙箱外应接近 0）"
