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

### 减少碎片

1. 一轮任务内的 PowerShell 探测合并成单个脚本文件执行，不要连续多次 `-Command`：每次 `powershell.exe` 启动都会在 `%TEMP%` 生成并删除 `__PSScriptPolicyTest_*`（一次事故：446 条）。单轮新增探测进程数超过 20 次即视为不合格。
2. `npm run build` 与 `vite preview` 会清空并重写 `frontend\dist`，属于正常行为；但同一轮内不要反复构建，一轮一次为上限。

## 变更记录

- 2026-12-19：按回收站排查结论落地临时文件治理。Playwright 锁定 `1.65.2`（devDependency）并把浏览器装到 `.tmp\browsers`；E2E 改用 `frontend/e2e/smoke.mjs` 的 `launchPersistentContext` 固定 profile；新增 `backend/tests/conftest.py`（`.tmp\tmp` 重定向 + `.tmp\fixtures` 共享大 JSON）；`TEMP_DIR` 默认改到 `.tmp\tmp` 并新增 `FLL_TEMP_DIR`；新增 `scripts\clean-tmp.ps1`（路径校验 + 回收站基线校验）。
