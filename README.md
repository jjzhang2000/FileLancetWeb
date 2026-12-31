# FileLancetWeb

浏览器里的文件解剖台：上传或拖拽一个文件，既能直接预览内容，也能逐层展开它的字节级结构，看清每个字段落在哪个偏移、占了几个字节。

- **在线入口**：<https://artozi.com/filelancet/>（中文 / English 一键切换）
- **结构树 + 字段级解析**：覆盖 JPEG、TIFF、PNG、GIF、BMP、PSD/PSB、CR2、CRW、AI、CDR、ZIP、EPUB、PDF、JSON、XML、HTML、CSS
- **节点级查看**：任意节点都能单独取出自己的字节——节点内 Hex 使用文件绝对偏移，图片与 HTML 节点可直接预览，压缩条目按需解压后再继续解析
- **书籍与图形渲染**：EPUB 按章渲染，PDF 以及与 PDF 兼容的 AI 按页渲染
- **文本能力**：编码检测与手动切换、按行分页、正则搜索高亮、Markdown 渲染（源文件超过 2MB 时降级为源文）
- **校验与属性**：MD5 / SHA256、EXIF（GPS 度分秒、XMP / ICC / MakerNote 展开）、扩展名与内容类型不符时给出告警
- **中英双语**；上传的文件不做持久化，只留在当前会话的临时目录里

## 支持的文件格式

| 分组 | 格式 |
|---|---|
| 图片 | JPG / JPEG / PNG / GIF / BMP |
| 图片 | TIFF / PSD / PSB / CR2 / CRW |
| 矢量图 | AI / CDR |
| 压缩文件 | ZIP |
| 书籍 | EPUB / PDF |
| 结构化文本 | MD / JSON / XML / HTML / CSS |
| 纯文本 | TXT |
| 其它 | 上表之外的格式按二进制处理：Hex 视图 + MD5 / SHA256，不构建结构树 |

## 截图

| PSD 结构树 | 节点级查看（JPEG） |
|---|---|
| ![PSD 结构树](.screenshots/structure-psd.png) | ![节点级查看](.screenshots/node-box-jpeg.png) |

| EPUB 按章渲染 | PDF 按页渲染 |
|---|---|
| ![EPUB 预览](.screenshots/epub-preview.png) | ![PDF 预览](.screenshots/pdf-preview.png) |

![英文界面](.screenshots/e2e-i18n-en.png)

## 快速开始

```bash
# 安装依赖
cd backend && pip install -r requirements.txt
cd ../frontend && npm install

# 启动开发环境
# 终端 1：后端
cd backend && python -m uvicorn app.main:app --reload
# 终端 2：前端
cd frontend && npm run dev
```

前端开发服务器按终端输出的地址访问，页面路径固定为 `/filelancet/`。Windows 用户在 PowerShell 中执行同样的命令即可。

## 技术栈

- **前端**：React 19 + TypeScript + Vite + Tailwind CSS + react-markdown
- **后端**：FastAPI + Uvicorn + chardet + Pillow + filetype + pypdfium2

## 限制与配置

| 项 | 说明 |
|---|---|
| 单文件上传 | 上限 100MB，超过直接拒绝；环境变量 `FLL_MAX_UPLOAD_BYTES` 可调整 |
| 临时目录 | 上传文件落在 `FLL_TEMP_DIR`，默认仓库根下 `.tmp/tmp`，仅在当前会话内可访问 |
| 数据目录 | 统计计数等运行期数据放在 `FLL_DATA_DIR`，默认仓库根下 `.data` |
| Markdown 预览 | 源文件超过 2MB 时关闭整体渲染，只保留「源文」分页 |
| 文件持久化 | 不做持久化：既不落库，也不发送给任何第三方服务，会话结束后清理 |

## 项目结构

```
frontend/            # React 前端：src/ 界面与 i18n 字典，e2e/ Playwright 脚本，public/about.*.md 关于页
backend/             # FastAPI 后端：app/structure/ 结构解析适配器，app/services/ 分析服务，tests/ 单测
scripts/             # PowerShell 脚本：临时目录清理、回收站报告、单轮验证
.screenshots/        # 结论截图与 E2E 断言截图
.trae/documents/     # 需求、设计、i18n 方案与结构字段审计文档
```

## 开发方式

本项目使用 Trae 做 AI 辅助编程：人负责定需求、给验收标准并逐条核对，结构解析适配器、i18n 文案、单元测试与 Playwright E2E 脚本先由 AI 起草，再逐项实测与修订后才合入。

本地 Trae 会话记录中可以确认的模型是 `DeepSeek-V4-Pro-Official`（该项目工作区手工选用的模型）；其余 Agent 会话走 `auto` 路由，客户端不记录最终命中的具体型号。

## 文档

- [需求文档](.trae/documents/requirements.md)
- [设计文档](.trae/documents/design.md)
- [i18n 方案](.trae/documents/i18n-plan.md)
- [结构字段审计](.trae/documents/structure-field-audit.md)

## 许可证

[MIT](LICENSE) © 2026 Eddie Zhang
