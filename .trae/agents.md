# 项目规范

## 界面语言

所有面向用户的文本必须使用中文。

## 临时文件与清理

所有验证、浏览器自动化、测试和打包产生的临时文件统一放在项目内 `.tmp/`，不得散落到 `%TEMP%`。

### 目录约定

| 路径 | 用途 | 生命周期 |
| --- | --- | --- |
| `.tmp\browsers\` | Playwright 浏览器二进制（`PLAYWRIGHT_BROWSERS_PATH` 指向此处） | 长期，只装一次 |
| `.tmp\browser\profile\` | 固定复用的 Chrome profile（`launchPersistentContext` 的 `userDataDir`） | 长期，不删 |
| `.tmp\e2e\` | 其他 E2E 依赖 | 长期，只装一次 |
| `.tmp\fixtures\` | 共享测试 fixture（大 JSON 等，生成一次后复用） | 长期，复用 |
| `.tmp\tmp\` | 其余脚本、下载包、中间文件 | 每轮清理 |
| `.tmp\shots\` | 临时截图 | 每轮清理 |
| `.tmp\pkg\` | 构建与打包产物 | 上传后清理 |
| `.screenshots\` | 需要保留的结论截图（只留最新） | 手工维护 |

### 浏览器自动化

1. Playwright 是 `frontend` 的 devDependency 且版本精确锁定（当前 `1.65.2`），禁止用 `npx playwright` 现拉版本——版本漂移会导致整包重下。
2. 唯一入口：`cd frontend && npm run e2e`。脚本内部固定 `TMP`/`TEMP` 与 `PLAYWRIGHT_BROWSERS_PATH=.tmp\browsers`，并用 `launchPersistentContext` 复用 `.tmp\browser\profile`。
3. 安装浏览器只在 `.tmp\browsers` 内没有 `chromium-*` 时执行 `npm run e2e:install`；脚本先探测已有版本，已存在即跳过。**禁止无条件重装**（曾因此单次下载 457 MB）。
4. 验收断言由 `npm run e2e` 自动执行：结束时 `.tmp\tmp` 下若出现 `playwright_*` 目录则直接失败退出。

### 测试

1. `backend/tests/conftest.py` 把 `tempfile.tempdir` 指到 `.tmp\tmp`。pytest 会自动导入 conftest；`python -m unittest discover -s tests` 不会，因此测试模块需显式 `import conftest`。
2. 大文件 fixture 用 `conftest.ensure_large_json(...)` 生成到 `.tmp\fixtures`，只生成一次；禁止在 `%TEMP%` 反复造大文件。
3. 运行时上传临时目录由 `backend/app/config.py` 的 `TEMP_DIR` 决定，默认 `.tmp\tmp`，可用 `FLL_TEMP_DIR` 覆盖；禁止改回 `tempfile.gettempdir()`。

### 清理（必须可验证）

1. 只用 `scripts\clean-tmp.ps1` 清理，且必须在沙箱外执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\clean-tmp.ps1
```

脚本保留 `browsers` / `e2e` / `fixtures` / `browser`，删除其余全部，并在删除前校验目标必须是项目内 `.tmp` 目录。

2. 脚本用 `Shell.Application` 的 `NameSpace(10).Items().Count` 做回收站基线：删除前后条目数差值不为 0 即抛错，说明删除被重定向进了回收站。
3. 禁止用资源管理器、回收站或沙箱内递归删除处理 `.tmp`。这三类方式会在回收站留下成批记录（一次事故：6401 条 / 819.6 MB）。

### 一轮跑完的手势（唯一入口）

一轮验证只允许启动一次 PowerShell 进程完成全部步骤：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify-round.ps1 -WithE2E
```

脚本在同一个进程内依次执行后端单测、前端构建、（可选）E2E 冒烟，并在开始/结束各统计一次回收站条目数，超过 `-MaxDelta`（默认 250）即抛错。它同时把 `TMP`/`TEMP`/`PLAYWRIGHT_BROWSERS_PATH` 指到项目 `.tmp`，因此脚本里起的任何子进程也不会把临时文件写到 `%TEMP%`。

### 回收站增量的来源与下限（2026-12-19 实测 2385 条 / 61.7 MB）

| 来源 | 数量 | 占用 | 性质 | 处理 |
| --- | --- | --- | --- | --- |
| `.tmp\tmp\tmp*`（测试临时目录） | 1795 | 36.3 MB | 沙箱内每删一个文件必留一条；约 45 轮单测累积 | **可修**：一轮只跑一次单测，用 `verify-round.ps1` |
| `%TEMP%` 下的 `tmp*` 大 HTML | 7 | 16.1 MB | 临时脚本没设 `TMP`/`TEMP`，写到系统临时目录 | **可修**：脚本内先重定向 `TMP`/`TEMP` |
| `__PSScriptPolicyTest_*` | 248 | 0 MB | 每个 `powershell.exe` 启动 2 条 | 硬下限：合并调用，单轮 ≤3 次进程 |
| `\.tmp\browser\profile` 缓存 | 169 | 0.1 MB | 持久 profile 每轮替换 LevelDB/Code Cache | 硬下限：profile 必须复用 |
| `frontend\dist` + `node_modules\.vite*` | 68 | 8.9 MB | 构建重写产物与依赖预构建 | 下限：一轮一次构建 |
| `.data\stats.json` | 61 | 0 MB | 旧实现用“临时文件 + replace”，每次计数都删旧文件 | **已修**：就地覆盖，归零 |
| npm 日志 / `git` 临时文件 | 12 | 0.2 MB | 工具自身 | 硬下限 |

判断口径：**沙箱内一轮的合理下限 ≈ 150–250 条**（测试临时目录 + 构建产物 + profile 缓存 + 每个 PowerShell 进程 2 条）；**沙箱外应接近 0**，因为程序化删除不经过回收站。

### 检查项（可直接执行）

1. `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\recycle-report.ps1 -Hours 12`：输出总量、按小时分布、按来源分类、Top 路径与最大条目。只读，不清理。
2. `scripts\verify-round.ps1` 结束时打印的增量：沙箱内 ≤ 250 为合格；超过说明出现逐文件删除、重复一次性生成或重复跑测试。
3. `scripts\clean-tmp.ps1` 结束时打印的增量：必须为 0，否则说明删除被重定向进回收站（未在沙箱外执行）。
4. 单轮 `powershell.exe` 进程数：除 `verify-round.ps1` / `clean-tmp.ps1` / `recycle-report.ps1` 三次外，不应再出现新的 `powershell` 调用。

### 其他硬性约束

1. 禁止逐文件删除整个目录：一律 `[System.IO.Directory]::Delete($path, $true)` 一次删整棵树，且删除前校验路径必须在项目 `.tmp` 内。
2. 任何 ad-hoc `python -c` / `node -e` 脚本，执行前必须先设置 `$env:TMP = $env:TEMP = <repo>\.tmp\tmp`，否则又会往系统临时目录写文件。
3. 同一轮内全量单测与构建各跑一次为上限，不允许循环重跑；要复现问题时另起一轮。
4. 一次性依赖（浏览器、E2E 依赖、大 fixture）只允许生成一次，检查方式：重复执行后 `.tmp\browsers`、`.tmp\fixtures` 的时间戳不应变化。

## 变更记录

- 2026-12-19：按回收站排查结论落地临时文件治理。Playwright 锁定 `1.65.2`（devDependency）并把浏览器装到 `.tmp\browsers`；E2E 改用 `frontend/e2e/smoke.mjs` 的 `launchPersistentContext` 固定 profile；新增 `backend/tests/conftest.py`（`.tmp\tmp` 重定向 + `.tmp\fixtures` 共享大 JSON）；`TEMP_DIR` 默认改到 `.tmp\tmp` 并新增 `FLL_TEMP_DIR`；新增 `scripts\clean-tmp.ps1`（路径校验 + 回收站基线校验）。
- 2026-12-19（第二轮）：回收站再次涨到 2385 条 / 61.7 MB 后补充治理。新增 `scripts\recycle-report.ps1`（一次调用出全部分类与分布，替代多次临时探测）与 `scripts\verify-round.ps1`（单进程跑完单测+构建+E2E，并校验本轮回收站增量）；`stats_service._write` 改为就地覆盖，去掉每次计数都删除旧文件的做法；本章节补充「来源与下限」实测表、单轮进程上限与可执行检查项。
