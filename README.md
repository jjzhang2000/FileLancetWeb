# FileLancetWeb

浏览器里的文件解剖台：上传或拖拽一个文件，既能直接预览内容，也能逐层展开它的字节级结构，看清每个字段落在哪个偏移、占了几个字节。

A file anatomy workbench in the browser: drop in a file to preview its content right away, then unfold its byte-level structure layer by layer and see exactly which offset each field sits at and how many bytes it takes.

- **在线入口**：<https://artozi.com/filelancet/>（中文 / English 一键切换）
- **结构树 + 字段级解析**：覆盖 JPEG、TIFF、PNG、GIF、BMP、PSD/PSB、CR2、CRW、AI、CDR、ZIP、EPUB、PDF、JSON、XML、HTML、CSS
- **节点级查看**：任意节点都能单独取出自己的字节——节点内 Hex 使用文件绝对偏移，图片与 HTML 节点可直接预览，压缩条目按需解压后再继续解析
- **书籍与图形渲染**：EPUB 按章渲染，PDF 以及与 PDF 兼容的 AI 按页渲染
- **文本能力**：编码检测与手动切换、按行分页、正则搜索高亮、Markdown 渲染（源文件超过 2MB 时降级为源文）
- **校验与属性**：MD5 / SHA256、EXIF（GPS 度分秒、XMP / ICC / MakerNote 展开）、扩展名与内容类型不符时给出告警
- **中英双语**；上传的文件不做持久化，只留在当前会话的临时目录里

- **Online**: <https://artozi.com/filelancet/> (Chinese / English, one-click switch)
- **Structure tree with field-level parsing**: covers JPEG, TIFF, PNG, GIF, BMP, PSD/PSB, CR2, CRW, AI, CDR, ZIP, EPUB, PDF, JSON, XML, HTML, CSS
- **Node-level inspection**: every node can hand over its own bytes — the node Hex view uses absolute file offsets, image and HTML nodes can be previewed directly, and archive entries are decompressed on demand before parsing continues
- **Book and vector rendering**: EPUB rendered chapter by chapter, PDF and PDF-compatible AI rendered page by page
- **Text tooling**: encoding detection with manual switching, line-based paging, regex search highlighting, Markdown rendering (falls back to source text when the file exceeds 2MB)
- **Checks and properties**: MD5 / SHA256, EXIF (GPS in degrees-minutes-seconds, XMP / ICC / MakerNote expanded), plus a warning when the extension does not match the content type
- **Bilingual UI**; uploaded files are never persisted — they only live in the current session's temp directory

## 支持的文件格式 / Supported formats

| 分组 / Group | 格式 / Formats |
|---|---|
| 图片 / Images | JPG / JPEG / PNG / GIF / BMP |
| 图片 / Images | TIFF / PSD / PSB / CR2 / CRW |
| 矢量图 / Vector graphics | AI / CDR |
| 压缩文件 / Archives | ZIP |
| 书籍 / Books | EPUB / PDF |
| 结构化文本 / Structured text | MD / JSON / XML / HTML / CSS |
| 纯文本 / Plain text | TXT |
| 其它 / Other | 上表之外的格式按二进制处理：Hex 视图 + MD5 / SHA256，不构建结构树<br>Formats outside the table are treated as binary: Hex view + MD5 / SHA256, with no structure tree |

## 截图 / Screenshots

| PSD 结构树 / PSD structure tree | 节点级查看（JPEG） / Node view (JPEG) |
|---|---|
| ![PSD 结构树 / PSD structure tree](.screenshots/structure-psd.png) | ![节点级查看 / Node view](.screenshots/node-box-jpeg.png) |

| EPUB 按章渲染 / EPUB chapter rendering | PDF 按页渲染 / PDF page rendering |
|---|---|
| ![EPUB 预览 / EPUB preview](.screenshots/epub-preview.png) | ![PDF 预览 / PDF preview](.screenshots/pdf-preview.png) |

![英文界面 / English UI](.screenshots/e2e-i18n-en.png)

## 快速开始 / Quick start

```bash
# 安装依赖 / Install dependencies
cd backend && pip install -r requirements.txt
cd ../frontend && npm install

# 启动开发环境
# Start the dev environment
# 终端 1：后端 / Terminal 1: backend
cd backend && python -m uvicorn app.main:app --reload
# 终端 2：前端 / Terminal 2: frontend
cd frontend && npm run dev
```

前端开发服务器按终端输出的地址访问，页面路径固定为 `/filelancet/`。Windows 用户在 PowerShell 中执行同样的命令即可。

Open the dev server at the address printed in the terminal; the page path is always `/filelancet/`. On Windows, run the same commands in PowerShell.

## 技术栈 / Tech stack

| 层 / Layer | 技术选型 / Stack |
|---|---|
| 前端 / Frontend | React 19 + TypeScript + Vite + Base UI (@base-ui/react) + Tailwind CSS + react-markdown |
| 后端 / Backend | FastAPI + Uvicorn + chardet + Pillow + filetype + pypdfium2 |

## 限制与配置 / Limits and configuration

| 项 / Item | 说明 / Description |
|---|---|
| 单文件上传 / Single upload | 上限 100MB，超过直接拒绝；环境变量 `FLL_MAX_UPLOAD_BYTES` 可调整<br>Capped at 100MB and larger files are rejected; adjust the cap with `FLL_MAX_UPLOAD_BYTES` |
| 临时目录 / Temp directory | 上传文件落在 `FLL_TEMP_DIR`，默认仓库根下 `.tmp/tmp`，仅在当前会话内可访问<br>Uploads land in `FLL_TEMP_DIR` (default `.tmp/tmp` under the repo root) and are reachable only within the current session |
| 数据目录 / Data directory | 统计计数等运行期数据放在 `FLL_DATA_DIR`，默认仓库根下 `.data`<br>Runtime data such as the analysis counter lives in `FLL_DATA_DIR` (default `.data` under the repo root) |
| Markdown 预览 / Markdown preview | 源文件超过 2MB 时关闭整体渲染，只保留「源文」分页<br>Above 2MB the whole-document render is disabled and only the Source tab remains |
| 文件持久化 / Persistence | 不做持久化：既不落库，也不发送给任何第三方服务，会话结束后清理<br>No persistence: nothing goes into a database or to any third-party service, and files are cleaned up when the session ends |

## 项目结构 / Project layout

| 目录 / Path | 说明 / Description |
|---|---|
| `frontend/` | React 前端：`src/` 界面与 i18n 字典，`e2e/` Playwright 脚本，`public/about.*.md` 关于页<br>React frontend: UI and i18n dictionaries in `src/`, Playwright scripts in `e2e/`, about page in `public/about.*.md` |
| `backend/` | FastAPI 后端：`app/structure/` 结构解析适配器，`app/services/` 分析服务，`tests/` 单测<br>FastAPI backend: structure adapters in `app/structure/`, analysis services in `app/services/`, tests in `tests/` |
| `scripts/` | 本地运维脚本（PowerShell：临时目录清理、回收站报告、单轮验证），只在本机保留，不入库<br>Local ops scripts (PowerShell: temp cleanup, recycle-bin report, round verification); kept locally, untracked |
| `.screenshots/` | 仅 README 展示的截图；E2E 断言截图落在 `.tmp/shots/`，不进版本库<br>Only the screenshots shown in README; E2E assertion screenshots go to `.tmp/shots/` and stay untracked |
| `.trae/documents/` | 需求、设计、i18n 方案与结构字段审计文档<br>Requirements, design, i18n plan and structure-field audit documents |

## 开发方式 / Development approach

本项目使用 Trae 做 AI 辅助编程：人负责定需求、给验收标准并逐条核对，结构解析适配器、i18n 文案、单元测试与 Playwright E2E 脚本先由 AI 起草，再逐项实测与修订后才合入。

This project is built with Trae as an AI programming assistant: humans set the requirements, define the acceptance criteria and check every item, while structure adapters, i18n copy, unit tests and Playwright E2E scripts are first drafted by AI and only merged after being measured and revised item by item.

本地 Trae 会话记录中可以确认的模型是 `DeepSeek-V4-Pro-Official`（该项目工作区手工选用的模型）；其余 Agent 会话走 `auto` 路由，客户端不记录最终命中的具体型号。

The only model that local Trae session records can confirm is `DeepSeek-V4-Pro-Official` (manually selected for this workspace); the other agent sessions use the `auto` route, so the client never records which model actually served them.

## 文档 / Documentation

- [需求文档 / Requirements](.trae/documents/requirements.md)
- [设计文档 / Design](.trae/documents/design.md)
- [i18n 方案 / i18n plan](.trae/documents/i18n-plan.md)
- [结构字段审计 / Structure field audit](.trae/documents/structure-field-audit.md)

## 许可证 / License

[MIT](LICENSE) © 2026 Eddie Zhang
