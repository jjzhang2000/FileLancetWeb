# FileLancetWeb 国际化（i18n）实施方案

目标：中短期支持中文 / 英文。浏览器主语言为中文（含简繁及各地区）显示中文，其余显示英文；允许用户手选语言并记住选择。

本文只做方案，不含代码改动。所有数字均为本轮实测（统计口径见文末「统计方法」）。

---

## 1. 现状盘点

> 以下为实施前实测快照，当前状态见 §8。

### 1.1 前端

- `frontend/src` 共 23 个 ts/tsx 文件含中文，约 330 行。
- 剔除注释后真正要抽取的**界面文案约 188 条**（149 处字符串字面量 + 39 处 JSX 文本），集中在 17 个组件/模块。
- 其中 `LazyStructureTree.tsx` 的 `TYPE_LABELS` 单张映射表就占 72 条（77 个类型展示名），是最大单点。
- 其余代码里的中文绝大部分是注释（`types/index.ts` 47 行中文里没有一条 UI 文案，`api.ts` 33 行里只有 1 条）。
- 现状：`index.html` 硬编码 `<html lang="zh-CN">` 与中文标题；无任何 locale 机制；数字用 `toLocaleString()`（跟随浏览器，不跟随应用语言）。

### 1.2 后端

- `backend/app` 共 33 个 py 文件含中文。排除 docstring 后中文字面量 **1382 处（去重 1133）**。

| 类别 | 位置 | 约计条数 | 示例 |
| --- | --- | --- | --- |
| 结构节点 label / description | `structure/adapters/*`（20 个适配器） | ~1000 | `FF D8 · 文件起始标记`、`调色板`、`3 个顶层记录块` |
| EXIF 标签名与标准含义 | `services/exif_tags.py`、`services/meta_detail.py` | ~330 | `顺时针90°`、`未压缩`、`分辨率信息` |
| 异常文案（`LazyStructureError` 等） | 适配器 + `lazy_common.py` + `node_view.py` | ~70 | `非法的节点路径`、`条目已加密，无法解压` |
| 空文件提示 `empty_message` | 各适配器 | 14 | `文件为空，无法解析 PNG 结构` |
| 书籍 / 节点提示 `note` | `epub_book.py`、`pdf_book.py`、`node_view.py` | ~35 | `该 PDF 已加密，只能预览空口令可读的部分` |
| 格式展示名 `FormatSpec.label` | `structure/registry.py` | 19 | `JPEG 图片`、`CDR 矢量图` |
| HTTP 错误 `detail` | `routers/file_router.py` | 19 | `无法读取该节点的字节` |
| 文本/统计错误 | `text_service.py`、`stats_service.py` | 4 | `不支持的编码: xxx` |

其中**直接进前端展示**的是：`format_label`、结构节点 `label`/`description`、`note`、`empty_message`、以及经 `HTTPException(detail=str(e))` 透出的异常文案（`file_router.py` 中 `LazyStructureError` 与 `ValueError` 都是原样透出，只有兜底分支才换成固定中文）。

### 1.3 测试对中文文案的耦合（关键约束）

- **后端单测：248 条断言直接断言中文字符串**，全部集中在结构适配器与 API 测试（`description` / `label` / `format_label` / `detail`）。例如 `assertIn("3 个顶层记录块", result.root.description)`、`assertEqual(result.format_label, "CDR 矢量图")`。
- 其中只有 2 条断言把 `detail` 当字符串用（`test_api_binary_and_encoding.py:82,97`），其余都是结构内容断言。
- **前端 e2e：5 个脚本中 4 个共 76 行选择器依赖中文 UI**（`node-box.mjs` 40、`pdf-preview.mjs` 16、`epub-preview.mjs` 14、`bmp-psd-structure.mjs` 6），例如 `getByTitle('上一页')`、`getByRole('button', { name: '结构' })`、`getByText('名称 / 索引')`。5 个脚本各自 `launchPersistentContext`，且复用同一 `.tmp\browser\profile`。
- `.trae/agents.md` 曾规定「所有面向用户的文本必须使用中文」，与本次目标冲突；该规则已修订为「默认中文、支持中英双语，新增文案同时补齐 zh/en」，详见 §8。

---

## 2. 关键决策

### 2.1 语言探测规则

取 `navigator.languages[0]`（为空时退回 `navigator.language`），转小写后判断**主语言子标签是否为 `zh`**：

- `zh`、`zh-CN`、`zh-TW`、`zh-HK`、`zh-MO`、`zh-Hans`、`zh-Hant-TW` → **中文**
- 其它一切（含空值、`navigator` 不存在）→ **英文**

理由：
1. `startsWith("zh")` 天然覆盖简繁、地区、脚本三类子标签，不需要维护地区白名单，也不会被 `zh-Hant-*` 之类漏掉。
2. 用 `languages[0]` 而不是 `navigator.language`，因为多语言用户的主语言在列表首位；`["en-US","zh-CN"]` 的主语言是英文，按需求应显示英文。
3. 显式回退英文，不做 `navigator.language` 之外的任何猜测（时区、IP 一律不用）。

### 2.2 持久化与优先级

- 存储键 `fl.locale`，值为 `zh` / `en`，存 `localStorage`。存储值非法（被改坏）时清除并回退探测。
- 优先级：**URL `?lang=zh|en` > localStorage 用户选择 > 浏览器探测 > 英文**。
- **只在用户手点切换时写入存储**；首次访问不落盘，这样用户之后改浏览器语言仍然生效。
- `?lang=` 只作用于本次访问、不写入存储 —— 它同时是 e2e 与分享链接的稳定入口，也能覆盖持久 profile 里残留的选择。

### 2.3 切换入口：页首右列，与计数同一行

页首三列现状：图标 80px（定宽）+ 中间标题三行（`flex-1`）+ 右侧累计计数（`text-xs`，约 150px）；容器 `max-w-[800px]`、`px-4`、`gap-3`。

- **结论：放得下。** 800px 下三列固定占用约 32 + 24 + 80 + 24 + 210（计数 + 两态切换）≈ 370px，中间列仍有约 430px。
- 放置方式：右列内、与累计计数**同一行右对齐**，`shrink-0 whitespace-nowrap`，形如 `[中 | EN]` 的两态切换（当前语言高亮）。不新增行，页首高度（标题 `leading-8` + 两行 `leading-6` = 80px）不变。
- **唯一约束**：英文副标题必须控制在约 40 字符以内（16px 字号下约 330px），例如 `Analyze structure, preview contents`。若翻译后仍超长，退路是把切换器移到页脚（组件独立，改动一行），不建议为此压缩中列或缩字号。
- 不放页脚首选的原因：页脚在长页面最底部，切换语言的发现成本高；而语言切换是「首屏就该看到」的全局设置。

### 2.4 前端方案：自研 JSON 字典 + Context，不引入 react-i18next

**结论：自研。** `src/i18n/zh.ts` / `en.ts` + `LocaleProvider` + `useT()`。

理由：
1. 文案量约 190 条、只有 2 种语言，不需要 ICU、命名空间懒加载、后端翻译工作流等重型能力。
2. 可拿到**编译期键校验**：`zh.ts` 导出 `Messages` 类型，`en.ts` 声明为同一类型，漏译/多键直接编译失败——这比 i18next 的运行时回退更符合本项目「类型先行」的风格。
3. 零新增依赖。项目现有依赖极简（React、react-markdown、base-ui、cva、clsx、tailwind-merge、lucide），`wheel-paging`、`format`、`Pager` 等都是手写的轻量件。
4. react-i18next 需要引入 i18next + react-i18next（约 20KB gz 量级）+ 初始化样板 + Suspense/异步资源语义，对本项目是纯负担。
5. 只有 3 处可数文案（文件数、命中数、行区间），用「字符串或 `(params) => string`」的消息类型即可解决，不引 ICU。

**侵入程度：低且机械。** 不改任何状态机、请求逻辑或布局，只是把字面量换成 `t("key")`：
- 新增 3 个文件（`i18n/zh.ts`、`i18n/en.ts`、`i18n/index.tsx`）+ `main.tsx` 包一层 Provider；
- 17 个组件机械替换，两张映射表（`TAB_LABELS`、`TYPE_LABELS`）改为「类型 → key」；
- 数字格式化收敛到 `formatNumber()`（内部 `Intl.NumberFormat(locale)`），替换现有 `toLocaleString()`。

### 2.5 后端方案：分层——界面壳层 key 化，深层技术说明第一批保留中文

**结论：不采用「后端按请求语言返回本地化文案」，也不做「全量 key 化」，而是分层处理。**

| 路线 | 改动量 | 风险 |
| --- | --- | --- |
| A. 后端按请求语言本地化（`Accept-Language` + 翻译表） | 1382 处文案 × 2 语言；需要把 lang 注入到纯函数解析层（`contextvars`），适配器全部要感知请求 | 解析层目前是无状态纯函数，注入语言会污染最核心、测试最密的模块；双语文案与 f-string 参数容易漂移；248 条中文断言仍需保持中文默认才不破，等于英文路径零测试覆盖 |
| B. 全量改成稳定 key，前端翻译 | 1382 处改为 `*_key` + `*_args`；前端英文字典约 1100 条（含大量格式术语）；248 条后端断言全部改成断言 key | 一次性重写 20 个适配器的文案层 + 前端大字典 + 单测，回归面最大；惰性结构树每页 100 行，多两个字段会放大响应体 |
| **C. 分层（推荐）** | 壳层约 105 条 key 化，深层 ~1330 条先保留中文 | 英文界面先可用；风险集中在 105 条；248 条断言仅 2 条受影响 |

**C 的具体切分：**

- **C1（第一批做）界面壳层 key 化，约 105 条**：`format_label` 19 条、HTTP 错误 19 条、`empty_message` 14 条、`note`/书籍提示 ~35 条、结构异常 ~20 条。
  - 做法：`HTTPException.detail` 统一为 `{code, message, params}`（`FILE_TOO_LARGE` / `FILE_NOT_FOUND` 已是这个形状，属于补齐而非改形状）；`note` 类**增量**增加 `note_code`（保留 `note` 中文作为回退）；`format_label` 增量增加 `format_label_code`。
  - 前端 `ApiError` 已有 `code` 字段，直接按 code 查字典；查不到时回退到后端 `message`（中文），再兜底 `Request failed (HTTP n)`。
  - 增量字段而非替换，是**刻意为了不破坏现有 248 条中文断言**（只改 2 条把 `detail` 当字符串的断言）。
- **C2（第一批不做）深层技术说明，~1330 条**：结构节点的 `description`/`label`、EXIF 术语表。
  - 理由：这些是格式语法注解（`SOI`、`IFD0`、`XMP`、`ICC`、`调色板`），标识符本身承载主要信息；1320 处分布在 20 个纯函数适配器里，且被 248 条单测逐条断言，key 化的收益/风险比最差。
  - 已知限制要写进交付说明：**英文界面下结构树「值/说明」列仍为中文**。
  - 后续（阶段 4）按适配器分批推进，优先级：JSON/XML/CSS/EPUB/ZIP/PDF（语法结构类）> 二进制容器类。

### 2.6 `about.md` 这类纯文本内容的双语方案

- 拆为 `frontend/public/about.zh.md` 与 `about.en.md`，按当前 locale 取文件（`about.${locale}.md`），失败回退 `zh`。
- 两份文件保持**相同的二级标题顺序**；节标题（`支持的文件格式` / `免责声明`）不写死在组件里，改为 `SiteIntro` 内一张 `SECTION_TITLES: Record<Locale, {formats, disclaimer}>` 映射，`extractSection` 按当前语言的标题切段。
- `BUG_REPORT_SECTION` 目前是 `SiteIntro.tsx` 内的内联 Markdown 常量，直接进字典（含 mailto 链接），不进 about 文件。
- 备选（不采用）：用构建期把 Markdown 转成字典条目，或引入 markdown-i18n 工具链——对 2 个文件、~30 行内容是过度设计。

---

## 3. 前端文案清单（按组件）

| 组件 | 字符串 / JSX 条数 | 主要文案 | 建议 key 前缀 |
| --- | --- | --- | --- |
| `MainPage.tsx` | 13 / 7 | 页首副标题、`累计分析 N 个文件`、预览 Tab（源文/预览/结构/Hex）、Markdown 过大提示、`正在加载...`、页脚备案 | `main.*` |
| `LazyStructureTree.tsx` | 72 / 7 | `TYPE_LABELS` 全部 77 项、表头（名称 / 索引、类型、偏移、大小、值）、`加载中...`、`加载更多…`、`已截断…`、`（无法读取完整值）` | `tree.*` |
| `FileProperties.tsx` | 15 / 2 | 属性名（文件名/大小/MIME/内容检测/类型告警/MD5/SHA256/行数/字符数）、分类标题（基础属性/图片属性/EXIF/`XX 属性`）、`复制`/`展开`/`收起`/`解析`、`无法识别`、`扩展名与内容不符` | `props.*` |
| `NodeViewPanel.tsx` | 10 / 5 | Tab（Hex/预览/解压结构）、`节点内 … 文件偏移 …`、`加载中`、`无法读取节点字节`、`预览加载失败`、`无法读取节点数据`、`收起节点框` | `node.*` |
| `TextPreview.tsx` | 6 / 6 | `暂无文本内容`、`正在加载...`、`第 x–y 行 / 共 n 行`、`本页有 n 行内容过长`、`上一页`/`下一页` | `text.*` |
| `EpubPreview.tsx` | 7 / 0 | `章节加载失败`、`目录加载失败`、`这本电子书没有可预览的章节`、`正在加载章节...`、`该章节没有可显示的内容`、`第 x / y 页 · 第 a / b 章` | `epub.*` |
| `PdfPreview.tsx` | 8 / 2 | `该 PDF 没有可显示的页面`、`页信息加载失败`、`读取页信息...`、`正在测量内容框...`、`第 n 页渲染失败`、页码串 | `pdf.*` |
| `SearchBar.tsx` | 2 / 2 | `搜索(支持正则)...`、`个匹配`、`正则`、`搜索中...` | `search.*` |
| `Pager.tsx` | 4 / 0 | `首页`/`上一页`/`下一页`/`末页`（`title` 属性） | `pager.*` |
| `FileDropZone.tsx` | 4 / 2 | `拖拽文件到此处`、`释放以导入文件`、`选择文件`、`正在处理...`、`上传失败`、大小超限 | `upload.*` |
| `SiteIntro.tsx` | 3 / 0 | 关于节标题、`问题反馈` 内联 Markdown | `about.*` |
| `StructureView.tsx` | 0 / 3 | `无法解析文件结构`、`正在解析结构...`、`规范定义：` | `structure.*` |
| `EncodingSelector.tsx` | 2 / 1 | `编码:`、`(检测)`、`当前编码:` | `encoding.*` |
| `HexViewer.tsx` | 1 / 0 | `地址: … 加载中...` | `hex.*` |
| `ImageViewer.tsx` | 1 / 1 | `图片预览`（alt）、`无法加载图片` | `image.*` |
| `MarkdownPreview.tsx` | 0 / 1 | `暂无内容` | `markdown.*` |
| `services/api.ts` | 1 / 0 | `请求失败（HTTP n）` | `api.*` |
| 新增（语言切换器） | — | `中` / `EN`、无障碍标签 | `locale.*` |
| **合计** | **149 / 39** | | |

---

## 4. 后端文案体量与路线对比

体量见 1.2，路线对比见 2.5。补充两条容易忽略的判断：

1. **`file_router.py` 只有兜底分支才换固定文案**，适配器抛出的 `LazyStructureError` 原文会直接进 `detail`。这意味着「错误提示本地化」不需要改 20 个适配器：只需要在异常上带 code（`LazyStructureError(code, params, message)`），路由组装 `{code, message, params}` 即可，适配器里文案仍可保留中文。
2. **`format_label` 是前端唯一直接展示的后端「名称类」字段**（文件分析结果里），19 条、语义极稳定，是 C1 里收益最高的一批。

---

## 5. 分阶段实施计划

每阶段的验证统一走项目既有入口，不新增流程：
`powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify-round.ps1 -WithE2E`

### 阶段 0：i18n 地基与语言切换（S）

- 范围：新增 `src/i18n/{zh.ts,en.ts,index.tsx}`（探测、持久化、`?lang`、`useT`/`useLocale`、`formatNumber`）；`main.tsx` 挂 Provider；`MainPage` 的页首（副标题 + 切换器）与页脚；`document.documentElement.lang` 与 `document.title` 随语言更新；`index.html` 的 `lang` 保留 `zh-CN` 作为无脚本兜底。
- 验证：
  - `npm run build` + `npm run lint`；
  - 浏览器语言分别设为 `zh-CN` / `zh-TW` / `en-US` / `ja-JP`，确认首屏语言；
  - 手选后刷新仍生效；`?lang=en` 能覆盖存储值且不写存储；
  - 800px 宽度下页首三列不换行、不挤压标题。

### 阶段 1：界面文案全量抽取（M）

- 范围：上表 17 个文件；两张映射表改键；`toLocaleString()` 收敛为 `formatNumber()`；英文文案控制在约定长度（Tab 2–9 字符、属性名 ≤ 14 字符、类型名 ≤ 12 字符）。
- 验证：`build` + `lint`；`npm run e2e`（中文路径全绿）；新增一次英文冒烟：首页 → 上传 TXT → 切 Tab → 搜索命中 → 打开节点框 → 页脚；800px 截图核对英文单列布局与结构树固定列宽（64/76/56px）不溢出。

### 阶段 2：后端壳层 key 化（M）

- 范围：`models/schemas.py` 增 `note_code` / `format_label_code` / `code+params`；`file_router.py` 19 处 detail 统一形状；`lazy_common`/`node_view`/`epub_book`/`pdf_book` 的 note 与异常带 code；`registry.py` 19 个 `format_label_code`；前端 `ApiError` 消费 code、字典补 ~105 条。
- 验证：后端单测（改 `test_api_binary_and_encoding.py` 2 条 detail 断言，新增 code 断言）；e2e 覆盖错误路径（超大文件、空文件、错误编码、不支持结构的格式）；中英两种语言各跑一次。

### 阶段 3：纯文本内容双语（S）

- 范围：`about.zh.md` / `about.en.md`；`SiteIntro.tsx` 的节标题映射与 `loadAbout(locale)`；`BugReport` 入字典。
- 验证：两种语言下「支持的文件格式」「免责声明」「问题反馈」三块内容正确；`about.en.md` 缺失时回退中文不报错。

### 阶段 4：深层结构说明与 EXIF 术语 key 化（L，中短期不做）

- 范围：按适配器分批，`description`/`label` 增 `*_key` + `params`；前端按命名空间补字典；同步重写对应单测断言（248 条）。
- 建议顺序：JSON / XML / CSS / EPUB / ZIP / PDF → 图片与二进制容器（PNG/GIF/BMP/PSD/TIFF/JPEG/AI/CDR）→ EXIF 术语。

**中短期建议**：阶段 0–3 交付，即可让英文用户得到完整可用的界面；阶段 4 登记为已知限制（结构树说明列仍中文）。

---

## 6. 风险与坑

1. **e2e 会成片失败（最高优先级）**。Playwright 默认 locale 是 `en-US`，语言探测上线当天，`node-box.mjs` 等 76 行中文选择器全部失配。必须与默认语言切换**同一次变更**里：5 个脚本的 `launchPersistentContext` 加 `locale: 'zh-CN'`，并在目标 URL 追加 `?lang=zh`（持久 profile 里可能残留上次手选的 `en`）。这是本次改动最容易漏、且一漏就阻塞 CI 的点。
2. **后端 248 条中文断言**。按 2.5 的 C 路线只有 2 条需要改；若改走全量 key 化，等价于重写全部结构断言，且从此只验证 key 不验证内容。
3. **`lang` 属性**：`index.html` 硬编码 `zh-CN`，必须随 locale 切换更新，否则英文界面的断词、朗读、字体回退仍按中文处理。字体栈已含 `PingFang SC` 等中文族系，英文优先命中 `-apple-system`/`Segoe UI`，无需调整；但结构树类型列是 `w-[64px] truncate`，英文类型名必须用短词（`PI`、`Chunk`、`Field`、`Stream`），否则会被截断成 `Processi…`。
4. **页首三列**：中列预算约 430px（见 2.3）。英文副标题超 40 字符会换行，破坏「标题三行」的对齐设计；退路是把切换器移至页脚，而不是压缩字号。
5. **数字与日期**：`toLocaleString()` 跟随浏览器而非应用语言，英文用户可能看到中文习惯的分组；统一走 `Intl.NumberFormat(locale)`。页脚 `getFullYear()` 无需本地化；文件大小保留 `KB/MB` 固定单位，不做度量本地化。
6. **中文/英文混排**：阶段 2 之后英文界面里结构树说明列仍是中文，需在交付说明中写明，避免被当成 bug。
7. **`about.md` 双份漂移**：两份文件必须同结构同顺序，节标题只在 `SiteIntro` 一处维护；新增章节要两份一起加。
8. **不要在阶段 2 引入 `Accept-Language` 中间件**：结构解析层是无状态纯函数，语言只能靠 `contextvars` 注入，侵入核心模块且与可选缓存冲突；C1 的 key 方案已经足够。
9. **URL E2E 测试器与注册表列宽**：`node-box.mjs` 有大量 `getByTitle('中央目录')`、`getByTitle('数据')` 之类依赖**后端中文 label** 的选择器——阶段 2 不动这些字段，所以这些断言安全；阶段 4 一旦动 `label`，这批断言必须同步改。
10. **规则口径（已处理）**：`.trae/agents.md` 已改为「默认中文、支持中英；新增文案必须同时补齐 zh/en」，不会再按旧规则把英文文案改回中文（见 §8）。

---

## 7. 工作量粗估（按改动面）

| 阶段 | 新增文件 | 修改文件 | 文案条目 | 规模 |
| --- | --- | --- | --- | --- |
| 0 地基 | 3 | 2（`main.tsx`、`MainPage`） | 5 | S |
| 1 界面文案 | 0（字典随 0 建） | 17 组件 + 2 映射表 | ~188（zh/en 各一份） | M |
| 2 后端壳层 | 0 | 8 后端文件 + 2 前端（`api.ts`、字典） | ~105 | M |
| 3 纯文本 | 1（`about.en.md`） | 2（`about.zh.md`、`SiteIntro`） | ~10 | S |
| 4 深层说明 | 0 | 20 适配器 + 248 条断言 | ~1330 | L |
| 测试适配 | — | 5 个 e2e 各 +2 行；后端 2 条断言 | — | S |

---

## 附：统计方法

- 前端：对 `frontend/src/**/*.{ts,tsx}` 去注释后用正则提取含 CJK 的字符串字面量与 JSX 文本。
- 后端：`ast` 解析 `backend/app/**/*.py`，排除 docstring 与注释，统计含 CJK 的 `Constant` 字符串，并按父节点归类（`dict[label]`、`kw[empty_message]`、`f-string` 等）。
- 测试：正则扫描 `backend/tests/*.py` 中 `assert*` 行含中文的断言（248 条）；扫描 `frontend/e2e/*.mjs` 中 `getByText/getByTitle/getByRole/hasText` 行含中文的选择器（76 行）。

---

## 8. 实施记录（落地与方案偏差）

阶段 0–5 已全部落地。与上文方案不同的地方及原因：

1. **后端不做「code + 前端映射表」，改为「一条消息同时下发中英两份」。**
   `backend/app/i18n.py` 的 `Catalog`（中文模板 → 英文模板）在产生文案处写成
   `_M("模板 {}", 参数)`，节点序列化时拆成 `label`/`label_en`、
   `description`/`description_en`；节点提示、书籍提示与 EXIF 取值同理
   （`note`/`note_en`、`value`/`value_en`），错误 detail 为
   `{code, message, message_en, params}`。这样解析层仍是纯函数、不需要
   `contextvars` 或 `Accept-Language`，前端也不必维护上千条 `key → 文案` 字典，
   切换语言无需重新请求接口；代价是响应体每个节点多一个英文串
   （100 行一页约 +4 KB）。
2. **248 条中文断言未重写**：中文仍是默认语言且措辞逐字未变，断言继续验证内容；
   改为新增 `backend/tests/test_i18n.py`，检查「各适配器 Catalog 英文非空、
   结构树中英成对、英文不含 CJK」，比「只验证 key」更有约束力。
3. **`about.md` 拆成 `about.zh.md` / `about.en.md`**：nginx 由精确匹配改为正则，
   两份必须同结构同顺序，节标题只在 `SiteIntro` 维护。
4. **e2e**：5 个中文脚本固定 `locale: 'zh-CN'` 且 URL 带 `?lang=zh`；新增
   `frontend/e2e/i18n-smoke.mjs`（`npm run e2e:i18n`）做英文冒烟。
5. **未 key 化**：EPUB / 节点 HTML 预览里注入净化 HTML 的「坏图占位」诊断文本
   仍是中文——它属于书籍内容而非界面文案，HTML 与界面语言解耦；其余界面与
   结构说明已全部双语。
6. **`.trae/agents.md` 的语言规则已修订**：原「所有面向用户的文本必须使用中文」
   改为「默认中文、支持中英双语；新增界面文案必须同时补齐 zh/en」，与本文方案一致；
   §1.3 与 §6 中关于旧规则的描述已同步更正。
