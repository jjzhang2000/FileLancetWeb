# 项目规范

## 界面语言

所有面向用户的文本必须使用中文。

## 临时文件与清理

所有验证、浏览器自动化和打包产生的临时文件统一放在项目内固定目录 `.tmp/`，不得散落到 `%TEMP%`：

- `.tmp\browser\<run-id>\`：浏览器 profile 与调试数据
- `.tmp\e2e\`：E2E 测试依赖，只安装一次并复用
- `.tmp\shots\`：临时截图
- `.tmp\pkg\`：构建与打包产物
- `.tmp\tmp\`：其余脚本和中间文件

执行要求：

1. 浏览器自动化复用同一个浏览器实例和 profile，不要每轮新建；启动前把 `TMP`、`TEMP` 指向 `.tmp\tmp`，避免 Playwright/Chrome 自动在系统临时目录生成 `playwright_chromiumdev_profile-*`。
2. E2E 依赖只装在 `.tmp\e2e`，禁止每轮向 `%TEMP%` 重新 `npm install`。
3. 需要保留的截图放 `.screenshots\`，只留结论相关的最新文件；临时截图放 `.tmp\shots` 并在结束时删除。
4. 每轮结束先关闭浏览器和子进程，再永久删除本轮 `.tmp` 子目录。沙箱内的删除会被转入回收站，必须只在清理临时产物时使用非沙箱删除，并先校验路径：

```powershell
$ErrorActionPreference = 'Stop'
$root = 'D:\Projects\FileLancetWeb\.tmp'
$target = [System.IO.Path]::GetFullPath((Join-Path $root 'browser\run-1'))
if (-not $target.StartsWith($root + '\', [System.StringComparison]::OrdinalIgnoreCase)) { throw '拒绝删除临时目录之外的路径' }
[System.IO.Directory]::Delete($target, $true)
```

5. 删除后复查 `C:\$Recycle.Bin\<SID>` 无新增 `$I*` 记录；发现 `%TEMP%\fl-*`、`fll-*`、`playwright_*` 残留时按同样方式校验后清理。
6. 合并 Shell 调用，减少每次 PowerShell 启动生成的 `__PSScriptPolicyTest_*` 临时脚本。

> 不用资源管理器、回收站或沙箱内递归删除处理临时目录；这三类方式都会在回收站留下成千上万条记录。
