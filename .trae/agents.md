# 项目规范

## 界面语言

界面支持中文（默认）与英文，方案见 `.trae/documents/i18n-plan.md`，实现约定：

- 前端文案一律走 `frontend/src/i18n` 的字典：`zh.ts` 是唯一的键来源，`en.ts` 以
  `Messages` 类型约束（漏译、多键都在编译期报错）；组件里用 `useLocale()` /
  `useT()` 取文案，不要写死中文字符串。
- 后端文案（结构说明、标签、提示、错误）用 `backend/app/i18n.py` 的
  `Catalog` / `Msg` 同时产出中英两份，节点上分别落到 `label`/`label_en`、
  `description`/`description_en`、`note`/`note_en` 等字段，前端按语言取；
  中文是默认语言，也是既有测试断言的基准，**改动任何中文措辞都要同步测试**。
- 新增界面文案必须同时补中英两份；纯标识符、文件名、十六进制等数据不翻译。
- 数字与日期格式统一按当前语言走 `Intl`，不要用 `toLocaleString()` 的隐含默认。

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
4. 大体积 fixture（≥1MB，尤其是 20MB 级 PNG/JPEG/GIF/JSON）必须用 `conftest.ensure_fixture("名字", 生成函数)` 生成到 `.tmp\fixtures`，禁止在用例里现场造：一次 `big.jpg` 20MB × 用例 × 轮次会把回收站推到几百 MB（2026-12-20 实测 575.8MB / 1682 条）。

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

判断口径：**沙箱内仅跑单测（149 项）实测 324 条，全量一轮（单测+构建+E2E）约 450 条**，即该规模下的下限；**沙箱外应接近 0**，因为程序化删除不经过回收站。每条用例通常产生 2 条（临时目录 + 目录内文件），用例数增长会等比抬高下限。注意计数方式：`Shell.Application` 的 `NameSpace(10)` 在同一进程内可能返回过期快照（实测出现前后都为 5834 的假 0），脚本里一律按各盘 `$Recycle.Bin` 下的 `$I*` 记录计数。

2026-12-20 复核（5463 条 / 588.9 MB，9 小时内多轮 PNG/GIF/hexdump/属性区任务）：

| 异常项 | 数量 | 占用 | 超出预期的原因 |
| --- | --- | --- | --- |
| `.tmp\tmp\tmp*` 里的 `big.jpg` / `big.png` / `big.gif` | 37 | **575.8 MB（98.7%）** | 用例内现场生成 20MB 级图片，每个用例一份、每轮重来 |
| `\.tmp\browser\profile` 缓存 | 1358 | 2.9 MB | 约 102 次浏览器会话，每次 6 个 LevelDB/Code Cache 目录 |
| `__PSScriptPolicyTest_*` | 482 | 0 MB | 约 241 次 `powershell.exe` 启动，远超「单轮 ≤3 次」 |
| `frontend\dist` + `.vite*` | 109 | 4.4 MB | 多轮构建（每轮约 24 条） |

处置：20MB 级素材改为 `conftest.ensure_fixture` 复用（本轮已修），`big.*` 条目应归零；profile 与 dist 属于下限；PowerShell 次数靠 `verify-round.ps1` 收敛。

### 检查项（可直接执行）

1. `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\recycle-report.ps1 -Hours 12`：输出总量、按小时分布、按来源分类、Top 路径与最大条目。只读，不清理。
2. `scripts\verify-round.ps1` 结束时打印的增量：沙箱内全量一轮 ≤ 500 为合格；超过说明出现逐文件删除、重复一次性生成或重复跑测试。
3. `scripts\clean-tmp.ps1` 结束时打印的增量：必须为 0，否则说明删除被重定向进回收站（未在沙箱外执行）。两个脚本都按各盘 `$Recycle.Bin` 下的 `$I*` 记录计数。
4. 单轮 `powershell.exe` 进程数：除 `verify-round.ps1` / `clean-tmp.ps1` / `recycle-report.ps1` 三次外，不应再出现新的 `powershell` 调用。
5. fixture 复用：重复执行单测后 `Get-ChildItem .tmp\fixtures` 的条目数与时间戳不应变化；`recycle-report.ps1` 的 Top 路径里不应再出现 `big.jpg` / `big.png` / `big.gif` 之类的 20MB 素材。

### 其他硬性约束

1. 禁止逐文件删除整个目录：一律 `[System.IO.Directory]::Delete($path, $true)` 一次删整棵树，且删除前校验路径必须在项目 `.tmp` 内。
2. 任何 ad-hoc `python -c` / `node -e` 脚本，执行前必须先设置 `$env:TMP = $env:TEMP = <repo>\.tmp\tmp`，否则又会往系统临时目录写文件。
3. 同一轮内全量单测与构建各跑一次为上限，不允许循环重跑；要复现问题时另起一轮。
4. 一次性依赖（浏览器、E2E 依赖、大 fixture）只允许生成一次，检查方式：重复执行后 `.tmp\browsers`、`.tmp\fixtures` 的时间戳不应变化。

## 变更记录

- 2026-12-19：按回收站排查结论落地临时文件治理。Playwright 锁定 `1.65.2`（devDependency）并把浏览器装到 `.tmp\browsers`；E2E 改用 `frontend/e2e/smoke.mjs` 的 `launchPersistentContext` 固定 profile；新增 `backend/tests/conftest.py`（`.tmp\tmp` 重定向 + `.tmp\fixtures` 共享大 JSON）；`TEMP_DIR` 默认改到 `.tmp\tmp` 并新增 `FLL_TEMP_DIR`；新增 `scripts\clean-tmp.ps1`（路径校验 + 回收站基线校验）。
- 2026-12-19（第二轮）：回收站再次涨到 2385 条 / 61.7 MB 后补充治理。新增 `scripts\recycle-report.ps1`（一次调用出全部分类与分布，替代多次临时探测）与 `scripts\verify-round.ps1`（单进程跑完单测+构建+E2E，并校验本轮回收站增量）；`stats_service._write` 改为就地覆盖，去掉每次计数都删除旧文件的做法；本章节补充「来源与下限」实测表、单轮进程上限与可执行检查项。
- 2026-12-20：回收站涨到 5463 条 / 588.9 MB 后定位到主因——`test_jpeg_structure` / `test_png_gif_structure` 在用例内现场生成 20MB 级 `big.jpg` / `big.png` / `big.gif`（合计 575.8 MB，占 98.7%）。新增 `conftest.ensure_fixture(name, producer)`：大体积素材只在 `.tmp\fixtures` 生成一次并复用；本章节补充 2026-12-20 异常项表与 fixture 复用检查项。另外发现 `Shell.Application` 的条目数在同一进程内会返回过期快照（出现 5834 -> 5834 的假 0），`verify-round.ps1` / `clean-tmp.ps1` 的计数改为遍历各盘 `$Recycle.Bin` 下的 `$I*` 记录，单轮上限按实测（仅单测 324 条、全量约 450 条）调到 500。
