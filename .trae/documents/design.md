# FileLancetWeb 设计文档

## 一、API 设计

下表为对外路径（站内其他项目同样挂在各自子路径下）。后端进程内部仍以 `/api` 为前缀，Nginx 去掉 `/filelancet` 前缀后转发；前端接口前缀由 `import.meta.env.BASE_URL + 'api'` 推导，生产即 `/filelancet/api`。

国际化约定：为支持中英双语，结构节点、提示与 EXIF 条目在中文 `label` / `description` / `note` / `value` 之外**同时下发英文**（`label_en` / `description_en` / `note_en` / `value_en`，分析结果多一个 `format_label_en`），前端按当前界面语言取、英文为空时回退中文；英文取值为空的字段可省略。错误响应体统一为 `{ "code": "...", "message": "中文", "message_en": "English", "params": [] }`（`detail` 内），前端优先按 `message_en` 显示英文。

| 方法 | 路径 | 请求参数 | 响应 | 说明 |
|---|---|---|---|---|
| POST | `/filelancet/api/file/upload` | `file` (multipart) | `{ "id": "uuid", "filename": "...", "size": 1024 }` | 上传文件，返回文件 ID |
| GET | `/filelancet/api/stats` | — | `{ "analyzed_files": 0 }` | 站点累计分析计数（每次上传分析成功后 +1） |
| GET | `/filelancet/api/file/{id}/meta` | — | `{ "filename", "size", "mime", "md5", "sha256" }` | 获取文件元信息 |
| GET | `/filelancet/api/file/{id}/text` | `?encoding=utf-8&start=1&lines=200` | `{ "encoding", "start_line", "lines": [{ "line", "text", "truncated" }], "has_more", "truncated_lines" }` | 按行分页获取文本，只解码当前页 |
| GET | `/filelancet/api/file/{id}/text/full` | `?encoding=utf-8` | `{ "content": "...", "encoding": "utf-8" }` | 一次性获取全文（仅小文件 Markdown 预览） |
| GET | `/filelancet/api/file/{id}/hex` | `?offset=0&length=256` | `{ "offset", "bytes": [0x00, ...], "ascii": "..." }` | 分页获取 Hex 数据 |
| GET | `/filelancet/api/file/{id}/stats` | `?encoding=utf-8` | `{ "lines", "chars", "words" }` | 获取文本统计 |
| POST | `/filelancet/api/file/{id}/search` | `{ "query", "regex" }` | `{ "matches": [{ "line", "col", "text" }] }` | 正则搜索文本 |
| GET | `/filelancet/api/file/{id}/analysis` | — | `{ "structure_kind": "tree/list/bytes", "format", "format_label", "preview", "encoding", "structure_available" }` | 判定结构种类与可用能力（`preview` 取 `image` / `markdown` / `epub` / `pdf` / `null`） |
| GET | `/filelancet/api/file/{id}/structure` | `?path=&offset=0&limit=100&value=0` | `{ "format", "kind", "total_size", "root", "references", "path", "has_more", "next_offset", "value", "value_truncated" }` | 获取统一节点模型的结构树；JSON / XML / HTML / CSS / JPEG / TIFF / CR2 / CRW / PNG / GIF / BMP / PSD / ZIP / EPUB / PDF 统一按节点路径定位、子项分页与按需取完整值。数据类节点只给偏移与大小（`extra.tree_data`） |
| GET | `/filelancet/api/file/{id}/node` | `?path=/2/4/1` | `{ "path", "name", "offset", "length", "page_size", "preview", "structure", "note" }` | 数据节点信息：字节区间与节点框可用的 Hex / 预览 / 解压结构能力 |
| GET | `/filelancet/api/file/{id}/node/hex` | `?path=&offset=0&length=256` | `{ "offset", "absolute_offset", "total_size", "page_size", "bytes", "ascii", "dump" }` | 按节点区间分页读 Hex：`offset` 相对节点起点，地址列取文件绝对偏移（每页 16 行） |
| GET | `/filelancet/api/file/{id}/node/preview` | `?path=` | 图片：原始字节 + `image/*`；文本/HTML：`{ "kind", "mime", "text", "truncated", "note" }` | 节点预览：图片按 image/* 返回可显示内容；HTML 按书籍预览同一套白名单净化，包内图片改写为 `data-node-path`、缺失/超限/外链换成可读占位 |
| GET | `/filelancet/api/file/{id}/node/resource` | `?path=OEBPS/images/cover.jpg` | 图片原始字节 + `image/*`（`Cache-Control: private, max-age=600`） | 节点框 HTML 预览里的包内图片：按包内路径按需解压，只服务图片类型，缺失/非图片/超限给可读 400 |
| GET | `/filelancet/api/file/{id}/node/structure` | `?path=&inner=&offset=0&limit=100&value=0` | 同 `/structure`（`path` 定位节点，`inner` 定位解压内容里的子项） | 压缩条目 / 可解码 PDF 流 / CDR `cmpr` 列表按需解压后生成结构树，支持分页与取值 |
| GET | `/filelancet/api/file/{id}/epub` | — | `{ "title", "chapters": [{ "index", "title", "href" }], "chapter_count", "declared_bytes", "note" }` | EPUB 书籍目录：按 OPF spine 串起的章节表（`linear="no"` 跳过），标题取自 toc.ncx / nav.xhtml |
| GET | `/filelancet/api/file/{id}/epub/chapter` | `?index=0` | `{ "index", "title", "html", "chapter_count", "truncated", "note" }` | EPUB 单章内容：白名单净化后的 HTML（禁脚本），图片为 `data-epub-path` 占位 |
| GET | `/filelancet/api/file/{id}/epub/resource` | `?path=OEBPS/images/cover.jpg` | 图片原始字节 + `image/*` | 章节内嵌图片按包内路径按需解压，只服务图片类型 |
| GET | `/filelancet/api/file/{id}/pdf` | — | `{ "title", "page_count", "encrypted", "note" }` | PDF 书籍目录：书名（/Info /Title 或 PDFium 元数据）、页数与可读提示；加密文件给 400 可读说明 |
| GET | `/filelancet/api/file/{id}/pdf/page` | `?index=0&width=800` | PNG 原始字节 + `image/png` | PDF 单页渲染：按前端实测页宽（夹在 120–1600 px）等比缩放；页码越界、加密、损坏都给可读 400 |
| GET | `/filelancet/api/file/{id}/exif` | — | `{ "entries": [{ "tag_id", "tag_name", "value", "ifd", "detail?" }] }` | 提取图片 EXIF 属性；XMP / ICC / MakerNote 这类大段字节附带 `detail` 展开树 |
| GET | `/filelancet/api/file/{id}/raw` | — | 原始文件字节流 | 下载原始文件 |
| GET | `/filelancet/api/file/{id}/image-preview` | — | 可直接渲染的图片字节流（`Cache-Control: private, max-age=600` + `ETag`，条件命中回 304） | 图片预览 Tab：普通图片回原始字节；CR2 / CRW 返回内嵌 JPEG（`image/jpeg`），浏览器无法解码 RAW 容器时不再断链。字节是文件内容的纯函数，允许浏览器复用，避免每次切 Tab 重传整份图片 |

### 文件生命周期

```
上传 ──→ 保存到临时目录 ──→ 生成 UUID ──→ API 操作 ──→ 会话结束自动清理
```

---

## 二、模块设计

### 2.1 后端模块

#### 2.1.1 `file_service.py` — 文件存储与基础操作

| 职责 | 说明 |
|---|---|
| `save_upload(file)` | 接收上传文件，保存到临时目录，返回文件 ID |
| `get_file_path(id)` | 根据 ID 获取文件路径 |
| `get_file_info(id)` | 获取文件基本信息（名称、大小、MIME） |
| `cleanup()` | 清理临时目录中的过期文件 |

内容检测（`_detect_type_info` / `_detect_mime`）规则：

- `mime_type` 按扩展名推导；`mime_type_detected` 按文件头检测，二者独立比较。
- 文件头检测顺序：`filetype` 已知签名 → UTF-8 BOM → UTF-16LE/BE BOM →
  无 BOM UTF-16 的 NUL 分布特征（零字节占比 ≥20% 且集中在奇数/偶数位）→ 严格 UTF-8。
- 解码成功后再做结构化嗅探：先剥掉开头的 U+FEFF，完整文件按 `json.loads` /
  `ElementTree.fromstring` 判定 JSON / XML，超过嗅探窗口的文件按起始字符与结构特征判定。
- 无法解码但控制字符占比低于 2%（如 GBK / Big5）仍归为 `text/plain`，避免误报二进制。
- 其余非空文件归为 `application/octet-stream`（明确二进制）；空文件为 `null`。
- `mime_mismatch` 只在文本族与二进制族之间比较；文本类扩展名遇到二进制内容、
  或非空但无法归类的内容时置为 `true`，空文件不告警。

#### 2.1.2 `text_service.py` — 列表结构（文本行）

| 职责 | 说明 |
|---|---|
| `detect_encoding(file_path)` | 使用 chardet 检测编码，返回编码名和置信度 |
| `read_text(file_path, encoding)` | 以指定编码读取全文（仅小文件场景） |
| `read_page(file_path, encoding, start_line, max_lines)` | 按行分页读取，只解码到当前页结束；超长单行截断并标记 |
| `iterate_lines(file_path, encoding)` | 按行迭代，产出 (行号, 行文本)，统计与搜索共用 |
| `get_stats(file_path)` | 统计行数、字符数、字数 |

#### 2.1.3 `bytes_view.py` / `binary_service.py` — 字节序列底座

| 职责 | 说明 |
|---|---|
| `mapped(file_path)` | 以只读 mmap 访问文件字节，避免整文件读入内存 |
| `read_range(file_path, offset, length)` | 读取字节区间 |
| `read_hex(file_path, offset, length)` | 按偏移量和长度读取字节，返回原始字节、ASCII 对照与统一格式的 `dump` 文本 |
| `format_hexdump(data, offset)` | 唯一的 hexdump 实现：地址列 + 每行 16 字节（前 8/后 8 用 `-` 分隔）+ `\|` 起的 ASCII 列，Hex 视图与节点框 Hex 共用 |
| `format_range(data, offset, length, limit)` | 区间 hexdump 预览（地址取绝对偏移），超长以省略号结尾 |
| `compute_hashes(file_path)` | 计算 MD5 和 SHA256 哈希值 |

#### 2.1.4 `image_service.py` / `exif_tags.py` / `meta_detail.py` — 图片属性

| 职责 | 说明 |
|---|---|
| `extract_exif(file_path)` | 提取图片 EXIF 属性（Image / Exif / GPS / Interop 等 IFD）；JPEG 的 ICC 在 APP2 段，没有对应 EXIF 标签时从 `img.info["icc_profile"]` 补一条 Image 属性 |
| `tag_name(tag_id, ifd)` | 标签 ID → 可读名称，属性面板与结构树共用 |
| `lookup_meaning(tag_id, value)` | 标签值的标准化含义 |
| `meta_detail.build_detail(tag_id, tag_name, raw, make_hint)` | XMP / ICC / MakerNote 的深入解析：返回 `{kind, note, nodes}` 展开树；不处理的标签返回 `None`，解析异常由调用方降级为原始字节 |
| `meta_detail` 体积约束 | 节点数 ≤ 160、深度 ≤ 8、单值 ≤ 1K 字符；超出写进 `note`，可展开属性的值列只显示字节数（如 `1.2 KB`） |

#### 2.1.5 `structure/` — 结构抽象

| 模块 | 职责 |
|---|---|
| `model.py` | 统一节点模型 `StructureNode`（kind/name/label/offset/length/children/extra）与 `Analysis`、`StructureResult`（含惰性结构的分页与取值字段） |
| `registry.py` | 格式注册表：以结构种类（tree/list/bytes）描述各格式的分析与展示能力；`paged_builder` 表示按节点路径分页构建的惰性适配器；`signatures` 提供结构格式的文件头签名（扩展名与内容不符时不给结构能力）；图片族内容检测优先于扩展名 |
| `adapters/jpeg.py` | JPEG → tree（惰性）：段/扫描 → 头部与压缩数据，EXIF 段复用 TIFF 适配器 |
| `adapters/tiff.py` | TIFF/IFD → tree（惰性）：IFD、条目、Tag/Value 字节节点；被 JPEG 的 APP1 复用，也独立服务 `.tif/.tiff` |
| `adapters/cr2.py` | CR2 → tree（惰性）：复用 TIFF 的 IFD 链与条目解析，补 `CR2 Header`（CR 版本标记 + RAW IFD 偏移）与 `CR2 Private IFD`（RAW 条带总量、内嵌 JPEG 缩略图/原图信息、图像尺寸等） |
| `adapters/crw.py` | CRW → tree（惰性）：佳能 CIFF 容器（`II` + 头长度 + `HEAPCCDR`），堆区末尾目录 → 记录/子目录逐层展开；ImageInfo / ImageFormat / WhiteSample / ColorBalance / ShotInfo / ExposureInfo / FlashInfo 等记录按 ExifTool 定义拆成字段，内联值与堆区记录共用解析，内嵌 JPEG 预览、损坏/越界降级 |
| `adapters/png.py` | PNG → tree（惰性）：签名 + 块表，IHDR 字段、PLTE 颜色项、连续 IDAT 聚合、tEXt/zTXt/iTXt 文本取值 |
| `adapters/gif.py` | GIF → tree（惰性）：文件头、逻辑屏幕、全局/局部调色板、逐块图像与图像数据子块、扩展（含 NETSCAPE 循环次数） |
| `adapters/bmp.py` | BMP → tree（惰性）：文件头、DIB 头（12/16/40/52/56/64/108/124 各版本字段）、位域掩码、调色板颜色项、像素数据（1/4/8/16/24/32 位与 RLE/位域压缩描述、BI_RGB 行对齐换算）；偏移越界、截断、非法头给可读降级 |
| `adapters/psd.py` | PSD / PSB → tree（惰性）：文件头、颜色模式数据（索引色调色板）、图像资源（逐块 `8BIM` + 资源 ID 中文说明，缩略图/ICC 等大块走 `tree_data`）、图层与蒙版（Layer Info → 图层记录 → 边界/混合模式/通道数据/附加信息，Global Layer Mask，附加信息块）、图像数据（原始 / RLE 行字节数表 + 扫描行 / ZIP）；PSB（版本 2）与 PSD 同一套层级，仅把图层与蒙版段长度、图层信息长度、图层 extra data 长度、通道数据长度、蒙版与混合范围长度、附加信息块长度按 8 字节读取，根节点类型标 `psb` |
| `adapters/json_tree.py` | JSON → tree（惰性）：mmap 上按 JSON Pointer 定位，一次只返回一层直接子项 |
| `adapters/lazy_common.py` | 惰性适配器共享件：`build_tree_result` 统一入口（空文件/签名校验回调、路径定位、`offset/limit` 分页、取值、结果装配）、字节序整数读取、数据/字段/调色板/叶子/容器描述符、CSS/XML 的未闭合块分页、预览与取值上限、`/0/2/1` 序号路径与统一节点构造 |
| `adapters/markup_tree.py` | XML / HTML → tree（惰性）：同名标签计数定位闭合，属性/文本/注释节点逐层展开；HTML 宽容错。`scan_children` 对外暴露一层子项扫描，供属性面板解析 XMP 片段复用 |
| `adapters/css_tree.py` | CSS → tree（惰性）：样式表 → 规则块/@规则 → 声明，支持嵌套规则 |
| `adapters/zip_tree.py` | ZIP → tree（惰性）：EOCD + 中央目录为条目来源（含名称/CRC/偏移，无需扫描数据区），逐条条目 → 本地文件头/数据（文本内容走节点框）；未找到 EOCD 时只给可读截断节点 |
| `adapters/epub.py` | EPUB → tree（惰性）：容器层复用 `zip_tree`，语义层解析 `META-INF/container.xml` → OPF 的元数据/清单/阅读顺序/指南 + toc.ncx 或 nav.xhtml 的章节层级 |
| `adapters/pdf.py` | PDF → tree（惰性）：手写容错解析 `%PDF` 签名 → startxref → 经典 xref 表 / xref 流（沿 `/Prev` 链，深度与环检测）→ trailer → 间接对象 → 对象流（Flate 解压）→ `/Root → /Pages → /Kids` 页面树；xref 不可用时按 `N G obj` 扫描兜底（≤2 万对象 / 1.2 秒）；流数据只给偏移与大小（`tree_data`），内容走节点框 |
| `adapters/cdr.py` | CDR → tree（惰性）：RIFF 容器 + 表单类型/版本（vrsn / fver），LIST 记录惰性展开；`cmpr` 压缩列表按 libcdr 的 zlib + 块长度表结构，在节点框里按需解压并复用记录扫描逻辑，带声明长度/单条流/总量三重解压上限 |
| `node_view.py` | 数据节点视图（所有格式共用）：按节点区间分页读 Hex、生成预览、压缩条目 / 可解码 PDF 流 / CDR `cmpr` 列表按需解压后生成结构；带体积/解压预算，加密、超限、格式不支持都降级为可读错误或可读说明 |
| `epub_book.py` | EPUB 书籍预览：按 OPF spine 顺序逐章取 xhtml，白名单净化成可安全注入的 HTML（禁脚本/样式/事件/链接），图片解析成 `data-epub-path` 包内路径交前端换资源地址；书内无 h1~h6 时把 class 块按「书内 CSS 字号分档 → 类名语义」换成 h2~h5、图注类换 `p.epub-caption`、整段加粗短段落升 h4（不执行也不写回书内样式）；单章解压 ≤1 MB、输出 HTML ≤1 MB、图片 ≤8 MB、spine 声明总量 >64 MB 只提示「按需读取当前章节」；非 EPUB、缺 container/OPF/spine、章节损坏都降级为可读说明 |
| `pdf_book.py` | PDF 书籍预览：用 pypdfium2（PDFium 绑定）按页渲染 PNG，页宽由前端内容框实测宽度决定（夹在 120–1600 px）、按原页宽等比缩放；只渲染当前页、不整本转换、不落盘缓存；PDFium 非线程安全，渲染串行化；加密 / 损坏 / 页码越界 / 组件缺失都降级为可读说明 |

除 JSON（子项跳过语义特殊）外，二进制 / 文档适配器都经 `lazy_common.build_tree_result`
装配：适配器只提供签名校验、子项枚举与可选的根摘要 / 取值实现，空文件判定、路径
定位、`offset/limit` 分页、取值与结果字段由共享入口统一处理。CSS / XML 的「未闭合
块即停」分页走 `page_markup_nodes`；字节序整数读取与数据 / 字段 / 调色板 / 叶子 /
容器描述符也集中在同一模块，各格式不再重复实现分页和边界逻辑。

XML / HTML / CSS 在注册表里同样是 `list`（源文按行分页、编码可切换），同时提供
`paged_builder`，因此前端会出现「结构 + 源文 + Hex」三个标签页；结构结果本身
`kind=tree`。

JSON 在注册表里仍是 `list`（源文按行分页、编码可切换），同时提供 `paged_builder`，
因此前端会同时出现「源文」与「结构」两个标签页；结构结果本身 `kind=tree`。

JPEG / TIFF / CR2 / CRW / PNG / GIF / BMP / PSD 是二进制格式，注册表里是 `tree` +
`paged_builder`（不被当作源文解码），只出现「结构 + 预览 + Hex」；各格式的
`signatures` 用于内容校验，`.jpg` 里装 PNG 时不会亮出结构标签页，而是回退到图片
字节视图。图片族的内容检测优先于扩展名：GIF 内容命名成 `.png` 时按 GIF 解析，
JPEG 内容命名成 `.png` / `.gif` 时按 JPEG 解析，BMP（`BM`）与 PSD（`8BPS`）同理。
CR2 与 TIFF 共用文件头：仅当扩展名是 `.cr2` 且内容检测为 TIFF / Canon CR2 时按
CR2 解析，`.tif/.tiff` 仍走 TIFF；CRW 是独立的 CIFF 容器，不会被 TIFF / JPEG 认领。

ZIP 是 `tree` + `paged_builder`，只出现「结构 + Hex」；EPUB 同样是 `tree` +
`paged_builder`，另带 `epub_book_preview`，出现「预览 + 结构 + Hex」，默认停在预览。
二者的内容检测优先于扩展名：ZIP 内容命名成 `.txt` 时仍按压缩包解析（不再当文本解码），EPUB
内容（`application/epub+zip`）优先于 `.zip` 扩展名归 EPUB；扩展名为 `.zip` /
`.epub` 而文件头不是 ZIP 时结构能力与书籍预览同时关闭、回退 Hex。EPUB 必须排在
ZIP 之前匹配，否则 EPUB 会先命中共用的 ZIP 签名。

真实电子书的 `mimetype` 条目常常排在 `META-INF/container.xml` 之后、甚至压缩存储，
文件头只能认出「这是个 ZIP」。因此业务侧一律走 `registry.match_path`：`match` 判定为
ZIP 时再看包里有没有 OCF 标记（`epub.looks_like_epub`：存在 container.xml，或
`mimetype` 条目内容为 `application/epub+zip`），命中即按 EPUB 解析，普通 ZIP 仍归
ZIP。否则这些电子书会既没有书籍预览、也看不到 OPF 语义结构，只剩压缩包树。

PDF 与 EPUB 同属「书籍」：`tree` + `paged_builder`，另带 `pdf_book_preview`，出现
「预览 + 结构 + Hex」，默认停在预览。内容检测为 `application/pdf` 时优先于扩展名
（真实 PDF 改名成 `.txt` 仍按 PDF 解析）；扩展名为 `.pdf` 而内容检测是文本族时跳过
PDF，让文本格式命中，把文本文件改名成 `.pdf` 仍能按原文阅读。扩展名是 `.pdf`、
内容却不是 `%PDF` 时签名校验关闭结构能力与书籍预览，直接回退 Hex，
`adapters/pdf.py` 也不会给出半截空树。

#### 2.1.6 `analysis_service.py` — 分析入口

| 职责 | 说明 |
|---|---|
| `analyze(...)` | 按注册表判定结构种类与能力，文本类附带检测编码；`structure_available` 由 `paged_builder` 存在且文件头签名匹配（`_content_matches`）决定；`preview` 依次取图片预览 / Markdown 渲染 / EPUB、PDF 书籍预览（书籍预览同样要求签名匹配） |
| `build_structure(spec, path, pointer, offset, limit, want_value)` | 统一走 `paged_builder`（按路径/分页/取值），`offset` 下限 0、`limit` 夹在 1..`MAX_PAGE_SIZE` |

#### 2.1.7 `schemas.py` — 数据模型

```
FileInfo       → id, filename, size, mime_type, mime_type_detected, mime_mismatch, md5, sha256
TextContent    → content, encoding
TextLine       → line, text, truncated
TextPage       → encoding, start_line, lines, has_more, truncated_lines
HexData        → offset, total_size, bytes, ascii
TextStats      → lines, chars, words
SearchMatch    → line, col, text
SearchResult   → matches, truncated
ExifEntry      → tag_id, tag_name, value, ifd, detail
ExifDetail     → kind, note, nodes
ExifDetailNode → label, value, children（可递归）
Analysis       → structure_kind, format, format_label, preview, encoding, structure_available
StructureNode  → kind, name, label, offset, length, description, children, extra（数据节点带 tree_data）
StructureResult→ format, kind, total_size, root, references, path, has_more, next_offset, value, value_truncated
NodeInfo       → path, name, offset, length, page_size, preview, structure, note
NodePreviewCapability  → kind(image/text/html), mime, note
NodeStructureCapability→ format, label, page_size
NodeHexData    → offset, absolute_offset, total_size, page_size, bytes, ascii, dump
NodeTextPreview→ kind, mime, text, truncated, note
EpubChapterRef → index, title, href
EpubOutline    → title, chapters, chapter_count, declared_bytes, note
EpubChapter    → index, title, html, chapter_count, truncated, note
```

### 2.2 前端模块

#### 2.2.1 组件树

```
App
└── MainPage                 # 按 /analysis 的 structure_kind 与能力推导 tab
    ├── FileDropZone         # 导入区域（拖拽 / 选择文件）
    ├── FileMetaInfo         # 文件信息卡片（基础属性 + 行数/字符数 + EXIF 分组 + 大段属性展开）
    ├── FileProperties       # 文件信息卡片的实现（基础属性 / 图片属性 / EXIF 分组，XMP、ICC、MakerNote 可展开）
    ├── EncodingSelector     # 编码选择器（list 结构显示）
    ├── 内容区域（按 tab 切换）
    │   ├── 源文Tab          → TextPreview    # 列表结构：等宽字体逐行预览
    │   ├── 预览Tab          → MarkdownPreview # Markdown 渲染（preview=markdown）
    │   ├── 预览Tab          → EpubPreview     # EPUB 书籍分页预览（preview=epub）
    │   ├── 预览Tab          → PdfPreview      # PDF 书籍逐页预览（preview=pdf）
    │   ├── 预览Tab          → ImageViewer     # 图片预览（preview=image）
    │   ├── 结构Tab          → StructureView   # 统一节点模型的结构树
    │   │       ├── LazyStructureTree          # 全部有结构的格式：按节点懒加载的结构树
    │   │       └── NodeViewPanel              # 数据节点框（挂在结构框下方、同高）：预览 / 解压结构 / Hex
    │   └── 字节Tab          → HexViewer       # 字节序列：Hex 分页视图（固定最后，兜底）
    └── SiteIntro            # 网站简介（底部about框，MarkdownBody 渲染）
```

#### 2.2.2 组件职责

| 组件 | 职责 |
|---|---|
| `FileDropZone` | 导入文件；导入后通知 MainPage 加载分析结果 |
| `FileMetaInfo` / `FileProperties` | 展示文件元信息卡片（`FileProperties.tsx` 导出 `FileProps`）；list 结构额外显示行数和字符数，图片额外显示 EXIF 分组；XMP / ICC / MakerNote 行的值列只显示字节数、行末右对齐「解析」开关，展开为节点树（ICC 为两列表格），展开期间锁住属性区高度、只在内部滚动 |
| `EncodingSelector` | 下拉选择编码；切换时请求后端以新编码重新解码 |
| `TextPreview` | 等宽字体源文分页预览，固定 400px 高度；只渲染当前页，翻页与搜索定位按需加载 |
| `MarkdownPreview` | 预览面板；渲染主体 `MarkdownBody` 同时供 SiteIntro 复用 |
| `EpubPreview` | EPUB 书籍预览：按 OPF 阅读顺序逐章请求 `/epub/chapter`，正文排进「列宽=页宽、容器高=页高」的多列容器，靠断列分页——段落/标题/列表项/图片按不可分割单元整块留在同一页，单块超页时按行续排、大图等比缩到一页内；页宽/页高取内容框实测值（ResizeObserver + 图片解码 + 字体就绪后重新标定），一页一屏、无内部滚动条（内容框 `overflow: hidden` + 整块 `translateX(-页码×页宽)`）；正文排版由 `index.css` 的 `.epub-flow` 作用域样式接管（书内 `<style>`/`style`/`class` 已被后端剥离，字体沿用站点正文字体）；滚轮沿用 `useWheelPaging`（一次手势一页），本章末页继续翻即加载下一章第一页，翻上一页则停到上一章末页，首页/末页按章节表两端定位，翻页栏常驻显示「第 x / y 页 · 第 i / n 章 + 章节标题」；注入的 HTML 是后端白名单净化结果，图片经 `data-epub-path` 换成 `/epub/resource` 直链 |
| `PdfPreview` | PDF 书籍预览：请求 `/pdf` 取书名与页数，按内容框实测宽度（×设备像素比，夹在 320–1600 px）请求 `/pdf/page`，图片 contain 居中、一页一屏、内容框 `overflow: hidden`，不产生内部滚动条与横向滚动；滚轮沿用 `useWheelPaging`（一次手势一页），翻页栏与 EPUB / Hex 同构（首页/上一页/下一页/末页 + 居中「第 x / y 页」），相邻页预取避免闪白；加载态与错误态共用同一张固定高度卡片，切换 Tab 与翻页都不改变卡片高度、不移动页面其他区域 |
| `HexViewer` | 左侧地址栏 + 中间十六进制 + 右侧 ASCII；行文本直接渲染后端 `dump`（与结构树字节节点同一实现），分页加载，首页/前一页/后一页/末页导航 |
| `ImageViewer` | 仅负责图片预览（自适应缩放），取 `/image-preview`（RAW 由后端取内嵌 JPEG）；结构展示交给 StructureView。首次切到预览后由 MainPage 保留挂载：切走只隐藏（绝对定位 + `invisible`）不卸载，Blob 对象 URL 与已解码位图全程复用，来回切 Tab 不重新请求、不重新解码 |
| `StructureView` | 请求 `/structure`，渲染规范链接与结构树；全部格式统一走 `LazyStructureTree`。数据节点点击后把选择交给 MainPage（结构框自身高度不变），由 MainPage 在固定内容框之后渲染 `NodeViewPanel`，高度与结构框一致；在内容区内保留挂载：切到其他标签时只隐藏（绝对定位 + `invisible`），不卸载，展开层级/已加载分页/滚动位置均保留 |
| `LazyStructureTree` | 惰性结构树（JSON/XML/HTML/CSS/JPEG/TIFF/PNG/GIF/BMP/PSD/ZIP/EPUB/PDF 共用）：名称/索引、类型、偏移、大小、值五列；展开节点与「加载更多」按需请求，长值展开取完整值；数据节点行只显示偏移与大小并支持点击（不再内联 hexdump），文本节点保留「摘要 → 全文」；加载函数由 props 注入（文件结构或解压结构共用同一棵树）；偏移列统一 `0x` + 8 位小写十六进制（与 Hex 地址列同口径），节点类型按当前界面语言展示（英文用短词，保证 64px 类型列不被截断） |
| `NodeViewPanel` | 数据节点框：头部显示节点名、偏移/大小与关闭按钮，Tab 从左到右为预览 / 解压结构 / Hex（能力不适用时隐藏，默认选第一个可用），Hex 每页 16 行、地址列取文件绝对偏移；预览图片按 Blob、文本等宽、HTML 空 sandbox iframe；解压结构用同一套 `LazyStructureTree` 渲染 `/node/structure`，地址为「节点起点 + 解压内容相对偏移」的参照值；内容区绝对定位叠放，已访问 Tab 保持挂载，切 Tab 与翻页不改变高度 |
| `Pager` | 四键翻页栏（首页 / 上一页 / 下一页 / 末页 + 居中状态文本），Hex、节点框、PDF、EPUB 共用；状态文本排版与 `title` 由调用方给出 |
| `HexDumpRows` | Hex 行渲染：按固定行数输出后端 `dump`，不足用不换行空格补齐，Hex 视图与节点框 Hex 共用 |
| `PanelNotice` | 内容区整块提示卡（加载中 / 失败 / 空内容），结构框与 Markdown 预览共用，错误态统一 `text-destructive` |
| `PreviewState` | 书籍预览的空态覆盖层，PDF / EPUB 共用 |
| `lib/format` | `formatOffset`（`0x` + 8 位小写十六进制）与 `formatSize`（B/KB/MB，未知长度为「—」），结构树与节点框共用 |
| `SiteIntro` | 读取 `/about.{locale}.md`（英文缺失回退 `about.zh.md`）并用 `MarkdownBody` 渲染；按语言取「支持的文件格式 / 免责声明」两节，反馈文案走字典，始终在页面底部显示 |

#### 2.2.3 数据流

```
FileDropZone ──(file_id)──→ MainPage
  ├── /meta + /analysis 并行 ──→ FileMetaInfo / tab 组合 / EncodingSelector
  ├── list 结构 ──→ /text 首页 ──→ TextPreview；/stats 后台加载 ──→ FileMetaInfo
  ├── 选择编码 ──→ /text?encoding=xxx&start=1（只取首页）+ /stats 后台重算 ──→ TextPreview
  ├── preview=image ──→ /exif ──→ FileProperties（XMP/ICC/MakerNote 的 detail 随之返回）；/image-preview ──→ ImageViewer
  ├── preview=epub ──→ /epub（章节表）──→ /epub/chapter?index=n（逐章）──→ EpubPreview；图片 ──→ /epub/resource
  ├── preview=pdf ──→ /pdf（书名与页数）──→ /pdf/page?index=n&width=（逐页 PNG）──→ PdfPreview
  ├── structure_available ──→ /structure ──→ StructureView
  └── bytes 结构 ──→ /hex ──→ HexViewer
```

#### 2.2.4 结构判定与 tab 推导

```
后端 /analysis 返回 structure_kind 与能力，前端不再按扩展名判断：

tabs = []
preview == "epub"         → 预览（书籍分页预览，置首并作为默认选中的标签页）
preview == "pdf"          → 预览（书籍逐页预览，置首并作为默认选中的标签页）
structure_available       → 结构
preview == "markdown"     → 预览
structure_kind == "list"  → 源文
preview == "image"        → 预览
Hex（bytes）              → 对所有文件常驻，固定最后作为兜底

单 tab 时不渲染标签栏（如纯二进制文件直接显示 Hex）。
JSON / XML / HTML / CSS：结构 + 源文 + Hex，默认停在结构。
JPEG / TIFF / CR2 / CRW / PNG / GIF / BMP / PSD：结构 + 预览 + Hex，默认停在结构。
ZIP：结构 + Hex，默认停在结构（压缩包不做文本解码）。
EPUB：预览 + 结构 + Hex，默认停在预览（与 Markdown 的预览同样置首）。
PDF：预览 + 结构 + Hex，默认停在预览（书籍类格式与 EPUB 同一规则）。
Markdown（无结构能力）：预览 + 源文 + Hex，默认仍为预览，保持原样。

内容检测为 `application/octet-stream` 时，注册表在匹配扩展名之前直接返回
`binary`（bytes），因此即使扩展名是 `.html`/`.json`，也不会生成结构或源文
标签：只保留 Hex，默认即 Hex 兜底，不对二进制做文本解码。

图片族（内容检测为 `image/*`）里内容优先于扩展名：PNG 内容命名 `.jpg` 时按
`image`（bytes + 图片预览）处理，TIFF 内容命名 `.jpg` 时按 `tiff` 解析，
BMP（`image/bmp`）与 PSD（`image/vnd.adobe.photoshop`）同理。CR2 内容是 TIFF
变体（内容检测为 `image/x-canon-cr2` 或 `image/tiff`），只在扩展名 `.cr2` 时优先
按 `cr2` 解析；`.tif/.tiff` 仍按 TIFF，两者互不误判。
结构格式还有文件头签名兜底：`.jpg` 里是无法识别的乱码时 `structure_available=false`，
不渲染结构标签页，直接回退 Hex。

图片预览标签页的驻留与缓存（一次加载、反复切换复用）：
  1. 前端按「首次访问后保留挂载」处理：`MainPage` 用 `imageMountedFor` 记住首次切到
     预览的文件 id，之后切到结构 / Hex 只把内容区改成绝对定位 + `invisible`，不卸载
     `ImageViewer`；换文件时 id 不匹配自然卸载并释放对象 URL。这样 Blob URL 与浏览器
     已解码的位图都复用，来回切 Tab 不再发起 `/image-preview`，也没有重新解码等待；
  2. 后端 `/image-preview` 不再回 `no-store`：按上传 id + 大小 + 表示（`source` 原字节 /
     `cr2`/`crw` 内嵌 JPEG）生成强 `ETag`，`Cache-Control: private, max-age=600`；
     `If-None-Match` 命中（含 `W/` 与列表形式）在读取、切片文件之前就返回 304，
     RAW 也不会为了一次校验再整份读盘；
  3. HTML 入口的 `no-cache` 只作用于 `index.html` / `about.*.md`（见部署文档 nginx
     配置），与预览二进制无关；`/assets/` 仍长缓存；
  4. 验收由 `frontend/e2e/image-preview.mjs`（`npm run e2e:image-preview`）覆盖：
     首次预览恰好 1 次请求且响应带 ETag / max-age，来回切 3 轮后请求数仍为 1、
     图片 src 与 naturalWidth 不变、切回耗时低于 400ms。


结构树的数据类节点（Data / Value / 子块 / 条带 …）只给偏移与大小，字节内容一律
不在树里渲染：行内只有长度摘要，点击后在结构框下方的节点框里按需查看
Hex / 预览 / 解压结构（见 3.12）。同一份数据在页面任何时刻只出现一次。
文本类节点（行内 200 字符预览、展开取全文）属于「摘要 → 全文」的有意设计，
预览只是全文前缀，不构成重复渲染。
```

---

### 2.3 国际化（i18n）

界面支持中文（默认）与英文，完整方案见 `i18n-plan.md`，实现要点：

- **语言解析**：优先级为 `?lang=` > localStorage 手选 > 浏览器探测 > 英文；`?lang=`
  只影响本次访问、不写存储（分享链接与 e2e 用它固定语言，避免持久 profile 里
  残留的手选语言干扰）。浏览器探测取 `navigator.languages[0]`，小写后以 `zh`
  开头即中文（覆盖简繁与地区子标签），其余一律英文。
- **前端**：`frontend/src/i18n/zh.ts` 是唯一的键来源，`en.ts` 声明为
  `Messages = Record<keyof typeof zh, string>`，漏译/多键都是编译错误；
  `LocaleProvider` 提供 `useLocale()`（`locale` / `setLocale` / `t` / `pick` /
  `formatNumber`），并同步 `<html lang>`、`document.title`。数字统一走
  `Intl.NumberFormat(locale)`。
- **后端**：`backend/app/i18n.py` 提供 `Catalog`（中文模板 → 英文模板）与 `Msg`
  （一条消息同时带中英两份，可用 `+` / `i18n.join` 拼接）；适配器在产生文案的
  地方调用 `_M("模板 {}", 参数)`，节点序列化时拆成 `label`/`label_en`、
  `description`/`description_en`。解析层仍是纯函数、无状态，也不感知请求语言。
- **错误**：`i18n.MessageError`（`LazyStructureError` 等继承它）携带
  `message` / `message_en` / `code` / `params`，路由统一组装成 detail，前端按语言取。
- **about**：`public/about.zh.md` 与 `about.en.md` 各一份，英文缺失时回退中文
  （回退时连节标题语言一起回退，保证能正确切段）。
- **切换入口**：页首右列第一行（两态切换器 中 / EN），其下依次为 GitHub 源码入口（官方 mark 图标 +
  「项目源码」/「Source code」，链接仓库、新窗口打开）与累计计数，
  三行行高 32/24/24 与左侧标题三行逐行对齐、整体右对齐。

---

## 三、核心算法

### 3.1 编码检测

```
输入: 文件路径
流程:
  1. 读取文件前 4KB 字节
  2. 调用 chardet.detect() 分析字节序列
  3. 获取编码名称和置信度
  4. 若置信度 < 0.7 且检测结果为非 UTF-8，回退到尝试 UTF-8 解码
  5. 返回 (编码名, 置信度)

特殊情况处理:
  - 纯 ASCII 文本: chardet 可能返回 None → 默认 UTF-8
  - 空文件: 直接返回 UTF-8
  - 指定编码无法解码（如对无 BOM 文件选 UTF-16）: 不抛 500，转换为带原因的
    ValueError，由路由返回 400「无法按 xxx 解码该文件，请切换其他编码后重试」
  - 有 BOM 的 UTF-8 / UTF-16 文件由 chardet 识别为 UTF-8-SIG / UTF-16 / UTF-16LE / UTF-16BE
```

### 3.2 文本统计

```
输入: 文件路径 (后端以检测到的编码读取后统计)
流程:
  1. 按行读取文件
  2. lines = 文件总行数
  3. chars = 所有字符数（含换行符）
  4. 返回 { lines, chars }
```

### 3.3 Hex 分页读取

```
输入: 文件路径, offset, length (默认 256)
流程:
  1. 打开文件，seek 到 offset 位置
  2. 读取 length 个字节 (可能小于 length，即文件末尾)
  3. bytes = 原始字节数组
  4. ascii = 每个字节映射为可打印字符:
       - 32 <= b <= 126 → chr(b)
       - 否则 → '.'
  5. 返回 { offset, bytes, ascii, dump }（dump 由 format_hexdump 统一生成）

Hex 视图 / 节点框 Hex 共用的行格式（唯一实现：bytes_view.format_hexdump）:
  00000000  89 50 4E 47 0D 0A 1A 0A - 00 00 00 0D 49 48 44 52  | .PNG........IHDR
  - 地址列 8 位十六进制（小写），取文件绝对偏移；
  - 每行 16 字节，大写十六进制；第 8、9 字节之间用「 - 」分隔，其余用一个空格；
  - ASCII 列以「|」起、左右各留一个空格，行末不再加闭合的「|」；不可打印字节显示「.」；
  - 末行不足 16 字节时按空位补齐，列宽与对齐不变。
  每页 ROWS_PER_PAGE=16 行, 每行 BYTES_PER_ROW=16 字节, PAGE_SIZE=256 字节
```

### 3.4 哈希计算

```
输入: 文件路径
流程:
  1. 初始化 MD5 和 SHA256 哈希对象
  2. 以 64KB 块大小分块读取文件
  3. 逐块更新两个哈希对象
  4. 返回 { md5: hexdigest, sha256: hexdigest }

性能考虑:
  - MD5 和 SHA256 并行计算，只遍历文件一次
  - 惰性计算: 仅在首次请求 /meta 时计算
```

### 3.5 Markdown 渲染（前端）

Markdown 预览与网站简介共用 `MarkdownBody`（react-markdown + 统一组件映射），
不再维护第二套手写解析器：

```
MarkdownPreview（文件预览） ─┐
                            ├─→ MarkdownBody(content) → react-markdown
SiteIntro（/about.zh.md、/about.en.md 简介）  ─┘
```

### 3.6 JSON 惰性结构（大文件不整篇解析）

```
输入: 文件路径, JSON Pointer（path）, 子项起始序号 offset, 单页数量 limit, 是否取值 value
流程:
  1. mmap 只读映射文件，跳过 BOM 与前导空白；
  2. 按 JSON Pointer 逐层定位：每层用子项游标「先产出名称/值起点，前进时才跳过该值」，
     不匹配的兄弟只做字节跳过，不构造任何 Python 对象；
  3. 对目标容器取一层直接子项：子项只带 名称/索引、类型、值预览（≤200 字符）与字节区间，
     一页默认 100 项、上限 500 项，页满即返回 has_more=true；
  4. 单个子项跳过超过 80ms 探测预算时不再计算其长度（显示为「—」），
     保证「容器尾部是几十 MB 大值」时首屏仍只付出有上限的成本；
  5. value=1 时只对字符串/标量返回完整值（上限 20 万字符），对象/数组返回错误。

前端:
  - 首屏只渲染第一页；点开节点才请求该路径的下一层；
  - 页满时显示「加载更多…」，按 next_offset 追加；
  - 长字符串（json_truncated）点开后才请求完整值，用等宽 pre 换行展示；
  - 缩进按层递增但最多 8 层（每层 12px），列宽用 flex + truncate/break-all，
    深层嵌套与超长值都不产生横向滚动条。
```

---

### 3.7 XML / HTML / CSS 惰性结构

三者共用同一套契约（`path` / `offset` / `limit` / `value`），路径统一为
「从根开始的子项序号」（`/0/2/1`），与 JSON Pointer 的转义规则一致。

```
XML / HTML:
  1. mmap 只读映射，字节级找 '<'，解析起始/结束/注释/CDATA/DOCTYPE/处理指令；
  2. 元素的直接子项 = 属性（名称/值）在前，内容（文本/注释/子元素）在后；
  3. 定位某元素时只需跳过前面的兄弟，命中层不再预先计算区间；
  4. 单个子元素扫描超过 80ms 预算即放弃长度（显示「—」），但保留内容起点，
     仍可继续向下展开，因此超大文档任意层都能点开；
  5. 容错（HTML）：标签名忽略大小写、空元素不参与嵌套、script/style 内部按
     原始文本处理、p/li/td 等可选闭合标签遇同名兄弟或块级元素即隐式闭合、
     EOF 未闭合时内容延伸到文件末尾、多余的闭合标签直接跳过。

CSS:
  1. 逐字节扫描，跳过注释、字符串与括号（url(...) 里的 ';' 不当作分隔符）；
  2. 样式表 → 规则块（选择器）/ @media 等 at-rule → 声明（属性/值）；
  3. 块内声明与嵌套规则按出现顺序混合列出，支持 CSS Nesting（&:hover 等）；
  4. 选择器/属性名把内部换行压成单空格，避免长选择器撑破单行展示。

前端统一由 LazyStructureTree 渲染：
  - 首屏只渲染第一页；点开节点才请求该路径的下一层；
  - 页满时显示「加载更多…」，按 next_offset 追加；
  - 长值（truncated）点开后才请求完整值，用等宽 pre 换行展示；
  - 缩进按层递增但最多 8 层（每层 12px），列宽用 flex + truncate/break-all，
    深层嵌套与超长值都不产生横向滚动条。
```

### 3.8 JPEG / TIFF / PNG / GIF / BMP / PSD / PSB 惰性结构

```
JPEG（adapters/jpeg.py，与 JSON/XML/CSS 同一套 path/offset/limit/value 契约）:
  1. mmap 只读映射 + 逐标记扫描，段表一次只返回一层子项，默认一页 100 项；
  2. 段层级：根 → 段（SOI/APPn/DQT/DHT/SOFn/SOS/COM/DRI/EOI）；
     SOS → Header（段头 payload）+ Data（熵编码数据）；
     DQT → 每张量化表（8-bit 表 65 字节、16-bit 表 129 字节，按真实精度切分）；
     SOF0–SOF15 → 精度 / 高度 / 宽度 / 分量数，以及每个分量的 id、采样 H×V 与
       量化表号（如「分量 1 · 采样 2×2 · 量化表 0」）；
     DHT → 按真实符号表长度切分，每张表给出类别（DC/AC）、表号与码字总数；
     APP0(JFIF) → 版本、密度单位、X/Y 密度（dpi 或 dpcm）与缩略图尺寸字段；
     APP1(EXIF) → TIFF Header / IFD0 / ExifIFD / GPS IFD / Interop IFD …；
  3. 熵编码数据扫描（SOS 到下一个非 RST/填充标记）受单子项预算约束：
     正常文件在该预算内算出长度，超大扫描段则长度未知（显示「—」并标 truncated）；
  4. 容错：段头不足、段长非法、段长超过文件末尾都照常产出节点并标 truncated，
     不抛 IndexError；内容缺少 SOI 时抛 LazyStructureError，路由转成可读 400；
  5. 取值：COM 注释为文本值（预览超 200 字符即标 truncated，value=1 取全文），
     数据节点（Data）只给偏移与大小，字节改由节点框按需读取。

所有格式的数据节点（Data / CRC / 子块 / Tag/Value / 字段 / 条带 / 瓦片）统一：
结构树只下发偏移与大小（描述里给真实总长度，`extra.tree_data` 标注为数据节点），
不再内联 1K hexdump；字节内容由 `/node/hex` 按节点区间分页读取，同一套
bytes_view.format_hexdump 保证地址列与对齐口径与文件级 Hex 完全一致。

TIFF / IFD（adapters/tiff.py，被 APP1 复用，也独立服务 .tif/.tiff）:
  1. 上下文带硬边界 [base, base+length)：IFD 偏移、值偏移都夹在段内，
     指向段外时产出 truncated 节点（或跳过该子项），绝不读到相邻 JPEG 段；
  2. 字节序按头部自动切换：II（小端）/ MM（大端）；魔数 42 为 TIFF 6.0，
     魔数 43 的 BigTIFF（64 位偏移）明确报「暂不支持」，不做 64 位解析；
  3. 层级：TIFF Header → IFD 链（IFD0 / IFD1 … 逐页）→ 条目 → Tag/Value；
     Exif/GPS/Interop 子 IFD 由指针标签（0x8769 / 0x8825 / 0xA005）挂出并可继续
     下钻；循环或重复指针产出 truncated 节点后停止，不会死循环；
  4. IFD 摘要给出尺寸、压缩方式与条带/瓦片数；条目描述带标签名、类型 × 个数、
     值预览（最多 8 个元素 / 200 字符），value=1 按完整值格式取回；
  4.1 条目描述在「标签名 + 类型 × 个数 = 值预览」后追加取值含义（每个条目一个
     字段区间，含义只写在 description，不改值本身）：
     - 枚举标签用 exif_tags.TAG_MEANINGS 查表（Orientation=6 → 顺时针90°、
       Compression=6 → JPEG、ResolutionUnit=2 → 英寸、Flash/MeteringMode 等）；
     - GPS IFD：经纬度 RATIONAL×3 换算成「31°14'12.30" N」（含 0x0003/0x0004 的
       N/S/E/W 参考），海拔带单位与 0x0005 参考，GPS 时间取 RATIONAL×3；
       GPS 专用编号（5/9/10/12/14/16）在 Image/Exif IFD 不做枚举，避免误标；
     - EXIF 日期串（0x0132 / 0x9003 / 0x9004）归一成 ``YYYY-MM-DD HH:MM:SS``；
     - XP*（0x9C9B–0x9C9F）按 UTF-16LE 解码成标题 / 主题 / 作者 / 关键词 / 注释；
     无法识别的取值保留原样，不猜测含义；
  5. 条带 StripOffsets/StripByteCounts、瓦片 TileOffsets/TileByteCounts 按配套
     字节数切成数据节点（Strip 0 / Tile 0 …），节点框按区间分页读 Hex；
     偏移数组很长时随条目子项按 offset/limit 分页；
  6. 容错：IFD 偏移越界、IFD 头截断、值指针越界、非法 Tag 类型、循环指针都只
     产出 truncated 节点或抛 LazyStructureError，不出现原生越界异常；
  7. 前端类型列按「头部 / IFD / 条目 / 数据 / 条带 / 瓦片」中文展示。

PNG（adapters/png.py，与 JPEG 同一套 path/offset/limit/value 契约）:
  1. 先校验 8 字节签名（89 50 4E 47 0D 0A 1A 0A），不符直接抛 LazyStructureError；
  2. 块表逐块产出一层子项：Signature → IHDR → PLTE → … → IEND，每块给出名称、
     长度与字节区间，默认一页 100 项，超出按 offset/limit 分页；
  3. IHDR → 宽度/高度/位深/颜色类型/压缩/滤波/隔行 7 个字段；
     PLTE → 颜色项（#RRGGBB）；
     连续 IDAT 聚合成一个节点（块数与总字节数），展开后逐个列出，再展开到 Data/CRC；
     eXIf 直接接 TIFF 适配器（tiff.context + iter_children）：展开后就是 TIFF Header /
       IFD0 / Exif IFD / GPS IFD，条目与 JPEG APP1 同一套字段与取值含义；
     tRNS / sBIT / bKGD 按 IHDR 的颜色类型拆字段：索引色 tRNS 逐项列出 Alpha
       （并给出对应调色板色 #RRGGBB），灰度/真彩给出透明色（16 位样本），sBIT 给出
       每通道有效位数与色阶数，bKGD 给出建议背景色（索引色顺带查 PLTE）；
     gAMA / cHRM / pHYs 从一行摘要升级为字段节点（伽马值、白点与三原色 x/y、
       X/Y 像素密度与 dpi 换算、密度单位）；
     tEXt/zTXt/iTXt 在描述里给出文本预览，value=1 按块内格式解压取全文；
     tIME/iCCP/sRGB 保留一行摘要加长度，其余块只给长度；
  4. CRC 只做可选校验：数据量超过 256KB 或探测预算耗尽时跳过，校验失败仅写入
     描述（「CRC 错误」），不拒绝解析；
  5. 容错：块头不足、块长超过文件末尾、CRC 缺失都照常产出节点并标 truncated，
     不抛 IndexError；IDAT 块过多超出预算时停止聚合并把长度标为未知。

GIF（adapters/gif.py）:
  1. 文件头必须是 GIF87a / GIF89a，否则抛 LazyStructureError；
  2. 层级：Header → Logical Screen Descriptor → Global Color Table →
     Graphic Control / Comment / Plain Text / Application 扩展 →
     逐块 Image（→ Local Color Table + Image Data）→ Trailer；
  3. Image Data 聚合子块：描述里给出 LZW 最小码长、子块数与总字节数，展开后逐个
     列出子块（长度字节 + 数据）；
  3.1 三段定长结构的位域拆成字段子节点：
     - 逻辑屏幕描述符：宽度、高度、全局调色板（有无 + 色数）、色彩分辨率、
       排列顺序、调色板大小、背景色索引、像素纵横比（比例或「未指定」）；
     - 图像描述符：左边、顶部、宽度、高度、局部调色板（有无 + 色数）、隔行、
       调色板大小，之后才是 Local Color Table 与 Image Data；
     - 图形控制扩展：处置方式、用户输入、透明色标志、延迟（0.01 秒）、透明色索引；
  4. 应用扩展解析标识与校验码（如 NETSCAPE2.0），并从 0x01 子块读出循环次数
     （0 显示「循环 无限」）；注释扩展给出文本预览，value=1 取完整注释；
  5. 容错：LSD/调色板/子块越过文件末尾、缺少结束符时标 truncated 并停止后续解析，
     子块扫描超过单子项预算时长度标为未知。

BMP（adapters/bmp.py，与 PNG/GIF 同一套 path/offset/limit/value 契约）:
  1. 先校验 2 字节签名（BM），不符直接抛 LazyStructureError；文件头 14 字节截断时
     只产出 File Header 一个 truncated 节点；
  2. 层级：File Header（类型/大小/两个保留字段/像素数据偏移）→
     DIB Header（头长度与版本名、宽高、面数、位深、压缩方式、图像大小、
     像素/米分辨率、调色板项数、重要颜色数；V4/V5 补色彩空间、9 个 CIEXYZ 端点
     （红/绿/蓝三原色 X/Y/Z，s15Fixed16）、Gamma、渲染意图、
     ICC 配置文件偏移）→ [Bit Masks]（BI_BITFIELDS / BI_ALPHABITFIELDS 及 V2/V3
     头内掩码，给出十六进制值 + 位移 + 位宽）→ [Color Table]（每项 3 或 4 字节，
     按 B、G、R 还原成 #RRGGBB）→ Pixel Data → [Trailing]；
  3. 位深 1/4/8/16/24/32 都有可读说明（2 色 / 16 色 / 256 色调色板、高彩色、
     真彩色、真彩色 + Alpha），压缩方式在描述里给出 BI_RGB / BI_RLE8 / BI_RLE4 /
     BI_BITFIELDS / BI_JPEG / BI_PNG 等；BI_RGB 额外给出行对齐字节数
     （`((宽 × 位深 + 31) // 32) × 4`）与按宽高推算的总字节数，RLE 只给压缩后长度；
  4. 像素数据只给偏移与大小并打 `tree_data`，内容走节点框按需读 Hex；
     BI_JPEG / BI_PNG 的像素区本身就是完整图片：先按压缩方式校验 SOI / PNG 签名，
     通过才声明 `preview="image"` + `mime`（image/jpeg / image/png），签名不符时
     仍只给 Hex 并在描述里说明，不按内容嗅探；
  5. 容错：DIB 头长度不合理（<12 或 >4096）、DIB 头超出文件末尾、调色板项数超出
     文件剩余空间、bfOffBits 越界、声明大小小于文件大小（多出来的字节归到
     Trailing）都照常产出节点并标 truncated，描述里给出可读原因，不抛 IndexError；
  6. 前端类型列按「BMP / 头部 / DIB 头 / 位掩码 / 调色板 / 像素数据 / 尾部数据 /
     字段 / 颜色」中文展示。

PSD / PSB（adapters/psd.py，PSB 只改长度字段宽度，不复制适配器）:
  1. 先校验 4 字节签名（8BPS），不符直接抛 LazyStructureError；
  2. 层级：File Header（签名/版本/保留区/通道数/高/宽/位深/颜色模式）→
     Color Mode Data（索引色时逐项给出 #RRGGBB，其余给数据节点）→
     Image Resources（逐块 `8BIM` + 2 字节资源 ID，按 ID 给中文说明，
     如 1005 分辨率信息、1018/1036 缩略图、1039/1041 ICC 配置文件、1060 XMP 等；
     已知资源按规范拆字段：1005 → 水平/垂直分辨率与单位，1009 → CMYK 背景色，
     1016 → 版权标志，1019/1049 → 全局光角度，1057 → 版本号 / 合并标记 / 写入器 /
     读取器；1015/1028/1036/1058 缩略图 → 28 字节头字段 + JPEG 数据节点
     （校验 SOI 后声明 `preview="image"`），其余资源只给偏移与大小）→
     Layer and Mask Information → Image Data；
  3. Layer and Mask Information → Layer Info（2 字节图层计数 + 逐图层记录）/
     Global Layer Mask / 附加信息块；图层记录展开出「边界 / 混合模式（含不透明度、
     剪贴标记）/ 各通道压缩方式与数据 / 附加信息（luni、lyid、lsct、TySh 等）」，
     通道数据与附加信息块都只给区间；附加信息块里 luni → UTF-16BE 图层名称、
     lyid → 图层 ID、lsct → 分节类型（打开/闭合文件夹、分节边界），未知键保留字节；
  4. Image Data 按 2 字节压缩方式分流：原始 / ZIP 给一个数据节点，RLE 先给
     「行字节数表」（通道 × 行 × 2 字节，PSB 为 4 字节）再给「扫描行数据」；
  5. 容错：各段长度越界时区间夹到文件末尾并把后续段压到末尾、资源块与图层记录
     不完整、通道数据越界都标 truncated 并停止该层下钻；资源块最多扫 500 个、
     图层记录最多 500 条、附加信息块最多 200 个，避免超大文件首屏被拖死；
  6. PSB（版本 2）与 PSD 共用同一套层级与同一份代码，只在长度字段宽度上分路：
     图层与蒙版段长度、Layer Info 长度、图层 extra data 长度、通道数据长度、
     蒙版与混合范围长度、附加信息块长度按 8 字节读；颜色模式段、图像资源段、
     Global Layer Mask 段长度仍是 4 字节（结构固定、不会超过 4GB）；图像数据里
     RLE 的每行字节数由 2 字节变 4 字节；
  7. 版本差异在文件头 Version 字段里可见：PSD 标「1（PSD）· 上限 30000 px /
     8000 图层」，PSB 标「2（PSB 大文件）· 上限 300000 px / 30000 图层」；
     PSB 的根节点类型为 `psb`（类型列显示 PSB），其余节点与 PSD 一致；
  8. 前端类型列按「PSD / PSB / 头部 / 颜色模式数据 / 图像资源 / 资源 /
     图层与蒙版 / 图层信息 / 图层 / 通道 / 全局蒙版 / 附加信息 / 图像数据」
     中文展示。
```

---

### 3.9 属性区大段字节属性（XMP / ICC / MakerNote）

```
统一入口 meta_detail.build_detail(tag_id, tag_name, raw, make_hint)：
按 tag 700（XMLPacket）/ 34675（InterColorProfile）/ 37500（MakerNote）分发，
返回 {kind, note, nodes}；不处理的 tag 返回 None。
解析失败（含任何异常）返回 None，image_service 侧只把该属性的值保留为原始字节，
不影响其他属性、也不让 /exif 报错。能展开的属性，值列只给字节数（如 1.2 KB）。

XMP（_xmp_detail）:
  1. 复用 structure/adapters/markup_tree.scan_children（严格 XML 扫描，不闭合不抛错），
     一次只展开一层，递归到 MAX_DEPTH；
  2. 元素节点：属性（含 xmlns 命名空间声明）作为子节点排在内容之前，
     rdf:Bag / Seq / Alt 下的 rdf:li 即数组项，文本落成「文本」节点；
  3. <?xpacket ...?> 只是包边界标记（首尾各一条），直接跳过；注释单独成节点，
     开头 BOM 落成的文本节点跳过。

ICC（_icc_detail）:
  1. 至少 132 字节且 36..40 为 'acsp' 才算 ICC，否则降级；
  2. 128 字节头：大小、版本（major.minor.bugfix）、设备类别、色彩空间、PCS、
     创建时间、平台、渲染意图、创建者、illuminant 白点（s15Fixed16 XYZ → 色度 xy）、Profile ID；
  3. Tag 表：132 起的 count × 12 字节（签名 / 偏移 / 长度），逐个 tag 取内容；
  4. 头部字段与 tag 行平铺成同一层（不再有「Tag 列表」包裹节点），前端按两列渲染；
  5. 文本型（text / desc / mluc）出文本，XYZ 出数值 + 色度，curv 出 gamma 或查找表项数，
     para 出参数曲线类型与 gamma，9 个 s15Fixed16（chad）出 3×3 矩阵单行摘要，
     mft1/mft2/mAB/mBA 出通道数与 CLUT 摘要，其他类型出十六进制；
     越界 tag 标「越界」而不是抛错；
  6. 额外给出「媒体白点（wtpt）」与「Gamma」（从 rTRC/gTRC/bTRC/kTRC 推导）。

MakerNote（_maker_note_detail）:
  1. 先按厂商标识判断布局：Nikon（Type 3 内嵌 TIFF 头 / 旧版裸 IFD）、Olympus、
     Panasonic、FUJIFILM（头部偏移）、Sony、Apple、Samsung；
  2. 已知布局按 TIFF IFD 展开（条目数、标签名、类型化值；外部数据偏移按布局基准换算，
     越界只标偏移不猜内容）；
  3. 无厂商标识时：EXIF Make 明确为 Canon 才按裸 IFD 解析并标注「偏移相对原始 TIFF 头」，
     否则只给「厂商猜测 + 说明」，不做结构解析。

体积控制（三类共用）:
  节点数 ≤ 160、深度 ≤ 8、单值 ≤ 1K 字符；超出写进 note（「仅显示前 N 项」）。
  展开内容末尾不再附原始字节节点，原始字节只在解析失败时回到值列（1K 截断）。
```

前端展开（FileProperties.tsx）：

```
1. 有 detail 的属性行：值列只显示字节数，行末右对齐「解析 + 箭头」开关，默认收起；
2. 展开内容压在下一行（colSpan=2 的独立行），不再重复属性名标题；
   XMP / MakerNote 用按层缩进的节点树（默认展开前 3 层），ICC 用两列表格
   （名称列右对齐 / 值列左对齐，gap 固定，跨行对齐）；
3. 第一次展开时把属性区根节点高度锁定为当前高度（openDetails 计数归零时解除），
   展开/收起只在属性区内部滚动，拖拽框高度、预览框位置都不变；
4. 值统一 break-all，长值与十六进制都在原行内换行，不产生横向滚动条。
```

---

### 3.10 ZIP 惰性结构（中央目录为条目来源）

```
ZIP（adapters/zip_tree.py，与其它惰性适配器同一套 path/offset/limit/value 契约）:
  1. 读末尾 EOCD（回退窗口 66 KB = 22 + 65535），得到条目数、中央目录偏移与大小；
  2. 条目来源取中央目录而非本地文件头链：中央目录是权威索引，一次顺序扫描即可拿到
     名称、CRC、压缩方式、压缩/原始大小与本地头偏移，不必解压或猜数据区长度
     （流式写入的 data descriptor 会让本地头长度字段为 0，无法可靠分页）；
  3. 层级：根 → Signature + 中央目录 + 中央目录结束记录；
     中央目录 → 逐条条目（名称、压缩方法、压缩/原始大小、CRC、本地头偏移、DOS 时间、
     目录标记、加密/Zip64 标记），一页默认 100 项，超出按 offset/limit 分页；
     条目 → 本地文件头（展开为版本需求 / 通用标志 / 压缩方法 / 修改时间 / 修改日期 /
     CRC-32 / 压缩大小 / 原始大小 / 名称长度 / 扩展长度 / 文件名等字段 + 扩展字段
     子节点）+ 数据区；文本内容（含解压后文本）不在树里内联展示，
     统一由节点框按需读取（预览 / 解压结构 / Hex），避免同一份数据渲染两次；
  4. Zip64：EOCD 的 16/32 位字段为全 1 时按定位记录 + Zip64 EOCD 读取真实值；
     条目大小/偏移为 0xFFFFFFFF 时读 0x0001 扩展字段，缺失则标「大小/偏移未知」；
  5. 解压上限：单条目压缩数据 > 8 MB 不解压，输出夹在 256 KB（文本值再夹 20 万字符），
     嵌套压缩包式高压缩比元数据不会撑爆内存；
  6. 容错：EOCD 缺失、中央目录偏移/长度越界、条目头截断、条目签名不符、本地头偏移
     越界、本地头签名不符都产出 truncated 节点或可读说明，不抛原生异常；加密条目只
     列结构不给文本；存储条目（方法 0，≤4 KB）在探测预算内校验 CRC，deflate 条目在
     解压预览时校验，不符只写进描述不拒绝解析；
  7. 空压缩包（只有 EOCD）是合法结构：签名 + 0 个条目的中央目录 + 结束记录；
  8. 字段级解析：本地头按 30 字节定长头拆字段并把通用标志位译成人话（加密 /
     数据描述符 / UTF-8 文件名）；扩展字段按标签解析——0x5455 扩展时间戳
     （Unix 时间转 UTC 文本）、0x7875 Unix UID/GID、0x7075 Unicode 路径、
     0x9901 AES 头（强度 → AES-128/192/256、真实压缩方法），Zip64(0x0001) 与
     未知标签保留字节节点；EOCD 拆成磁盘号 / 本盘条目数 / 总条目数 / 目录大小 /
     目录偏移 / 注释长度 / 注释字段（注释按 UTF-8 解码，解码失败用替换字符）。
```

### 3.11 EPUB 惰性结构（容器层复用 ZIP，叠加书籍语义）

```
EPUB（adapters/epub.py）:
  1. 文件头签名与容器解析全部复用 zip_tree：EOCD、中央目录、条目分页、条目数据
     节点、按需解压与体积上限口径、Zip64/加密/越界/CRC/损坏目录的容错完全一致；
  2. 层级：根 → Signature + mimetype + 中央目录 + 书籍结构 + 中央目录结束记录；
  3. mimetype 校验：读出内容比对 application/epub+zip，并检查「是否首个条目」「是否存储」，
     结论写进节点描述（不符合规范只提示，不拒绝解析）；
  4. 书籍结构（按需展开）：条目索引（≤2 万条、独立 1.2 秒预算）→
     META-INF/container.xml（rootfile → OPF 路径）→ OPF 的 metadata（title/creator/
     language/identifier/meta…）、manifest（id → href/media-type/properties）、
     spine（itemref 阅读顺序 + toc 引用）、guide（reference）→ 导航文档章节树；
  5. 导航优先 spine 的 toc（toc.ncx 的 navMap 嵌套 navPoint），其次 manifest 里
     properties 含 nav 的 XHTML（<nav epub:type="toc"> 的 <ol>/<li> 嵌套），
     href 按 OPF 目录解析并去掉锚点、解百分号编码；
  6. 体积上限：单个 XML 解压 ≤512 KB（超出不给语义层）、元数据 ≤120 项、
     manifest ≤300 项、spine ≤500 项、guide ≤60 项、目录 ≤300 项且嵌套 ≤4 层，
     超出部分在描述里标注截断；
  7. 容错：container.xml 缺失/非法、OPF 不在包内/非法、导航文档缺失都降级为可读说明
     节点；语义层任何异常都被兜住，容器层结构仍然可用；文件不是 ZIP 时抛
     LazyStructureError，路由转成 400；
  8. 资源引用节点（rootfile / manifest item / spine itemref / guide reference / 目录章节）
     在能解析到包内条目时直接接到该条目的数据区（带 extra.tree_data），点击即可在节点框
     里预览内嵌 xhtml / 图片并查看解压结构；带子章节的容器节点只保留容器语义；href 按
     各自文档所在目录解析，解析不到时保持原来的语义节点；
  9. 前端类型列按「EPUB / 容器 / OPF 引用 / 元数据 / 清单 / 阅读顺序 / 指南 / 目录 /
     章节 / 资源 / 顺序项 / 指南项 / ZIP / 中央目录 / 记录 / 目录 / 本地文件头」中文展示。
```

### 3.12 数据节点框（按节点取 Hex / 预览 / 解压结构）

```
背景：结构树里「本地文件头 + 数据」是一对。文件头照旧是结构化节点，数据节点不再
在树里内联 hexdump（EPUB 内嵌 jpg/xhtml 最典型），改为只给偏移与大小，点击后
在结构框下方打开独立的「节点框」，规则对所有支持结构解析的格式一致生效。

后端（app/structure/node_view.py）：
  1. 定位：复用同一 paged_builder，按 path 取到目标节点，读 extra.tree_data
     （含条目名、加密标记与解压参数 method/start/end/crc/declared）；不是数据节点
     直接给可读 400；
  2. `/node`：返回字节区间与能力。压缩条目在嗅探预算内（压缩输入前 64 KB、
     解压输出前 8 KB）判断预览类型与结构格式，不整包解压；加密条目只保留 Hex；
  3. `/node/hex`：offset 相对节点起点，单页 256 字节（16 行）；读取夹在
     [node.offset, node.offset+node.length) 内，地址列取文件绝对偏移并按 16 字节
     对齐，与文件级 Hex 完全同源；
  4. `/node/preview`：**只有节点/条目显式声明类型时才提供预览**（`tree_data.preview` +
     `mime`），不再按字节内容嗅探「像不像文本」：
     - 声明来自条目名与资源用途：ZIP/EPUB 条目按扩展名声明文本/HTML/图片（`.txt`/
       `.xml`/`.json`/`.css`/`.xhtml` 等，EPUB 的 `mimetype` 按规范文本处理），
       EPUB 章节 xhtml 归 HTML；PDF 流按用途命名（`content.txt` / `metadata.xml` /
       `image.jpg`）；JPEG APP1 XMP、PSD 资源 0x0424 XMP、TIFF tag 700 XMP 声明文本；
     - 量化表、扫描数据、条带、瓦片、块、子块、图层通道等**没有声明类型的字节节点
       只有 Hex**（以及确实适用的解压结构），不会再出现预览 Tab；
     - 图片预览仍按真实图片类型提供：条目声明 image 时用其 mime，另有明确图片签名
       （JPEG/PNG/GIF/BMP/WebP）的内嵌图按签名兜底；
     图片按 image/* 原样返回，上限 8 MB；文本/HTML 上限 256 KB，超出截断并在 note
     里提示「仅显示前 256 KB」；
     HTML（.html/.xhtml/.svg，含 nav.xhtml 与章节 xhtml）先按书籍预览同一套白名单净化
     （脚本/样式/表单/事件属性丢弃，`<a>` 降级为 `<span>`），再把 `<img>` 的相对地址以
     当前条目所在目录为基准、用与书籍预览相同的 `epub._resolve_href` 解析（百分号解码、
     去查询串与锚点、`./` 与 `..` 折叠、`/` 视为包根，任何结果都不会落到包外）；
     解析到包内图片时输出 `data-node-path`，由前端换成 `/node/resource` 直链；
     缺失、非图片、超过 8 MB、http(s) 外链与 `data:` 一律换成
     `<span data-node-missing>` 可读占位（如「资源不存在：images/x.jpg」），不发外部请求；
     普通字节节点（JPEG 段数据、DQT 表、TIFF 值区、PNG 块 …）一律只读
     `[node.offset, node.offset + min(node.length, 上限))`，`node.length` 是硬边界；
     包内图片由 `/node/resource` 按需解压提供：只服务图片扩展名、单图上限 8 MB、
     `Cache-Control: private, max-age=600`，路径同样解析到包内条目，外链直接拒绝；
  5. `/node/structure`：压缩条目数据、可解码的 PDF 流与 CDR `cmpr` 压缩列表可用。
     解压输出上限 4 MB（声明大小超限直接拒绝，不先解压），格式按条目名匹配注册表，
     未知扩展名按 XML 内容兜底；CDR `cmpr` 不套用文件格式适配器，而是解压出
     CDR 记录流后按记录惰性展开；解压结果落到 .tmp 临时文件后用现有适配器解析，
     用完即删；path/inner/offset/limit/value 契约与 /structure 一致，异常一律降级为
     可读 400（加密、损坏、超出预算、格式不支持、签名不符）；
  6. 预算常量：预览图片 8 MB、预览文本 256 KB、解压结构 4 MB、解压输入沿用
     zip_tree 的 8 MB；所有读取都夹在节点区间内，不越界、不整包解压；
  7. 书籍结构里的文档节点在能解析到包内条目时一律接到该条目的数据区（带
     extra.tree_data）：container.xml 自身、OPF（rootfile）、清单 item、阅读顺序
     itemref、指南 reference、目录文档自身（toc.ncx / nav.xhtml）与目录章节，因此
     这些「xml / html 节点」都能打开节点框；聚合分区（书籍结构 / 元数据 / 清单 /
     阅读顺序 / 指南）保持容器语义。有子项的文档节点（container.xml 的 OPF 引用、
     目录的章节树）同时保留子项，数据绑定不影响就地展开。文档节点的预览类型同样
     取自条目名（xhtml → HTML、xml/opf/ncx → 文本），不做内容嗅探；
  8. 解压结构的偏移地址：返回前把解压内容里的相对偏移统一换算成「节点数据在文件中的
     起始偏移 + 相对偏移」的参照地址（展示为 8 位小写十六进制，与 Hex 地址列同口径）。
     deflate 条目与 CDR `cmpr` 列表解压后的字节在文件里并不连续，这个地址只用于和
     Hex 的基准对齐展示，界面不提供跳转；stored 条目的地址就是字节的真实位置。
  9. 结构树不内联文本：ZIP/EPUB 条目只给「本地文件头 + 数据」两个子节点，原先只为
     树内展示准备的「解压文本」节点（连同列条目时的解压调用、200 字符预览与
     value=1 全文）整体删除，文本/HTML/XML 内容一律通过节点框的预览、解压结构与
     Hex 查看；节点框接口仍按条目解压参数读取同样内容，行为不变。

前端（MainPage + StructureView + NodeViewPanel）：
  1. 数据节点行显示偏移与大小、可点击（行高亮）；点击在结构框下方插入节点框。
     结构框保持原高度不变：节点框由 MainPage 挂在固定内容框之后（不在同一内容区里
     分高度），页面按需向下生长，结构框与结构树滚动位置都不受影响；
  2. 节点框高度与结构框一致，即内容区高度（行高 × 16 + 工具栏，与内容框 Hex Tab
     同一推导方式）；宽度也一致，不出现横向挤压或横向滚动；
  3. Tab 从左到右：预览 → 解压结构 → Hex，默认选中第一个可用 Tab（无预览能力时
     自动退到解压结构 / Hex）；内容区绝对定位叠放，已访问 Tab 保持挂载，切 Tab 与
     翻页都不改变节点框高度、也不移动页面其他区域；非结构标签下节点框 hidden 不占位；
  4. HTML 预览用空 sandbox 的 iframe（禁脚本、禁同源）：前端用 DOMParser 把
     `data-node-path` 换成 `/node/resource` 的绝对直链，并注入基础排版样式（图片
     `max-width:100%`、长串可断行）；缺失/超限/外链在后端已是占位文本，iframe 内不会
     出现浏览器默认断链图标，也不会因图片或占位文本产生横向滚动；文本用等宽 pre；
     截断提示放在内容区顶部；
  5. Hex 每页 256 字节（16 行），节点起点未对齐时首行留空位（16 或 17 行），在节点框
     高度内完整显示、不产生内部纵向滚动；
  6. 再次点击同一节点或点关闭按钮即收起，任何时刻最多一个节点框；换文件自动收起；
  7. 数据节点与子项分开操作：点行开节点框，点箭头就地展开子项（container.xml /
     目录这类文档节点两者都有）；结构树里只显示语义行与偏移/大小，节点框的内容
     按需从 /node 系列接口取，不在同一处重复渲染同一份数据；
  8. 端到端断言（frontend/e2e/node-box.mjs）：EPUB 内嵌 jpg / xhtml / 目录章节、
     container.xml / OPF（rootfile）/ 清单 nav.xhtml / 指南 reference / 目录文档的
     Tab 与默认预览、结构框不缩水且节点框同高、切 Tab 与翻页不位移、无横向滚动、
     开节点框不改变结构树行数（不重复渲染）、ZIP 文本条目与 EPUB 条目不再内联
     「解压文本」且内容只在节点框预览里出现、PNG/JPEG 数据节点不亮出预览与解压结构、
     展开收起不叠加、解压结构地址与 Hex 基准一致（首行 = 节点起点，子节点 =
     基准 + 相对偏移）；章节 xhtml 内放入同级目录图片、`../` 上级图片、URL 编码与
     中文+空格文件名图片、故意缺失图片与外链图片，逐个断言「显示 / 占位」、iframe 内
     与页面均无横向滚动；nav.xhtml 的相对图片同样按条目目录解析显示、相对链接按
     净化策略降级为纯文本（不产生跳转）。
```

### 3.13 EPUB 书籍预览（按阅读顺序分页阅读）

```
背景：EPUB 的结构 Tab 只回答「这本书由哪些部分组成」，阅读层面还需要按 OPF 的
阅读顺序把各章 xhtml 串起来看。预览 Tab 复用结构层的解析与 ZIP 读取口径，只新增
「章节内容 → 安全 HTML」与「整页分页」两件事。

后端（app/structure/epub_book.py）：
  1. 识别：`registry.match_path` 在只认出 ZIP 时补一道 OCF 嗅探（container.xml 或
     mimetype 声明），真实电子书不会被误判成普通压缩包；确认是 EPUB 后再按
     container.xml → OPF → spine 逐项解析（`linear="no"` 的辅助章节跳过），href 按
     OPF 目录解析；单次最多 500 章，超出在 note 里标注；
  2. 章节标题：优先导航文档（toc.ncx 的 navMap / nav.xhtml 的 <nav epub:type="toc">，
     复用结构层的目录节点解析并展平成一层的「包内路径 → 标题」表），其次章节自身的
     <title>，都没有时用「第 N 章」；
  3. 单章读取：沿用 zip_tree.entry_text 的按需解压，单章解压上限 1 MB；声明大小已超限
     时不解压，直接给「超过单章预览上限」的可读说明；
  4. 净化（_Sanitizer）：ElementTree 解析后按白名单重建 HTML——只保留排版类标签
     （段落/标题/列表/表格/图片/内联 SVG 等），整棵丢弃 script/style/link/iframe/
     object/form/video 等；属性只保留语义与尺寸（alt/title/colspan/rowspan/width/
     height…），丢弃 style、id 与全部 on* 事件属性；书内 class 一律不写回页面
     （不执行书目样式），但会在净化时按下面的规则换成语义标签，层级交给前端
     `.epub-flow` 站内样式（见下文第 8 条）；href 一律不保留，<a> 降级为 <span>；
     属性值里出现 javascript:/vbscript:/url(/data:text/html 的整项丢弃。输入里同时注入
     数字实体替换（&nbsp; 等由外部 DTD 声明的实体），避免 EPUB2 正文解析失败；
  4a. class → 标题级别（PDF / 排版软件转出的书常没有 h1~h6，层级只写在 class 上）：
     只对「内容全是行内元素」的 p / div 生效，命中即换成站内的 h2~h5（不会输出书内
     class，也不产生任何样式）。判级优先用书自身的字号：解析包内样式表与章节 <style>
     里的 `.类名 { font-size: N }`（归一化成相对正文的倍数，单表 ≤256 KB、最多 16 个），
     仅对 title/subtitle/head/contents/chapter/part/bt/note/tz 这类标题语义类名按字号
     分档——≥1.6em → h2、≥1.35em → h3、≥1.15em → h4、≥1.02em → h5；样式表明确写了
     小字号（如 0.85em 的注释类）就不再按类名猜。没有字号信息时退回类名规则：
     chapter/part/contents-title → h2、hN → hN、titleN/headN → 1+N（夹在 2~4）、
     subtitle* → h4、contentsN → h3、bt/note/tip/caution → h4。类名命中图注集合
     （tz/tz1/tz2/caption/figcaption/pic-caption/note1）的块不升标题，改为站内的
     `p.epub-caption`；整段只有加粗文字且 ≤40 字的短段落（内嵌小标题）升 h4，
     「粗体前缀 + 正文」保持段落；
  5. 资源路径：<img src> / SVG <image xlink:href> 按「章节所在目录 + 相对路径」解析成
     包内条目名（与结构层的 href 解析同一套 _resolve_href，含 .. 与百分号解码），写成
     data-epub-path；解析不到（外链、缺失）改成 data-epub-missing 的可读占位；
  6. 体积：单章输出 HTML 上限 1 MB（超出按标签边界截断并标 truncated）、图片资源沿用
     节点预览的 8 MB、压缩输入沿用 zip_tree 的 8 MB；spine 声明解压总量 >64 MB 时只在
     目录 note 里提示「按需读取当前章节」——预览本身从不整书解压，每次请求只解一章；
  7. 资源接口：只服务图片后缀（jpg/png/gif/bmp/webp/svg），按包内路径定位条目、按需
     解压并直接返回字节，Cache-Control: private,max-age=600；非图片、加密、超限、缺失
     都给可读 400；
  8. 容错：非 ZIP、缺 container.xml / OPF / spine、章节不在包内、加密章节、章节 xhtml
     非法（按纯文本兜底并提示）、章节为空，都降级为可读说明，不抛原生异常；路由对非
     EPUB 文件先按注册表拦截，给出「XX 不是 EPUB，无法按书籍预览」。

前端（MainPage + EpubPreview）：
  1. 标签栏：EPUB 出现「预览 + 结构 + Hex」，预览置首并默认选中（与 Markdown 的预览
     一致）；其余格式的 tab 推导不变；
  2. 版心：内容框尺寸沿用现有推导（高度 = Hex 行高 × 16 + 翻页栏，宽度 = 预览卡片内宽，
     随视口变化），预览卡片与结构框、Hex 框同高；页宽/页高一律取内容框实测的
     clientWidth / clientHeight，不写死任何尺寸；
  3. 分页：正文排进一个「列宽 = 页宽、容器高 = 页高」的多列容器（column-fill: auto，
     容器宽度留足 2048 个列位，浏览器只创建正文用到的列），断列即分页——列数就是页数；
     段落、标题、列表项、图片、表格行全部 break-inside: avoid，作为不可分割单元整块
     留在同一页，绝不跨页劈开；放不下的整块自然挪到下一页，图片与相邻文字的间距随之
     留白，不出现半行、半张图；标题再加 break-after: avoid，避免标题落在页脚；
  4. 降级：单块本身高过一页时由浏览器按行/按块续排——超长段落按行跨页（行盒完整、
     不切字），超大图用 max-height: calc(页高 - 1.5rem) 等比缩到一页内（max-width:
     100% 同时生效，保持原始宽高比），因此不会出现整块被裁掉或空白页；
  5. 页数：正文占用列数 = ceil(正文实际右边界 / 页宽)，用每个元素的 clientRects 求最大
     右边界（多列下元素可能被拆成多个列片段，范围盒会跨整本书，不能用）；ResizeObserver
     跟着内容框尺寸重算（rAF 合并连续变化），图片 load/error 结算与 document.fonts.ready
     之后再标定一次，避免按未加载完的排版算少页；内容框 overflow: hidden，一页一屏；
  6. 翻页：滚轮复用 lib/wheel-paging.ts（一次连续手势只翻一页）；本章末页继续翻 → 加载
     下一章并从它的第一页开始；本章第一页再往上翻 → 加载上一章并停到它的末页（末页
     目标等页数实测后再落位）；首页/末页按章节表两端定位，翻页栏与 Hex Tab 同一套结构
     （首页/上一页/下一页/末页 + 居中页码指示），首末页对应按钮禁用；翻页只是把多列
     容器整体 translateX(-页码 × 页宽)；
  7. 布局稳定：加载态与内容态共用同一张固定高度卡片，翻页只改变正文位移、换章只替换
     列内容，不改变卡片高度、不移动页面其他区域（沿用 scrollbar-gutter 约定，无横向抖动）；
  8. 排版：书内 `<style>` / `style` 属性一律不执行、不写回页面，层级与字号完全由站内
     `.epub-flow` 作用域样式接管——h1 1.5rem / h2 1.3rem / h3 1.15rem / h4 1.05rem /
     h5 1rem 逐级递减且字重 600，p 段距 0.75em、行高 1.75；strong/b 600、em/i 斜体、
     u/s 下划线/删除线、sub/sup、q、abbr；ul/ol 缩进 1.5em 与 disc/decimal（嵌套换
     circle/square）、li 间距；blockquote 左竖线 3px + 弱化文字色；pre/code 等宽字体 +
     底色 + 圆角边框；table 边框 + 表头底色 + 单元格内边距 + caption；figure/figcaption
     居中弱化图注，`.epub-caption` 0.85em 居中弱化；hr；图片最大宽度 100% 且水平居中。
     字体族沿用站点正文字体，只有 code/pre 用系统等宽，避免书目自带字体造成跳变；
  9. 沙箱：注入的是后端白名单净化后的 HTML，脚本、样式、事件属性、链接都已在服务端
     剥离，前端不再执行书籍自带脚本，也不提供跳转；
 10. 端到端断言（frontend/e2e/epub-preview.mjs）：真实多章 EPUB（大图 + 多图 + 长段落 +
     连续段落 + 多级标题 + 粗斜体强调 + 有序/无序列表 + 引用 + 代码块 + 表格 + 图注 +
     ncx + nav.xhtml）上验证 Tab 顺序与默认选中、首屏分页、图片出图、无内部/横向滚动、
     预览与结构卡片同高、下一页/上一页整页位移、滚轮一次一页且同手势不连翻、跨章续页与
     回退到上一章末页、首页/末页与首末页禁用、切 Tab 页面不位移；排版断言读取计算样式：
     h1 24 > h2 20.8 > h3 18.4 > h4 16.8 > 正文 14、标题字重 600、strong/b 600 > 400、
     em/i italic、u/s 下划线/删除线、ul=disc、ol=decimal 且缩进 21px、引用左竖线 3px 且
     文字色弱化、pre/code 等宽 + 底色、th/td 边框 1px、图注居中 11.9px、图片 max-width
     100%，并断言 strong/em/b/i/u/s/code/table/figure/blockquote 都还在 DOM 里（语义未
     被降级），同时验证无 h1~h6 的书：fixture 里 `<p class="title1">` 升成 h2、整段加粗的
     短段落升成 h4、`<p class="tz">` 换成 p.epub-caption（字号小于正文且居中）；在
     1440×1000 / 1024×820 / 760×720 三种视口下逐页体检：每个段落/标题/
     列表项/图片的 clientRects 只有一段（超长段落除外）、行盒不跨列也不超页高、每列都有
     内容（无空白页）、大图缩进一页且保持 3:4、页宽变小时页数增加，同时逐页截图存到
     `.tmp/shots/epub-pages/<视口>/` 与排版样张 `epub-typography-1/2.png` 供人工复核
     （临时产物，不进版本库）。
```

### 3.14 PDF 惰性结构（手写容错解析，对象/页面树按需展开）

```
PDF（adapters/pdf.py，与 EPUB/ZIP 共用 path/offset/limit/value 契约与 80ms 预算）:
  1. 识别：文件头前 1024 字节内出现 %PDF（规范允许少量前导字节）；扩展名 .pdf 但
     内容不是 %PDF 时，路由由签名校验直接关掉结构能力与书籍预览，不进入解析；
  2. 交叉引用表：从文件尾 4 KB 内找 startxref → 经典 xref 表（按子节读表项）或
     xref 流（/W 位宽 + /Index 分段，Flate 解压）→ 沿 /Prev 链向上合并（≤32 层，
     偏移环检测）；xref 缺失/损坏/偏移越界时降级为可读说明，并按 `N G obj` 正则
     扫描对象头兜底（≤2 万对象 / 独立 1.2 秒预算），后出现的定义覆盖先前的；
  3. 根层固定顺序：Signature / 交叉引用表 / Trailer / 对象 / 对象流 / 页面树 /
     加密 / 文件尾，每层只返回直接子项，一页默认 100 项，超出按 offset/limit 分页；
  4. 对象：按对象号排序，值是字典就展开为字段（间接引用可继续跳到被引用对象）、
     数组就逐项展开；图像 XObject（/Subtype /Image）的关键项在值后补含义——
     /Width、/Height 带 px，/BitsPerComponent 带「位」，/ColorSpace 译成
     RGB 三通道 / 灰度 / CMYK 四通道 / 索引色，/Decode 全反相时标「反相（1 → 0）」，
     /Interpolate true 标「启用插值」，值本身保持原样；流对象额外给「流数据」数据节点，只保留文件偏移与大小，
     打 tree_data（`{name, encrypted, pdf_stream:{start,end,filters,decode,mime,declared}}`），
     内容由节点框按需读取（预览 / 解压结构 / Hex），树里不内联 hexdump 也不整段解压；
     流名按 /Subtype、/Type 与过滤器推断（image.jpg / metadata.xml / objstm.bin /
     xref.bin / content.txt），供节点框判断预览与结构格式；
  5. 对象流：按 xref 的 type-2 条目收集 /ObjStm，解压（≤2 MB、≤5000 个内部对象）后
     按 /N 与 /First 的头部索引列出内部对象；压缩对象在页面树等引用处同样可解析
     （按对象流缓存解压结果，单次请求内只解一次）；
  6. 页面树：/Root → /Pages → /Kids 递归（深度 ≤32、页数 ≤5000、单层 ≤2000），
     页面继承父节点的 MediaBox 并给出 pt 尺寸；页数优先取 /Pages /Count，缺失时才
     遍历（受页数上限约束）；页面描述里带 /Rotate 角度，90°/270° 时同时给出
     「旋转后 宽 × 高 pt」；
  6.1 Trailer 的 /Info 字段不再只是一条引用：展开后按本地化字段名列出 Title / Author /
     Subject / Keywords / Creator / Producer / CreationDate / ModDate（值按 PDF
     文本串解码，UTF-16BE/LE、UTF-8、Latin-1 依次尝试），日期串
     ``D:YYYYMMDDHHmmSS+08'00'`` 归一成 ``YYYY-MM-DD HH:MM:SS +08:00``
     （Z 结尾标 UTC，缺段按实际存在部分输出），字段名不认识时保留原键；
  7. 体积与预算：字典 ≤200 字段、数组 ≤500 项、xref ≤2 万条、扫描 ≤1.2 秒、
     对象流解压 ≤2 MB、流解码输入 ≤8 MB；首屏只解析根层（页数取 /Count），
     不遍历全部对象，大文件（5000+ 对象）首屏仍在秒级内；
  8. 容错：截断、xref 缺失/损坏/越界、/Prev 成环、对象头无效、流过滤器不支持、
     加密（只展示对象与加密字典，流一律标 encrypted 且不解码）、非 PDF / 空文件都
     降级为 truncated 节点或可读说明；非 PDF 与空文件抛 PdfStructureError
     （继承 LazyStructureError），路由转 400；
  9. 数据节点：node_view 新增 pdf_stream 分支——Flate 流按需解压、图片过滤器
     （DCTDecode / JPXDecode）按原始字节直出；可解码流按名字/内容嗅探给预览与
     解压结构（XMP 元数据按 XML 解析，内容流按文本，加密/不支持过滤器给可读说明）；
     ZIP 条目的既有路径完全不变。
```

### 3.15 PDF 书籍预览（按页渲染，逐页翻页）

```
背景：PDF 的结构 Tab 回答「由哪些对象与页面组成」，阅读层面需要按页查看。
预览不复用 EPUB 的 HTML 分页（PDF 页面是排版好的页面），改用 PDFium 渲染成图片，
只新增「按页取图」一件事，翻页栏、滚轮与布局约定全部沿用现有实现。

后端（app/structure/pdf_book.py + 路由）:
  1. `/pdf`：书名取本地容错解析的 trailer /Info /Title（UTF-16BE/LE、UTF-8、
     Latin-1 依次尝试），没有时退回 PDFium 元数据；页数取 PDFium；加密标记取
     trailer /Encrypt；加密或损坏时给可读 400，不把原生异常透出；
  2. `/pdf/page?index=&width=`：页宽夹在 120–1600 px（默认 800），按原页宽等比
     缩放渲染，输出 PNG；只渲染当前页，不整本转换、不落盘缓存；
  3. PDFium 不是线程安全的，所有打开/渲染/关闭在进程内串行化；Windows 下删除
     临时文件前必须先 close 文档与页面，资源在 finally 里释放；
  4. 非 PDF（注册表判定不是 pdf）、页码越界、页面尺寸异常、渲染组件缺失都降级为
     可读 400，前端在预览卡片里原样展示原因。

前端（MainPage + PdfPreview）:
  1. 标签栏：PDF 出现「预览 + 结构 + Hex」，预览置首并默认选中（与 EPUB 同一规则）；
  2. 版心：内容框尺寸沿用现有推导，预览卡片与结构框、Hex 框同高；页宽取内容框
     实测 clientWidth × 设备像素比（夹在 320–1600），页高由图片等比 contain 决定；
  3. 翻页：滚轮复用 lib/wheel-paging.ts（一次连续手势只翻一页），翻页栏为
     首页/上一页/下一页/末页 + 居中「第 x / y 页 + 书名 + 提示」，首末页对应按钮禁用；
     相邻页预取（-1/+1）避免翻页闪白；内容框 overflow: hidden，一页一屏，无内部
     滚动条与横向滚动；
  4. 布局稳定：加载态、错误态与内容态共用同一张固定高度卡片，翻页只替换图片、
     切 Tab 只隐藏/显示，不改变卡片高度、不移动页脚与页面其他区域；
  5. 端到端断言（frontend/e2e/pdf-preview.mjs）：真实 3 页 PDF 上验证 Tab 顺序与
     默认选中、首屏页码、页面图片按内容框实测尺寸等比展示且不出框、预览与结构卡片
     同高、下一页/上一页不位移页脚与卡片、滚轮一次一页且同手势不连翻、首页/末页与
     首末页禁用、结构树根层 8 个节点并逐层展开页面树到 MediaBox、切 Tab 与切回
     预览均无横向滚动。
```

---

### 3.16 CDR（CorelDRAW）惰性结构（RIFF 容器 + cmpr 压缩列表）

```
CDR（adapters/cdr.py，与其它惰性适配器同一套 path/offset/limit/value 契约）：
  1. RIFF 容器：RIFF + 声明长度 + 表单类型（CDR9 / CDRB / CDRE …；X6 起改为 ZIP，
     由注册表按压缩包识别，不在本适配器范围）；偏移 12 起逐条记录（4 字节标识 +
     小端长度 + 数据），记录间 0 字节对齐按 libcdr 跳过；
  2. 层级：根 → File Header（签名 / 声明长度 / 表单类型与版本）+ 顶层记录；
     LIST → 列表类型说明 + 内部记录（惰性展开，单层 ≤ 2000 条、深度 ≤ 24）；
     版本块 vrsn（2 字节，主版本 × 100 + 次版本）与 fver（16 字节，第 14/15 字节）；
  3. 其余记录（doc / page / obj / bmp / fill / outl / stlt …）给中文含义，
     作为数据节点只保留偏移与大小，内容由节点框按需读 Hex；
  3.1 按 libcdr CDRParser 核实后可确定布局的记录拆成字段：
     - ppdt 是「封套点」而不是页面尺寸：u16 点数 + 4 字节保留 + 每点两个坐标
       （v<600 为 s16 ÷1000，v≥600 为 s32 ÷254000，单位英寸）+ 每点 u32 结点；
       字段给「点 i X / 点 i Y / 结点 i」（各前 8 个），描述里写明精度与截断；
     - font（字体定义）：u16 字体 ID；v≥500 再读 u16 字符集编码并跳过 14 字节；
       名称在 v≥1200 按 UTF-16LE、之前按单字节读到 0 为止，字段为
       「字体 ID / 字符集编码 / 名称」；
     - txsm（文本内容）的帧结构随版本变化（libcdr 分 5 / 6 / 16 三套解析），
       不做猜测，保留 Hex 并在描述里说明未解析的原因；
     其余记录（含 ppdt 的数据不足、font 的名称截断）退回只给偏移与大小的字节节点；
  4. cmpr 压缩列表（以 libcdr CDRParser 的实现为准，CDR 5–15 同一套结构，不按
     版本分叉；旧版本样本里通常不出现该列表）：
     - 列表内容依次是 4 字节压缩长度、12 字节保留、CPng 四字符、u16 1、u16 4；
     - 随后是一条带 zlib 头的 zlib 流（不是裸 deflate），压缩的是 CDR 记录块；
     - 列表剩余字节是第二条 zlib 流，解压后为 u32 块长度表；压缩记录里的长度字段
       是该表下标，实际长度取表项（下标越界时按 libcdr 退回原值并夹到剩余字节）；
     - 头不符（不是 CPng/1/4）、块声明长度越界、zlib 损坏都只在结构树描述里给出
       可读原因，不抛原生异常；
  5. 节点框：cmpr 节点仍是数据节点（`tree_data.cmpr`），Hex 显示压缩后的字节；
     「解压结构」按需解压记录流与长度表，再用同一套记录扫描逻辑惰性展开（内部
     LIST 仍可继续下钻），解压内容偏移按「节点起点 + 相对偏移」换算参照地址，
     与 Hex 基准一致（不提供跳转）；
  6. 解压炸弹防护（按块声明长度 + 实际解压量双重限制）：
     - 声明侧：cmprsize 必须落在 LIST 块内，越界直接降级；输入另限 8 MB；
     - 单条流：记录流 4 MB、块长度表 1 MB、表项 ≤ 10 万；
     - 总计：一次解码（记录流 + 长度表）共享 4 MB 上限；
     - 超限或损坏时返回只含「压缩列表 + 原因」的说明节点（truncated），
       节点框照常打开，不报 500、不抛原生异常；
  7. 前端类型列沿用「CDR / 头部 / 块 / 字段」等中文标签；本次未改前端。
```

### 3.17 CR2 / CRW（佳能 RAW）惰性结构

```
CR2（adapters/cr2.py，TIFF 适配器的扩展，同一套 path/offset/limit/value 契约）:
  1. 复用 tiff.context 校验字节序与魔数 42，再要求偏移 8 处为 CR + 主/次版本
     （CR2 2.0），偏移 12 处读出 CR2 私有 IFD（RAW 数据）的绝对偏移；
  2. 根层：CR2 Header（小端/大端、CR2 版本、IFD0 与 RAW IFD 位置）→
     TIFF IFD 链（IFD0 / IFD1 …，含 Exif/GPS/Interop 子 IFD）→ CR2 私有 IFD；
  3. IFD 链与条目、Tag/Value、条带/瓦片全部复用 tiff.iter_ifd_nodes /
     tiff.iter_entries，CR2 只在摘要层补信息：RAW IFD 改名为「CR2 私有 IFD」，
     描述里给出 RAW 条带字节总量与内嵌 JPEG 原图；其余 IFD 带内嵌 JPEG 缩略图
     （0x0201/0x0202）时补长度说明，图像尺寸由 IFD 摘要给出；
  4. RAW IFD 不在主链上时单独补一个「CR2 私有 IFD」节点，仍可逐层展开条目；
     偏移 0x0 / 越界 / 头截断都只给可读说明或 truncated 节点；
  5. 注册表：仅当扩展名 `.cr2` 且内容检测为 TIFF / Canon CR2 时按 CR2 解析，
     `.tif/.tiff` 仍按 TIFF；扩展名与内容不符时签名校验关闭结构能力，回退 Hex。

CRW（adapters/crw.py，CIFF 容器）:
  1. 文件头 26 字节：`II` + 头长度 u32（26）+ `HEAPCCDR`（`HEAPJPGM` 视为
     CIFF 的 JPEG 变体）；头长度不合理或签名不符抛 LazyStructureError；
  2. 堆区末尾 4 字节给出根目录偏移（相对堆起点），目录为 2 字节条目数 +
     每条 10 字节（标签 u16 / 长度 u32 / 偏移 u32，偏移相对堆起点）；
  3. 标签位：0x8000 损坏条目、0x4000 值内联在目录条目里、类型位 0x28/0x30
     且非内联为子目录；子目录本身也是「记录体 + 末尾目录」的堆块，可递归展开；
  4. 层级：CRW Header（签名/头长度/根目录位置）→ 记录 / 子目录 →（子目录内）
     记录；标签名、值类型、偏移与大小都在描述里给出中英两份，数据记录只给
     字节区间，内嵌 JPEG（0x2007 / 0x2008）声明图片预览；
  5. 防护：所有偏移夹在当前堆块内，越界/截断/损坏只产出可读说明或 truncated
     节点；单层记录 ≤ 2000、嵌套深度 ≤ 8，探测预算沿用 lazy_common 的 80ms
     单子项与 1.2s 单次请求；
  6. 前端类型列补 CR2 / CRW 两个短标签（各 2 个字符），其余沿用「头部 / IFD /
     条目 / 记录 / 目录 / 字段」。

CRW 记录字段级解析（参照 ExifTool CanonRaw / Canon 标签定义）:
  已知二进制记录不再只给 Hex，而是作为可展开的容器节点，逐项产出「字段」子节点
  （类型列「字段」，名称与值均中英成对；值直接显示在结构树描述里）：

  - 图像：0x1803 ImageFormat（FileFormat / TargetCompressionRatio）、
    0x1810 ImageInfo（宽 / 高 / 像素宽高比 / 旋转 / 组件位深 / 色彩位深 /
    ColorBW）、0x1817 FileNumber、0x1834 ModelID（常见 CRW 机型名映射）、
    0x1814 MeasuredEV；
  - 时间/名称：0x180E TimeStamp（UTC 时间 / 时区）、0x080A MakeModel、
    0x0805/0x080B/0x080C/0x080D/0x0810/0x0815/0x0816/0x0817 等字符串记录；
  - 曝光/闪光：0x102A CanonShotInfo（AutoISO / BaseISO / MeasuredEV /
    TargetAperture / TargetExposureTime / ExposureCompensation / WhiteBalance /
    FlashGuideNumber / FlashExposureComp，CanonEv 换算与 ExifTool 一致）、
    0x1818 ExposureInfo（Compensation / ShutterSpeedValue / ApertureValue）、
    0x1813 FlashInfo（GuideNumber / Threshold）、0x101C BaseISO、
    0x100A/0x1010/0x1011 等枚举；
  - 色彩/白平衡：0x1030 WhiteSample（采样宽高 / 边框 / 位深 / BlackLevels）、
    0x10A9 ColorBalance（9 组 RGGB 白平衡系数 + 黑电平）、0x10AA MeasuredColor、
    0x102C ColorInfo2（ExifTool 注释已明确的快门半按 / 拍摄耗时 / 自定义白平衡）、
    0x10AE ColorTemperature、0x10B4 ColorSpace；
  - 其他：0x1835 DecoderTable、0x10B5 RawJpgInfo、0x1028 CanonFlashInfo
    （4 个厂商参数）、0x1804/0x1806/0x1807/0x180B/0x183B 等；
  - 内联值与堆区记录走同一套解析：0x4000 内联值的 8 字节就是字段数据，
    堆区记录按「堆起点 + 偏移」取记录体；字段只在完整落在记录区间内时生成，
    截断/未知记录保留 Hex 并标注类型，不硬编造含义；
  - 描述里的记录名、字段名、单位与枚举值均通过 `Catalog`/`Msg` 给出中英两份，
    前端沿用「记录 / 字段 / 目录」等短类型标签。

图片预览（CR2 / CRW）:
  `image_preview=True` 只表示「有图片预览」，`ImageViewer` 不再直接取 `/raw`
  （RAW 容器浏览器解不开，会显示断链图），而是取 `/file/{id}/image-preview`：

  - CRW：递归目录记录，取 0x2007（原图）/ 0x2008（缩略图）中最大的完整 JPEG；
  - CR2：扫描 IFD 链，取 0x0201/0x0202 内嵌 JPEG 或 Compression=6 的 JPEG 条带，
    跳过 CR2 私有 IFD（其条带是无损 JPEG/原始传感器数据）；
  - 候选统一经 `lazy_common.jpeg_bytes` 校验 SOI/EOI 与 SOF0/1/2 帧标记，按最后
    一个 EOI 截掉尾部填充；找不到可用 JPEG 返回可读 400，不输出断链图；
  - 普通图片（JPEG/PNG/GIF/BMP…）仍按原始字节流下发，行为不变。
```

---

### 3.18 AI（Illustrator）惰性结构（PostScript 版 / PDF 兼容版）

```
AI（adapters/ai.py，与其它惰性适配器同一套 path/offset/limit/value 契约）:
  1. 识别：文件头前 1024 字节以 %PDF 开头 → PDF 兼容版（结构复用 pdf 适配器）；
     否则以 %!PS / %! 开头 → PostScript 版；两者都不是抛 LazyStructureError；
  2. PDF 兼容版根层：Signature（注明是 AI）/ 文档信息（/Info，字段名与日期串与
     PDF 适配器一致本地化）/ AI 私有数据（定位 /AIPrivateData 标记，PGF 内容不解码）/
     PDF 适配器根层（交叉引用表 / Trailer / 对象 / 页面树 …）；
  3. PostScript 版根层：文件头 / DSC 注释 / 页面标记 / PostScript 数据 / 文件尾；
     DSC 注释最多 200 条、正文只扫描前 4 MB，超出在描述里标注；
  4. DSC 头注释的值拆字段（统一走 lazy_common.field_descriptor，字段字节区间按值
     在原始行里的实际偏移计算，Hex 与文本对得上）：
     - %%BoundingBox / %%HiResBoundingBox / %%PageBoundingBox / %%DocumentBoundingBox →
       左 / 下 / 右 / 上 4 个字段，描述里补「宽 × 高 pt」；
     - %%CreationDate → 创建日期字段，并把「Fri Dec 19 10:30:00 2025」归一成
       YYYY-MM-DD HH:MM:SS；
     - %%DocumentProcSets → ProcSet 1..n（成对读「名称 版本」）；
     - %%DocumentFonts / %%DocumentNeededFonts / %%DocumentSuppliedFonts /
       %%DocumentNeededResources / %%DocumentSuppliedResources → 字体 1..n
       （按逗号或空白分隔）；
     - 其余 `%%Key: value` 给单个「值」字段；值为 (atend)/(null) 或没有冒号时保持
       叶子，不做猜测；
  5. 明确不做：PostScript 解释、AI 私有（PGF）数据解码。
```

---

## 四、项目结构

目录清单与各目录用途见 README 的「项目结构 / Project layout」一节，此处不再重复；本节只说明模块职责。

### 4.1 前端（`frontend/src`）

| 模块 | 职责 |
|---|---|
| `components/FileDropZone.tsx` | 拖拽 / 选择文件导入 |
| `components/FileProperties.tsx` | 文件属性面板（基础 / 图片 / EXIF 分组，XMP、ICC、MakerNote 可展开） |
| `components/EncodingSelector.tsx` | 编码选择器 |
| `components/TextPreview.tsx` | 文本源文预览区域 |
| `components/MarkdownPreview.tsx` | Markdown 渲染（`MarkdownBody` 共用） |
| `components/EpubPreview.tsx` | EPUB 书籍预览（按内容框高度整页分页，滚轮翻页，逐章加载） |
| `components/PdfPreview.tsx` | PDF 书籍预览（后端逐页渲染 PNG，翻页栏与 EPUB / Hex 同构） |
| `components/HexViewer.tsx` | Hex 十六进制视图（含分页导航） |
| `components/ImageViewer.tsx` | 图片预览 |
| `components/StructureView.tsx` | 结构视图（规范链接 + 惰性结构树 + 下方节点框） |
| `components/LazyStructureTree.tsx` | 惰性结构树（JSON / XML / HTML / CSS / JPEG / TIFF / CR2 / CRW / PNG / GIF / BMP / PSD / ZIP / EPUB：懒加载、分页、完整值、偏移列、数据节点点击） |
| `components/NodeViewPanel.tsx` | 数据节点框（Hex / 预览 / 解压结构，布局高度稳定） |
| `components/Pager.tsx` | 四键翻页栏（Hex / 节点框 / PDF / EPUB 共用） |
| `components/HexDumpRows.tsx` | Hex 行渲染与占位行（Hex 视图 / 节点框共用） |
| `components/PanelNotice.tsx` | 内容区整块提示卡（结构框 / Markdown 预览共用） |
| `components/PreviewState.tsx` | 书籍预览空态覆盖层（PDF / EPUB 共用） |
| `components/SiteIntro.tsx` | 问题反馈卡（`BugReport`，仅在有文件时出现） |
| `components/SiteHeader.tsx` | 站点页首（工具页与常见问题页共用）：logo / 三行标题 / 语言切换 / GitHub / 计数器 |
| `components/SiteSummary.tsx` | 工具页定位段：一句话定位 + 格式概览 + 常见问题页入口链接 |
| `components/SiteArticle.tsx` | 常见问题页正文分节渲染（七个 H2 与各自内容，数据来自 `content/site.ts`） |
| `components/SiteFooter.tsx` | 站脚（版权 / 站点回链 / ICP / 公安备案），工具页与常见问题页共用 |
| `content/site.ts` | 站点正文与页面定位文案的唯一数据源（中英各一套；前端与构建期插件同源 import） |
| `lib/pages.ts` | 站内路径拼装（工具页 / 常见问题页）与常见问题页路径判定 |
| `components/SearchBar.tsx` | 正则搜索栏与命中高亮 |
| `components/LocaleSwitcher.tsx` | 中英语言切换入口 |
| `components/ui/` | Base UI 封装组件（当前为 `button.tsx`） |
| `pages/MainPage.tsx` | 工具页（按分析结果推导 Tab、布局编排） |
| `pages/FaqPage.tsx` | 常见问题页（纯内容页：800px 单列、深色卡片，不含交互组件） |
| `services/api.ts` | API 调用封装 |
| `lib/format.ts` | 地址 / 大小列格式化（结构树与节点框共用） |
| `lib/wheel-paging.ts` | 滚轮翻页（Hex / PDF / EPUB 共用） |
| `lib/utils.ts` | 类名合并等通用小工具 |
| `i18n/` | 双语字典：`zh.ts` 是唯一的键来源，`en.ts` 受 `Messages` 类型约束；`index.tsx` 提供 `useLocale()` / `useT()` |
| `types/index.ts` | TypeScript 类型定义 |

### 4.2 后端（`backend/app`）

| 模块 | 职责 |
|---|---|
| `main.py` | FastAPI 入口，CORS 配置 |
| `config.py` | 配置（上传上限、临时目录、数据目录） |
| `i18n.py` | 双语文案表（`Catalog` / `Msg`），一条消息同时产出中英两份 |
| `routers/file_router.py` | 文件相关 API 路由与错误响应 |
| `services/file_service.py` | 文件存储与基础操作（含类型检测） |
| `services/analysis_service.py` | 分析入口（结构种类与能力） |
| `services/text_service.py` | 列表结构（编码、行枚举、统计、搜索） |
| `services/binary_service.py` | 文件哈希 |
| `services/bytes_view.py` | 字节序列底座（mmap、Hex、hexdump） |
| `services/image_service.py` | 图片处理（EXIF 提取） |
| `services/meta_detail.py` | 大段字节属性解析（XMP / ICC / MakerNote） |
| `services/exif_tags.py` | EXIF 标签名与含义共享表 |
| `services/stats_service.py` | 累计分析计数（落在 `.data/stats.json`） |
| `structure/model.py` | 统一节点模型（tree / list / bytes） |
| `structure/registry.py` | 格式注册表 |
| `structure/adapters/` | 各格式惰性结构适配器（JPEG / TIFF / CR2 / CRW / PNG / GIF / BMP / PSD / JSON / XML / HTML / CSS / ZIP / EPUB / PDF / CDR / AI）；读取、描述符、分页与取值上限等共用件在 `lazy_common.py` |
| `structure/node_view.py` | 数据节点视图：按节点读 Hex / 预览 / 解压后结构 |
| `structure/epub_book.py` | EPUB 书籍预览：spine 章节串接、xhtml 白名单净化、资源路径解析 |
| `structure/pdf_book.py` | PDF 书籍预览：PDFium 按页渲染 PNG、页宽等比缩放、加密降级 |
| `models/schemas.py` | Pydantic 请求 / 响应模型 |
| `tests/` | 后端单元测试（unittest） |

---

## 五、SEO（第一批 L0：技术项）

第一批只做不改变功能与交互的技术项：可抓取、可索引、不出软 404、能正确展示分享卡片。
所有涉及线上配置的项都在 `deployment.md` 有对应部署记录。

### 5.1 `frontend/index.html` 的 head 元信息

| 项 | 值 |
|---|---|
| `meta description` | 「File Lancet 是一个免费在线的文件结构解析与预览工具：支持 PSD/PSB、JPEG、TIFF、CR2、PDF、EPUB、ZIP、AI、CDR 等格式，按字节展开结构树查看偏移与字段，并可直接预览图片、PDF 与电子书内容。」 |
| `meta robots` | `index,follow,max-image-preview:large` |
| `link rel=canonical` | `https://artozi.com/filelancet/` |
| `og:type` / `og:site_name` | `website` / `File Lancet` |
| `og:title` | `File Lancet - 文件结构解析与预览` |
| `og:description` | 与 description 同义的精简版（分享卡片用短句，避免被截断） |
| `og:url` | `https://artozi.com/filelancet/` |
| `og:image` | `https://artozi.com/filelancet/og-cover.png`（绝对 URL，带 `/filelancet/` 前缀） |
| `twitter:card` | `summary_large_image` |

- 描述以中文为主，与站点定位（文件结构解析与预览）一致，不堆砌关键词。
- `og:image` 必须写绝对 URL 且带子路径前缀：页面部署在 `/filelancet/` 下，Vite 只会改写
  `href`/`src` 里的 public 资源，`meta content` 不会被改写。
- 分享图 `frontend/public/og-cover.png` 为 1200×630 PNG（约 158 KB），由现有结构树 E2E 截图
  `.screenshots/structure-psd.png` 居中裁切并叠加品牌文字生成，随构建输出到 `dist/og-cover.png`。

### 5.2 `<noscript>` 静态内容

- 位置：`<body>` 内的 `<noscript>` 块，位于 `#root` **之前**，不参与 React 挂载；构建期由
  `vite.config.ts` 的 `seoPlugin` 按 `<html lang>` 与入口文件位置注入（见 6.7 / 6.9）。
- 工具页（`/filelancet/`、`/filelancet/en/`）：H1（站名 + 定位）、一句话定位、格式概览一句话、
  指向常见问题页的入口链接、另一语言版本链接，末尾接 GitHub 仓库链接与 ICP / 公安备案号。中文正文约 350 字。
- 常见问题页（`/filelancet/faq/`、`/filelancet/en/faq/`）：H1（`常见问题与使用说明`）、一句话定位、
  七个 H2 的完整正文、回到工具页的入口、另一语言版本链接，末尾同样是 GitHub 链接与两个备案号。
- `<noscript>` 的 H1 本身是回工具页的链接（`<h1><a href="{工具页}">…</a></h1>`），脚本不可用时
  页首的 logo/H1 入口仍可用。
- 语言链接在服务端 HTML 里就有（`<noscript>` 内的 `English version` / `中文版本`，带 `hreflang`）：
  脚本可用时由页首的 `LocaleSwitcher` 承担同一件事，脚本不可用时语言仍然可切换。
- 样式走行内 `style`：不依赖 JS 注入的 CSS，禁用脚本时也能读。
- 两页内容**不互相镜像**：工具页只是定位与入口，长正文只在常见问题页出现一次，避免重复正文与关键词堆砌。

### 5.3 canonical 与语言参数

- 第一批（L0）阶段 canonical 静态写死 `https://artozi.com/filelancet/`，不随 `?lang=` 变化，
  因此也没有加 `Disallow: /*?lang=`。
- 第二批（L1）起中英拆成两个独立 URL：canonical 各自自指（中文 `/filelancet/`、英文 `/filelancet/en/`），
  `?lang=` 由 nginx 301 到对应路径，详见第六章。

### 5.4 根域 `robots.txt` 与 `sitemap.xml`

| 文件 | 服务器路径 | 内容 |
|---|---|---|
| `robots.txt` | `/var/www/artozi/robots.txt` | `User-agent: *` / `Allow: /` / `Sitemap: https://artozi.com/sitemap.xml` |
| `sitemap.xml` | `/var/www/artozi/sitemap.xml` | 列 `https://artozi.com/`、`/filelancet/`、`/filelancet/faq/`、`/filelancet/en/`、`/filelancet/en/faq/` 五个 URL |

- 两者放在站点根静态目录 `/var/www/artozi`，由 `location / { root /var/www/artozi; }` 直接命中。
- sitemap 只列真实页面：`?lang=` 变体（会被 301 收口）与 `about.*.md` 都不进 sitemap。

### 5.5 `about.(zh|en).md` 的响应头

nginx 用正则 location 单独声明类型并禁止索引：

```nginx
location ~ ^/filelancet/about\.(zh|en)\.md$ {
    rewrite ^/filelancet/(.*)$ /$1 break;
    root /var/www/filelancet/dist;
    default_type text/markdown;
    charset utf-8;
    charset_types text/markdown;
    add_header Cache-Control "no-cache";
    add_header X-Robots-Tag "noindex";
}
```

- 改动前这两个文件由 `location /filelancet/` 兜底，`Content-Type` 是 `application/octet-stream`。
- `charset utf-8` 只对 `charset_types` 里列出的类型生效（默认不含 `text/markdown`），
  因此必须显式补 `charset_types text/markdown`，否则响应头只有 `text/markdown` 而没有 `charset`。
- 这两个 md 是前端介绍框的数据源，不是给人直接读的页面，故 `X-Robots-Tag: noindex`。

### 5.6 软 404 收口（白名单回退）

- 前端没有前端路由（`App.tsx` 只渲染 `MainPage`，语言走 `?lang=` 查询参数），不依赖 SPA catch-all。
- 因此把 `location /filelancet/` 的 `try_files $uri /filelancet/index.html` 改为 `try_files $uri =404`：
  只让四个页面入口（`/filelancet/`、`/filelancet/faq/`、`/filelancet/en/`、`/filelancet/en/faq/`）、
  `/filelancet/index.html`、`/filelancet/about.(zh|en).md` 与真实存在的产物命中，
  其余（如 `/filelancet/foo/bar`、`/filelancet/faq/nope`）直接 404。
- **每个目录入口都必须单独一条精确 location**（`/filelancet/`、`/filelancet/faq/`、
  `/filelancet/en/`、`/filelancet/en/faq/`）：

  ```nginx
  location = /filelancet/ {
      rewrite ^ /index.html break;
      root /var/www/filelancet/dist;
      add_header Cache-Control "no-cache";
  }
  ```

  `try_files $uri =404` 里的 `$uri` 对 `/filelancet/` 是目录，nginx 不会走 `index`，会直接判为不存在；
  只改 catch-all 会让首页变成 404（本次部署踩到，已补该 location）。常见问题页同理：漏掉
  `location = /filelancet/faq/` 时常见问题页会 404。
- 收益：消除「任意路径都 200」的软 404，抓取预算不再被无限路径消耗。

### 5.7 页脚回链

- 页脚在版权后新增一条指向 `https://artozi.com/` 的链接，文案走字典 `footer.moreTools`
  （中文「更多工具」/ 英文「More tools」），保持站内互链。

### 5.8 验收口径

| 检查 | 预期 |
|---|---|
| `https://artozi.com/filelancet/` | 200，head 内含 description / canonical / og:* / twitter:card |
| 页面源码中的 `<noscript>` | `curl` 可见 H1、格式概览、常见问题页入口、GitHub 链接与两个备案号 |
| `/robots.txt`、`/sitemap.xml` | 200，内容与上表一致 |
| `/filelancet/about.zh.md` | `Content-Type: text/markdown; charset=utf-8`，带 `X-Robots-Tag: noindex` |
| `/filelancet/foo/bar` | 404（不再是 200） |
| 页脚 | 存在指向 `https://artozi.com/` 的「更多工具 / More tools」链接 |

## 六、SEO（第二批 L1：中英独立 URL）

L1 把「一个页面 + `?lang=` 切换」改为「中英各自一个 URL」，让每种语言都有自己的 title、
description、canonical 与 hreflang，抓取与分享不再依赖 JS 或查询参数。

### 6.1 URL 结构

| 页面 | 语言 | URL | 产物 | canonical | og:locale |
|---|---|---|---|---|---|
| 工具页 | 中文（默认） | `https://artozi.com/filelancet/` | `dist/index.html` | 同 URL（自指） | `zh_CN` |
| 工具页 | 英文 | `https://artozi.com/filelancet/en/` | `dist/en/index.html` | 同 URL（自指） | `en_US` |
| 常见问题页 | 中文 | `https://artozi.com/filelancet/faq/` | `dist/faq/index.html` | 同 URL（自指） | `zh_CN` |
| 常见问题页 | 英文 | `https://artozi.com/filelancet/en/faq/` | `dist/en/faq/index.html` | 同 URL（自指） | `en_US` |

- 落地方式：**Vite 多入口**。四个 HTML（`frontend/index.html`、`frontend/faq/index.html`、
  `frontend/en/index.html`、`frontend/en/faq/index.html`）各自写自己的 head，都引用同一份
  `src/main.tsx`，页面由路径分派（`src/lib/pages.ts` 的 `isFaqPath()`）；
  `vite.config.ts` 的 `build.rollupOptions.input` 同时声明四个入口，构建后天然产出上述四份 HTML，
  不需要「构建后复制再改写 HTML」的脚本。
- 四份 HTML 的差异只在 head（title / description / canonical / og:locale / og:url / JSON-LD）
  与 `<noscript>` 内容；脚本、样式、字体、分享图是同一份产物，缓存与体积不受影响。
- 互加 hreflang（每种语言的两页里内容相同，指向同页的另一语言版本 + 中文版作 x-default）：

  ```html
  <link rel="alternate" hreflang="zh-CN" href="https://artozi.com/filelancet/faq/" />
  <link rel="alternate" hreflang="en" href="https://artozi.com/filelancet/en/faq/" />
  <link rel="alternate" hreflang="x-default" href="https://artozi.com/filelancet/faq/" />
  ```

  `x-default` 指向中文：中文是默认语言，未匹配到语言时给出中文页（工具页同理指向 `/filelancet/`）。

### 6.2 语言解析优先级（前端）

`frontend/src/i18n/index.tsx` 的 `resolveInitialLocale()`：

| 顺序 | 来源 | 说明 |
|---|---|---|
| 1 | 路径 | `/filelancet/en/` 强制英文，`/filelancet/` 强制中文（`readPathLocale()` 取 base 之后第一段） |
| 2 | `?lang=` | 本地 dev/preview 与兜底时生效（线上已被 nginx 301 掉） |
| 3 | `localStorage["fl.locale"]` | 只在用户手点切换时写入的历史值 |
| 4 | 浏览器语言 | `navigator.languages[0]` 以 `zh` 开头为中文 |
| 5 | 英文 | 兜底 |

- 路径排第一是本次重点：否则「曾经手选英文」的存储值会让中文 URL 也渲染英文，
  canonical / hreflang 与实际渲染语言不一致。
- `<html lang>` 与 `Intl` 的语言标签：中文 `zh-CN`、英文 `en`（与两份 HTML 的 `lang` 一致）。

### 6.3 语言切换器

- `LocaleSwitcher` 由 `<button onClick>` 改为真正的 `<a href>`：中文链接 `/filelancet/`、
  英文链接 `/filelancet/en/`，当前语言用 `aria-current="page"` 高亮，并带 `hreflang`。
- 切换即整页跳转，语言由目标 URL 决定，不再写 `localStorage`；页内状态（已上传文件）本来只存在于
  当前会话，跳转自然重置，与「换一个语言页面」的语义一致。

### 6.4 nginx 路由与 `?lang=` 301

- 两个入口都必须**显式精确匹配**（`try_files` 对目录不会走 index，这是第一批踩过的坑）：

  ```nginx
  location = /filelancet/ {
      if ($arg_lang = en) { return 301 /filelancet/en/; }
      if ($arg_lang = zh) { return 301 /filelancet/; }
      rewrite ^ /index.html break;
      root /var/www/filelancet/dist;
      add_header Cache-Control "no-cache";
  }

  location = /filelancet/en/ {
      if ($arg_lang = zh) { return 301 /filelancet/; }
      if ($arg_lang = en) { return 301 /filelancet/en/; }
      rewrite ^ /en/index.html break;
      root /var/www/filelancet/dist;
      add_header Cache-Control "no-cache";
  }

  # 常见问题页（同样必须显式精确匹配），无尾斜杠先补 301
  location = /filelancet/faq/ {
      rewrite ^ /faq/index.html break;
      root /var/www/filelancet/dist;
      add_header Cache-Control "no-cache";
  }
  location = /filelancet/faq { return 301 /filelancet/faq/; }

  location = /filelancet/en/faq/ {
      rewrite ^ /en/faq/index.html break;
      root /var/www/filelancet/dist;
      add_header Cache-Control "no-cache";
  }
  location = /filelancet/en/faq { return 301 /filelancet/en/faq/; }
  ```

- `?lang=` 只做 301（`return 301 /path;` 不带参数，跳转后参数即丢弃），保护已经分享出去的
  `?lang=zh` / `?lang=en` 链接；其它取值不跳转，交给前端按路径与存储兜底。
- `/filelancet/en`（无尾斜杠）301 到 `/filelancet/en/`；`location = /filelancet` 对带 `?lang=en`
  的旧链接先跳英文路径再补斜杠。
- 静态资源仍走 `location /filelancet/assets/`；未知路径仍由 `location /filelancet/` 的
  `try_files $uri =404` 收口（`/filelancet/en/foo` 也是 404，不出现软 404）。

### 6.5 e2e 调整

- 中文断言脚本（`smoke` / `node-box` / `epub-preview` / `pdf-preview` / `image-preview` /
  `bmp-psd-structure`）不再拼 `?lang=zh`，直接用默认中文路径 `/filelancet/`。
- 英文冒烟 `i18n-smoke.mjs` 改为打开 `/filelancet/en/`，断言 `html lang="en"`；切换器断言从
  `button` 改为 `link`，点击后等待 URL 变成另一语言路径再断言文案。
- 常见问题页拆分后，`i18n-smoke.mjs` 增加 6 项断言：工具页有常见问题页入口、工具页不再有 FAQ 标题、
  点入 `/filelancet/en/faq/` 后 `html lang`/标题为英文、常见问题页有七个 H2 与回到工具页的入口、
  能返回工具页继续后续上传与结构断言。
- 所有脚本仍用 `vite preview` 提供产物：多入口产物在 preview 下按目录索引可直接访问
  `/filelancet/en/`、`/filelancet/faq/`、`/filelancet/en/faq/`（实测 200 且返回对应 head）。

### 6.6 验收口径（L1 结构层）

| 检查 | 预期 |
|---|---|
| `https://artozi.com/filelancet/` | 200，`html lang="zh-CN"`，title / description / canonical / og 均为中文，canonical 自指 |
| `https://artozi.com/filelancet/en/` | 200，`html lang="en"`，title / description / canonical / og 均为英文，canonical 自指 |
| `https://artozi.com/filelancet/faq/` | 200，中文 head、canonical 自指、`FAQPage` 结构化数据 |
| `https://artozi.com/filelancet/en/faq/` | 200，英文 head、canonical 自指、`FAQPage` 结构化数据 |
| 四份 HTML 的 hreflang | 都含 `zh-CN` / `en` / `x-default` 三条，同页互指（常见问题页指常见问题页） |
| `?lang=zh` / `?lang=en` | 301 到对应路径，跳转目标不带参数 |
| `/filelancet/en`、`/filelancet/faq`、`/filelancet/en/faq` | 301 到带尾斜杠的路径 |
| `/filelancet/foo/bar`、`/filelancet/en/nope`、`/filelancet/faq/nope` | 404 |
| 语言切换器 | 两个 `<a>`，当前语言带 `aria-current="page"` |

### 6.7 站点正文与结构化数据（唯一数据源）

第二批第二步把原来「运行时 fetch `about.*.md` 渲染的两张小卡」换成真正的正文数据源；
第三批（6.9）再把长正文从工具页搬到独立的常见问题页。当前形态如下。

- **唯一数据源**：`frontend/src/content/site.ts` 导出 `SITE_CONTENT.zh / .en`，结构为
  `{ lang, url, h1, summary, formatLine, faqLink, faq{url,heading,backLink,otherLangLabel},
  sections[], jsNotice }`；每个 section 是 `{ id, heading, blocks[] }`，block 只有四种：
  `p` / `ul` / `groups`（按类别逐条说明格式）/ `qa`（问答）。该文件是纯数据模块，
  前端组件（工具页定位段、常见问题页正文）与构建插件都 import 同一份。
- **正文分节（H2）**：这是什么 / 支持的文件格式 / 结构树与字段级解析 / HEX 与绝对偏移 /
  EXIF、哈希与扩展名校验 / 常见问题 / 免责声明。格式一节按图片、矢量图形、压缩包、书籍、
  结构化文本、纯文本、其它七类逐条写「能看什么」，事实取自各格式解析器的实际层级与 README 格式表。
- **运行期不请求 Markdown**：`about.zh.md` / `about.en.md` 保留在 `public/` 作为事实源与线上
  可核对文档，前端不 fetch，站点文案也不经 `react-markdown` 渲染。
- **`<noscript>` 与 JSON-LD 在构建期注入**：`vite.config.ts` 的 `seoPlugin()` 用
  `transformIndexHtml`（dev 与 build 都生效），按 `<html lang>` 选语言、按入口文件位置
  （`isFaqEntry()`）选页面后注入 `<noscript>` 与 `<script type="application/ld+json">`。
  - 四份 HTML 里不手写静态正文，因此不存在「页面文案与 noscript 文案漂移」和 cloaking：
    两者出自同一个 `SITE_CONTENT`。
  - 结构化数据按页面分配：工具页 `SoftwareApplication`（`applicationCategory:
    DeveloperApplication`、`operatingSystem: Any`、`offers.price: "0"`、`isAccessibleForFree: true`、
    `url` / `inLanguage` 按语言），常见问题页 `FAQPage`（`mainEntity` 直接来自 FAQ 一节的 `qa` 块，
    问答与常见问题页可见内容字面一致）。同一页面不再混放两类，避免与可见内容不对应的富媒体标记。
- **页面结构**：常见问题页是单张卡片里的 `<article>`，标题层级为页首 `<h1>`（File Lancet）→
  页内 `<h2>`（常见问题与使用说明 / FAQ and guide）→ 每个 section 一个 `<h3>`；
  格式类别与问答用 `<h4>` / `<dl>`，只读展示、不折叠，便于抓取与阅读。

验收：静态 HTML（`curl` 直取，不执行 JS）里，工具页能看到精确定位段与 `SoftwareApplication`，
常见问题页能看到 `<noscript>` 的七个 H2 与 `FAQPage`；执行 JS 后常见问题页正文的七个 H2 与 noscript 一致，
中英各自输出对应语言。

### 6.8 首屏拆包（按需加载）

- 首屏只留页首（logo / 标题 / 语言链接 / GitHub / 计数）、拖拽框；其余组件用 `React.lazy`
  按需加载：`EpubPreview` / `PdfPreview` / `MarkdownPreview` / `StructureView` / `NodeViewPanel` /
  `FileProps` / `TextPreview` / `HexViewer` / `ImageViewer` / `SiteSummary` / `FaqPage`。
- **每个组件各自一个 `Suspense` 边界**：共享一个边界时，任一子组件分包加载都会显示 fallback 并
  卸载兄弟节点，结构树的展开层级与图片预览的对象 URL 就会丢；拆开后 `imageMountedFor`
  「切 Tab 不卸载」与「结构树保留挂载」的既有行为保持不变。
- **占位高度与数据态一致**：预览内容区本来就是固定高度（`contentHeight` 由 Hex 行高标尺实测），
  fallback 统一用 `PanelNotice`（`h-full`），加载前后容器高度不变，不产生布局抖动。
- `HEX_ROWS_PER_PAGE` 从 `HexViewer` 移到 `lib/format.ts`：首屏的行高标尺要用它，不能因为
  `HexViewer` 懒加载而把整个模块拉回首屏。
- 工具页定位段（`SiteSummary`）同样按需加载，首屏只剩页首与拖拽框；常见问题页整页（`FaqPage`）
  用 `React.lazy` 单独分包，工具页不加载常见问题页代码与正文数据。

实测（同一份代码的 `vite build` 产物，gzip -9）：

| 项 | 拆包前 | 拆包后 |
|---|---|---|
| 入口 JS 原始体积 | 455,164 B | 304,369 B |
| 入口 JS gzip | 139,414 B（约 140 KB） | 95,672 B（约 96.7 KB） |
| 首屏加载的 JS 文件数 | 1 | 1（其余分包按需追加） |
| 按需分包（gzip） | — | MarkdownPreview 35.5 KB / SiteArticle 8.2 KB / NodeViewPanel 2.6 KB / LazyStructureTree 2.4 KB / FileProperties 2.3 KB / EpubPreview 1.9 KB / TextPreview 1.7 KB / PdfPreview 1.4 KB / 其余 < 1 KB |

**为什么没到 80 KB（实测，不是估算）**：React 运行时无法再拆。用一个只渲染 `<div>` 的探针入口
单独构建，`react + react-dom + scheduler + jsx-runtime` 合计 219.20 KB / **68.45 KB gzip**，
也就是任何 React 页面的首屏 JS 下限约 68 KB gzip；剩下的约 27 KB gzip 是 `MainPage`、i18n 字典、
`api.ts`、`tailwind-merge` 与 Base UI 按钮等基础件。

还能再降但本轮刻意没做的取舍：把 `tailwind-merge` 从 `cn()` 换成 `clsx`、按钮从 Base UI 换成原生
`button` 并改为懒加载、按语言拆字典（每页只加载当前语言）——合计约 10 KB gzip，代价是类名合并
语义变化与首屏交互样式退化，收益小于风险，故保留现状。

（2026-12-31 第三批起，按需分包里 `SiteArticle` 8.2 KB 换成 `SiteSummary` 0.34 KB 与共享的
`site` 分包 7.97 KB + `FaqPage` 1.04 KB：工具页只加载定位段，常见问题页才用完整正文。）

### 6.9 常见问题页拆分（工具页瘦身）

用户反馈首页长正文影响观感，因此把七个 H2 的正文与 FAQ 从工具页拆到独立的常见问题页，
中英各一份。

| 页面 | URL | 正文 | 结构化数据 |
|---|---|---|---|
| 工具页（中/英） | `/filelancet/`、`/filelancet/en/` | 一句话定位 + 格式概览 + 常见问题页入口 | `SoftwareApplication` |
| 常见问题页（中/英） | `/filelancet/faq/`、`/filelancet/en/faq/` | 七个 H2 完整正文 + 回到工具页的入口 | `FAQPage` |

- **页面分派**：`App.tsx` 用 `lib/pages.ts` 的 `isFaqPath()`（base 之后任意一段是 `faq`）
  选择 `FaqPage`（`React.lazy`）或 `MainPage`；没有引入前端路由库，四个入口仍是同一份
  `main.tsx`。
- **版式**：常见问题页沿用工具页的视觉语言——`max-w-[800px]` 单列、深色卡片
  （`rounded-2xl border bg-card shadow-panel`）、H1 18px / H2 16px / 正文 14px 的层级；
  但不引入拖拽框、标签页、翻页栏等交互组件，只保留返回工具页与另一语言版本两条链接，
  页脚复用 `SiteFooter`（版权 / 站点回链 / 两个备案号）。
- **页首**：与工具页共用 `SiteHeader`（见 6.9.1），logo、三行标题、语言切换、GitHub、计数器
  在视觉与尺寸上完全一致。
- **内容不重复**：工具页只保留定位与入口，长正文只在常见问题页出现一次；工具页 `<noscript>` 同步
  精简为「定位 + 格式概览一句话 + 入口」，不再整份镜像正文。中文工具页可抓取正文由约 2,900 字
  降到约 340 字（`<noscript>` 文本），常见问题页承载约 2,900 字（中文）/ 7,900 字符（英文）。
- **语言判定**：`readPathLocale()` 增加 `faq` 段——`/filelancet/faq/` 归中文，
  `/filelancet/en/faq/` 归英文，路径仍是最高优先级。
- **标题**：语言只能靠路径切换（整页跳转），因此 `LocaleProvider` 不再在运行时改写
  `document.title`，标题由各页 HTML 自己声明（工具页 `File Lancet - 文件分析与预览`、
  常见问题页 `File Lancet 常见问题与使用说明 - 文件结构解析与预览`），避免 hydration 后把常见问题页
  标题改回工具页标题。
- **内链方向**：
  - 工具页定位段 → 常见问题页（`SiteSummary` 的锚文本「查看常见问题与使用说明 / Read the FAQ and full guide」）；
  - 常见问题页顶部站点名与底部链接 → 工具页（「返回文件解析工具 / Back to the file analyzer」）；
  - 常见问题页顶部右列 → 另一语言的同一页（`English version` / `中文版本`）；
  - 四页 `hreflang` 同页互指（常见问题页指常见问题页），`x-default` 指向中文版本。
- **sitemap**：`/var/www/artozi/sitemap.xml` 增加两个常见问题页 URL；`robots.txt` 不变（全站允许，
  已声明 sitemap），两者无冲突。
- **nginx**：`location = /filelancet/faq/` 与 `location = /filelancet/en/faq/` 两条精确匹配
  （`rewrite ^ /faq/index.html` / `^ /en/faq/index.html`），另加两条无尾斜杠的 301；
  漏掉精确匹配会 404，原因同 `/filelancet/`（`try_files` 对目录不走 index）。

#### 6.9.1 两页共用的页首

常见问题页首行与工具页完全一致，做法是抽出 `components/SiteHeader.tsx` 由两页共用
（不是各写一份），而不是靠改 CSS 对齐：

- 三列结构：左 logo（`material-symbols` 80px 定宽）/ 中三行标题（`File Lancet` h1 32px 行高、
  `v0.1.0`、简介，行高 32+24+24）/ 右三行（语言切换 32px 行、GitHub 24px 行、计数器 24px 行）。
  容器 `items-end`，左右两栏各 80px 高，底对齐即逐行对齐；页首总高 = 80 + `py-2`×2 + 1px 边框 = 97px。
- `page` 属性只影响语言切换的去向：`tool` 互切工具页，`faq` 在两份常见问题页之间互切
  （`LocaleSwitcher` 的 `page` 传参），不会把用户从正文页弹回工具页。
- 累计计数器的取数与刷新（`getSiteStats` + `FILE_ANALYZED_EVENT`）随页首一起搬到该组件，
  常见问题页同样展示；未就绪时保留 `h-6` 占位，页首高度不变。
- 标题层级因此调整：`File Lancet` 仍是两页唯一的 h1，常见问题页的页内标题降为 h2，
  正文七节降为 h3，格式类别降为 h4。
- **logo 与 H1 都是回首页的链接**：两者各自包在一个指向「本语言工具页」的 `<a>` 里（分别为
  `toolHref(locale)`，不嵌套、无新死区）。工具页上是自链接（首页的 logo/标题仍可点，符合惯例），
  常见问题页上据此回到 `/filelancet/` 或 `/filelancet/en/`，而不是站点根路径。logo 的图标
  `aria-hidden`，链接名由 `header.homeLabel`（「返回 File Lancet 首页 / File Lancet home」）提供；
  H1 内保留 `File Lancet` 原文，层级仍是 h1、可访问名称不变。悬停与全站链接一致
  （`hover:text-primary`，标题额外 `hover:underline`），键盘可聚焦且带 `focus-visible` 描边。
- 实测（e2e `measureHeader`，1440×1000）：两页页首高度 97px、三行底边 40 / 64 / 88px 完全一致，
  计数器占位 24px。


## 七、SEO（第三批：格式介绍页 / 长尾内容页）

第二批把工具页的长正文拆到了常见问题页，但「这工具能做什么」与「这个格式本身是什么结构」是两类搜索意图：
前者对应品牌词与工具词，后者对应 PSD 文件结构、CR2 结构、文件头魔数这类长尾词。第三批先做三页看数据。

### 7.1 页面与 URL

| 页面 | 语言 | URL | 产物 | canonical |
|---|---|---|---|---|
| PSD / PSB 文件结构 | 中文 | `https://artozi.com/filelancet/formats/psd/` | `dist/formats/psd/index.html` | 自指 |
| PSD / PSB 文件结构 | 英文 | `https://artozi.com/filelancet/en/formats/psd/` | `dist/en/formats/psd/index.html` | 自指 |
| CR2 文件结构 | 中文 | `https://artozi.com/filelancet/formats/cr2/` | `dist/formats/cr2/index.html` | 自指 |
| CR2 文件结构 | 英文 | `https://artozi.com/filelancet/en/formats/cr2/` | `dist/en/formats/cr2/index.html` | 自指 |
| 文件头（魔数）对照表 | 中文 | `https://artozi.com/filelancet/file-signature/` | `dist/file-signature/index.html` | 自指 |
| 文件头（魔数）对照表 | 英文 | `https://artozi.com/filelancet/en/file-signature/` | `dist/en/file-signature/index.html` | 自指 |

- 沿用第二批的语言路径约定：中文在 `/filelancet/` 下，英文在 `/filelancet/en/` 下；
  同一页的两份 HTML 互加 `hreflang=zh-CN / en / x-default`，`x-default` 指中文版本。
- 三页的 title 各自不同（不是模板换名词）：`PSD / PSB 文件结构：文件头、图像资源与图层通道`、
  `CR2 文件结构：TIFF 容器、私有 RAW IFD 与 CRW 的区别`、`文件头（魔数）对照表：常见格式的签名与偏移`；
  英文侧对应 `PSD / PSB file structure: header, resources and layers`、
  `CR2 file structure: TIFF container, private RAW IFD and CRW`、`File signature (magic number) reference`。
- `description` 每页一句式摘要 + 该页实际覆盖的字段清单（长度 100–160 字符量级），不共用同一句。

### 7.2 内容取材与事实边界

内容只写解析器真正做得到的事，取材清单：

| 页面 | 事实来源 |
|---|---|
| PSD / PSB | `adapters/psd.py`：26 字节文件头字段与顺序、三段长度前缀宽度（PSB 的图层与蒙版段 8 字节）、`8BIM` 资源块结构、已解析资源 ID（1005 / 1009 / 1016 / 1019·1049 / 1057 / 1015·1028·1036·1058）、图层记录布局、通道 ID 表、图像数据压缩方式与 RLE 行字节数表、扫描上限 500 资源 / 500 图层 / 200 附加块 |
| CR2 | `adapters/cr2.py` + `tiff.py`：CR2 头 16 字节布局、IFD 与 12 字节条目、类型表、子 IFD 与条带/瓦片标签、内嵌 JPEG 标签、私有 IFD 改名与缩略图提示；`crw.py`：CIFF 头（26 字节、`HEAPCCDR` / `HEAPJPGM`）、堆与目录、标签位、记录上限 |
| 文件头对照表 | `structure/registry.py` 的 `signatures`，以及 `file_service.py` 的内容检测（`filetype` + 8 KB 文本嗅探） |

- 明确不写的：PSD 文字引擎 / 矢量蒙版 / 图层效果的语义、CR2 的 MakerNote 逐字段含义、RAW 像素解码、
  CR3（ISO BMFF）、BigTIFF 解析。各页「本站解析的边界」一节把边界写出来，而不是留给读者猜。
- 与常见问题页的分工：常见问题页讲「这工具能做什么」，格式页讲「这个格式本身是什么结构」；
  三页没有整段复制常见问题页的文案，也没有互相套模板。

### 7.3 正文结构与规模

每页结构：导语（这是什么 / 为什么值得看内部结构）→ 字段表（签名或魔数、偏移、长度、取值含义）
→ 相邻格式差异（PSD vs PSB、CR2 vs TIFF vs CRW、易混淆签名）→ 在工具里能看到什么（对应真实节点层级）
→ 解析边界 → 相关页面入口。

实测（线上 `<noscript>` 静态正文，去标签后计）：

| 页面 | 中文字数（含十六进制等非中文） | 英文 |
|---|---|---|
| PSD / PSB | 3,292 字符（中文 1,582 字） | 7,454 字符 |
| CR2 | 3,023 字符（中文 1,137 字） | 6,157 字符 |
| 文件头对照表 | 2,726 字符（中文 1,101 字） | 5,635 字符 |

- 文件头对照表是真正可用的表：13 行二进制格式（格式名 / 扩展名 / 十六进制 / 偏移 / 备注）
  + 6 行无魔数格式的嗅探规则（BOM、NUL 分布、首字符）；深度以注册表签名与内容检测为边界。
- 三页各含 2–3 张表：PSD 三张（头部字段、前三段长度字段与图像数据、资源块）、CR2 三张（头部、IFD 条目、三格式对照）、
  对照表两张（签名主表、文本嗅探）。表格单元格里的十六进制与字段名用行内 `<code>` 呈现。

### 7.4 实现

- **数据源**：新增 `frontend/src/content/formats.ts`（纯数据模块，中英各三页），
  导出 `FORMAT_CONTENT`、`pageAbsoluteUrl(locale, page)`；与 `site.ts` 一样被前端与
  `vite.config.ts` 同时 import。
- **块类型扩展**：`site.ts` 的 `SiteBlock` 增加两种块——`table`（表头 + 行）与 `links`
  （相关页面，只写页面标识与锚文本，href 由语言解析）；新增 `ContentPageKey`
  （`tool` / `faq` / `psd` / `cr2` / `signature`）供两处共用。
- **共用正文渲染**：把原 `SiteArticle` 里的块渲染抽成 `components/SiteBlocks.tsx` 的 `Blocks`
  （新增表格、相关页面与行内代码），`SiteArticle` 与新增的 `pages/FormatPage.tsx` 共用，
  避免两套正文样式漂移。
- **路由分派**：`lib/pages.ts` 的 `pageHref(locale, page)` + `resolveContentPage(pathname)`
  取代原来的 `isFaqPath()`；`App.tsx` 据此分派 `MainPage` / `FaqPage` / `FormatPage`（后两者 `React.lazy`），
  仍未引入前端路由库，十个入口共用同一份 `main.tsx`。
- **语言判定**：`readPathLocale()` 增加 `formats` 与 `file-signature` 两个首段（都归中文），
  路径仍是最高优先级；`LocaleSwitcher` 的 `page` 参数由 `"tool" | "faq"` 扩成 `ContentPageKey`，
  格式页在两种语言的同一页之间互切，不会把读者弹回工具页。
- **版式**：纯内容页，复用 `SiteHeader` / `SiteFooter` 与工具页的 `max-w-[800px]` 单列、深色卡片
  （`rounded-2xl border bg-card shadow-panel`）、H1 32px / 页内 h2 18px / 分节 h3 16px / 正文 14px 层级；
  不引入拖拽框、标签页等交互组件。

### 7.5 静态注入与结构化数据

- `vite.config.ts` 的 `seoPlugin()` 由「按 `isFaqEntry()` 判两页」改为 `entryPage(filename)`
  判四类页面（工具页 / 常见问题页 / 三个格式页），再分派到各自的 noscript 与 JSON-LD 生成函数；
  十份 HTML 里依旧不手写静态正文，noscript 与 React 正文出自同一个 `FORMAT_CONTENT`（不 cloaking）。
- 格式页的 noscript 含导语、各节 h2、**完整字段表**（含 hex 单元格）、相关页面链接与语言切换；
  `renderNoscriptBlocks()` 相应支持 `table` 与 `links`（链接用生产域绝对地址），
  并新增行内代码渲染，与 React 侧 `withCode()` 同一套规则。
- 结构化数据：格式页用 `TechArticle`（`headline` = 页内 h2、`description` = 导语、`url` = 自指、
  `inLanguage`、`isPartOf` 指向本语言工具页），与可见内容逐字一致；工具页仍是 `SoftwareApplication`，
  常见问题页仍是 `FAQPage`，三类不混放。

### 7.6 nginx 与 sitemap

- 六个目录入口各一条精确 `location`（`rewrite ^ /formats/psd/index.html` 等），
  外加六条无尾斜杠的 301；没有走 `try_files`（对目录不走 index 的老坑）。
- `/filelancet/formats/`、`/filelancet/en/formats/` 这类中间层路径不给页面（404），
  避免产生只有导航意义的空目录页。
- `sitemap.xml` 增加六条新 URL（共 11 条），`robots.txt` 不变。

### 7.7 内链方向

| 从哪里 | 到哪里 |
|---|---|
| 工具页定位段 | 三页格式页（`entryPrefix` + 三个锚文本） |
| 常见问题页底部 | 三页格式页 |
| 每个格式页「相关页面」 | 工具页 / 常见问题页 / 另两个格式页 |
| 每个格式页页首语言切换 | 另一语言的同一页 |

### 7.8 验收

| 检查 | 预期 |
|---|---|
| 六个 URL | 200，`html lang` 与语言一致，canonical 自指，三条 hreflang |
| 六个无尾斜杠路径 | 301 到带尾斜杠版本 |
| `/filelancet/formats/cdr/`、`/filelancet/formats/psd/nope`、`/filelancet/en/formats/` | 404 |
| 静态 HTML（`curl` 直取） | noscript 里有导语、分节标题、字段表与 hex 单元格 |
| 执行 JS 后 | 页内 h2 与各节标题、字段表与 noscript 一致 |
| 内链 | 格式页正文含工具页 / 常见问题页 / 另两页链接；工具页与常见问题页含三页入口 |

### 7.9 内链改版与 FAQ 新增问答（2027-01-01 第二轮）

**内链改版**：原先工具页定位段与常见问题页底部各有一行独立的「格式结构专题：A · B · C」入口，
现在改为把格式页链接做进「支持的文件格式」列表本身。

- `site.ts` 的 `groups` 块条目新增可选 `page`（格式名即链接）与 `linkLabel`
  （链接不落在格式名上时，说明之后追加锚文本）；`SiteBlocks` 与 `seoPlugin` 的 noscript 渲染同步支持。
- 列表里只有存在格式页的条目做链接：PSD / PSB → `/filelancet/formats/psd/`（英文 `/filelancet/en/formats/psd/`）、
  CR2 → `/filelancet/formats/cr2/`；CRW 与 CR2 虽同属相机 RAW，但 CRW 没有格式页，保持纯文本，不造成死链。
- 文件头对照表没有对应的「格式」，挂在「其它」组的「未列出的格式 / Anything not listed」条目上，
  链接文字是对照表标题而不是这一行本身（不整句变链接）。
- 工具页与常见问题页的独立专题行（含 noscript 中的同名文字）全部删除；`FORMAT_CONTENT` 的
  `entryPrefix`、`FormatPageContent` 的 `entryLabel` 随之移除。
- 副作用（明确取舍）：工具页没有「支持的文件格式」列表（第二批已把长正文迁到常见问题页），
  因此工具页不再有直达格式页的链接，路径改为「工具页 → 常见问题页列表 → 格式页」；
  格式页正文里的互链（工具页 / 常见问题页 / 另两页）保持不动。

**FAQ 新增问答**：常见问题页（中英各一份）新增第一个问答「怎么判断文件格式？ /
How to tell what format a file is」，问答条目由 6 组变 7 组。

- 回答讲判断方法（与对照表页分工，不复制其正文）：先读文件头签名（魔数）判断内容，
  再看扩展名；两者不一致时以内容为准并给出类型告警；JSON / XML / HTML 这类文本没有魔数，
  改看 BOM、零字节分布与 UTF-8 可解码性。答句末尾链到文件头对照表页（按语言给 href）。
- 数据模型：`SiteQaItem` 增加可选 `link: { page, label }`；React 的 `SiteBlocks` 渲染成锚点，
  noscript 用生产域绝对地址，`FAQPage` 的 `acceptedAnswer.text` 把锚文本并进纯文本答案，
  三者文字一致（不是给结构数据另写一份）。
- 列表里「未列出的格式」指向对照表页的入口保留，两条路径都能进。

验收（e2e `content-pages.mjs` 增补）：常见问题页 `#formats` 里 PSD / CR2 的链接各自恰好一个且文字正确、
`dd` 里对照表链接一个、无 `crw` 死链、底部专题行不存在、`#faq` 问答数为 7、新问答存在且链到对照表、
noscript 里同样有这些链接与问答、`FAQPage` 的 `mainEntity` 为 7 组且含新问答；工具页不再有格式页入口与专题行。

### 7.10 工具页概览段改版（2027-01-01 第三轮）

工具页（`/filelancet/`、`/filelancet/en/`）的定位段改为五段式，仍是几行、不承载长文（长文只在常见问题页）：

1. 一句话定位（`summary`，未改）；
2. 格式判断依据（新增 `detectLine`）：中文「怎么判断格式：以文件头（签名 / 魔数）为准，先看内容、再看扩展名，两者不符时以内容为准。」；
3. 格式结构专题入口行（`topicsLabel` + 三条链接，放在支持列表**之前**）：锚文本直接取三个格式页的标题
   （`FORMAT_CONTENT[locale].pages[x].heading`，顺序由 `TOPIC_PAGE_IDS` 给出），因此不会与页面标题漂移；
4. 支持格式概览：`formatLine` 由字符串改为 `SiteInlinePart[]`，`PSD/PSB` 与 `CR2` 是行内链接，
   `CR2/CRW` 这个写法里只链 CR2，CRW 保持纯文本（没有格式页，不造死链）；
5. 常见问题页入口（未改）。

- 每页格式页链接因此变成 5 处：专题行 3 处（psd / cr2 / signature）+ 支持列表 2 处（psd / cr2）。
- noscript（`renderToolNoscript`）按同一份数据生成：说明句、专题行三条绝对地址链接、
  支持列表里的行内链接 `<a href="https://artozi.com/…/formats/psd/">PSD/PSB</a>` 全部可点。
- 体量（`<noscript>` 去标签）：中文 358 → 454 字符（126 → 183 字），英文 631 → 891 字符；
  增量来自说明句与专题行，没有把常见问题页的长正文搬回来。
- e2e 断言改为：概览里有专题入口行与文件头说明句；psd / cr2 链接各 2 处、signature 1 处；
  支持列表里的 `PSD/PSB`、`CR2` 是行内链接；无 `crw` 死链；noscript 里同款说明、专题行、
  三条绝对地址链接与两条行内链接都在。常见问题页仍无专题行（FAQ 列表内的链接方式不变）。

### 7.11 工具页概览按指定文案替换（2027-01-01 第四轮）

工具页概览整段换成用户给的文案，中文逐字照用，英文按同结构同语序对应；「格式结构专题」入口行随之删除。

- 数据结构：`SiteLocale` 去掉 `detectLine` / `topicsLabel` / `formatLine` / `faqLink`，
  改用 `overview: SiteInlinePart[][]`（一段一行，带 `page` 的片段即站内链接）；
  `summary` 只留给常见问题页引言与 `SoftwareApplication.description`。
- 四段（中文原样）：定位句 → 「怎么判断格式：以文件头（签名 / 魔数）为准，先看内容、再看扩展名，
  两者不符时以内容为准。详见**文件头（魔数）对照表**。」→ 「支持 **PSD/PSB**、JPEG、TIFF、**CR2**/CRW…
  」→ 「**更多常见问题与使用说明。**」
- 链接只落在指定片段：第二段「文件头（魔数）对照表」→ 对照表页；第三段 `PSD/PSB`、`CR2` → 各自格式页
  （`CR2/CRW` 只链 CR2，CRW 纯文本）；第四段整句 → 常见问题页。每页 4 处链接，无死链。
- `renderToolNoscript` 改为按 `overview` 渲染四段（`page` 片段用生产域绝对地址），
  与 React 版 `SiteSummary` 同数据同文案；首段保留正文色，其余段用次级色。
- `SoftwareApplication.description` 改用概览首段的纯文本，与可见首段一致。
- 体量（`<noscript>` 去标签）：中文 454 → 408 字符（183 → 169 字），英文 891 → 857 字符；
  比上一轮略降，因为删掉了专题行与旧的 `summary`/`formatLine` 重复句。
- e2e 同步：`content-pages.mjs` 断言四段文案（用整页可见文本与去标签 noscript 文本比对，
  避免链接切句造成的假阴性）、4 条链接的 href 与数量、第四段整句为 FAQ 链接、
  专题行不存在、noscript 同款四段与链接、无 `crw` 死链；`i18n-smoke.mjs` 的 FAQ 入口名称改为
  「More FAQ and usage notes.」。常见问题页列表内的格式页链接保持不变。

### 7.12 补齐其余格式介绍页（2027-01-01 第五轮）

在第一批三页（PSD/PSB、CR2、文件头对照表）之外，把其余已支持格式补成 12 个中英页（24 条 URL），
合计 15 个格式页 / 30 条 URL。

**页面与家族拆分**（正文按家族拆文件，`formats.ts` 只做汇总与地址映射）：

| 家族模块 | 页面 |
| --- | --- |
| `formats-images.ts` | JPEG、PNG、GIF、BMP |
| `formats-raw.ts` | TIFF、CRW |
| `formats-docs.ts` | PDF、AI、CDR |
| `formats-archive.ts` | ZIP、EPUB |
| `formats-text.ts` | 结构化文本与纯文本（JSON / XML / HTML / CSS / Markdown / TXT，合并为一页 `formats/text/`） |

- 类型单独放在 `formats-types.ts`（`FormatPageId` 扩到 15 个），避免家族模块与汇总模块循环依赖。
- 合并取舍：文本六类共用同一套判定与展示链路（BOM / NUL 分布 / UTF-8 嗅探 + JSON 键值树、标记树、CSS 规则、整篇渲染），
  单拆会得到六篇高度重复的页面，故合成 `text` 一页并在页内分节；其余 12 类各有独立适配器与节点层级，逐页展开。
- 事实来源按页写在各模块头部注释里：`adapters/` 下对应解析器（jpeg / png / gif / bmp / tiff / crw / pdf / ai / cdr /
  zip_tree / epub / json_tree / markup_tree / css_tree / lazy_common），以及 `registry.py` 的 signatures 与
  `file_service.py` 的内容检测。解析器未实现的部分统一写进「本站解析的边界」一节。

**head 与静态正文**：24 个 HTML 入口由一次性脚本从元数据表生成（目录 `formats/<slug>/`、`en/formats/<slug>/`），
每页 canonical 自指、三条 hreflang（zh-CN / en / x-default 指中文）、`og:type=article` 与对应 locale；
`seoPlugin` 的 `entryPage` 改为按 `FORMAT_CONTENT` 的键推断 slug，新增页面无需再改插件；
noscript 正文与 `TechArticle` 结构化数据同源注入。

**链接接入**：
- 工具页概览第三段（文案不变，只切分片段）里 14 个格式名 + 文本家族共 15 条行内链接，各一处；
- 常见问题页「支持的文件格式」列表：`SiteFormatGroup` 的条目逐个加 `page`，CRW 有页面后也链上，
  「未列出的格式」仍指向文件头对照表（`linkLabel`）；
- 各格式页正文的 `related` 链接块互相跳转（TIFF ↔ CR2 ↔ CRW、ZIP ↔ EPUB、PDF ↔ AI 等）。

**路由与部署**：nginx 先尝试两条正则 location 覆盖十二条路径，实测**未命中**（请求回落到
`location /filelancet/` 的 `try_files $uri =404`，目录再走 index 的内部跳转，最终落到工具页 200）——
这正是本项目已知的 try_files + 目录 index 坑。改为与原 psd / cr2 一致的 48 个精确 location
（12 页 × 中英 × 页面 + 无斜杠 301），恢复备份后重新插入，`nginx -t` 通过后 reload。
`sitemap.xml` 由 11 条增至 35 条。

**验收**：`scripts\verify-round.ps1 -WithE2E` 全绿；`e2e/content-pages.mjs` 重写为数据驱动，
遍历 15 个格式页 × 2 语言（200、`<html lang>`、canonical 自指、三条 hreflang、og:url、description、
noscript ≥600 字符含字段表、渲染版 H2 / 分节 ≥5 / 字段表 / 链回工具页 / 语言切换），
常见问题页 7 组问答 + 每个格式名恰好一处链接 + 文本家族 5 条，工具页概览四段 + 15 条行内链接，
并对工具页与常见问题页做站内链接死链扫描。

### 7.13 格式页内容审核与官方规范一节（2027-01-01 第六轮）

**官方规范一节**：15 个格式页末尾各追加一节「官方规范与定义 / Official specification」。

- 数据在 `src/content/formats-specs.ts`：每页 1–3 条，字段是规范名称（锚文本）、URL、一句说明；
  渲染版（`FormatPage`）与构建期 noscript（`vite.config.ts` 的 `renderFormatNoscript`）都调用同一个
  `officialSpecSection(locale, page)`，所以文案、顺序、链接天然一致。
- 新块类型 `extern`（`SiteBlock` 联合里新增）：渲染成 `ul > li`，外链带
  `target="_blank"` 与 `rel="noopener noreferrer"`，锚文本是来源名称而不是裸 URL；
  noscript 里用同一套属性输出，`href` 是外链原始绝对地址。
- 一手来源：Adobe（PSD 存档版、TIFF 6.0、PDF 1.7 / ISO 32000-1）、W3C（PNG 3、EPUB 3.3、GIF89a、JPEG T.81 与 JFIF 镜像）、
  IETF（RFC 8259）、ITU-T（T.81）、PKWARE（APPNOTE）、Microsoft Learn（BITMAPFILEHEADER / BITMAPINFOHEADER）、
  WHATWG（HTML）、CommonMark。
- 厂商无公开规范的四处如实写明：CR2（以 TIFF 6.0 为容器规范 + LibRaw 文档）、CRW（LibRaw + ExifTool Canon 标签）、
  CDR（Corel 官方页面 + 公开整理）、AI（PDF 1.7 + 公开整理）；文件头对照表则说明签名没有统一国际标准
  （IANA 媒体类型 + 公开整理）。
- 所有 URL 都实测过：`curl -sL` 跟随重定向后取最终地址与状态码，403/404/503 及跳到首页的一律换掉
  （例如 Adobe 的 PSD 规范页与 TIFF 6.0 原地址已失效，改用 Wayback 存档副本与 libtiff 镜像；
  ISO 页面与 man7 的 magic(5) 拒绝自动抓取，改用可访问的等价来源）。
- e2e（`content-pages.mjs`）新增：每页 noscript 必须出现该节标题、1–3 条带 `target`/`rel` 的站外 https 链接；
  渲染版末尾一节标题必须是「官方规范与定义」、链接数 1–3、`rel` 含 `noopener` 与 `noreferrer`、
  锚文本不是裸 URL，且渲染版与 noscript 的 href 集合完全相同。

**内容审核**：逐页对照 `backend/app/structure/adapters/` 与规范核对字段名、偏移、长度、取值含义、
版本差异与「解析的边界」，中英同步修正（详见第 7.14 节的问题清单）。

### 7.14 格式页逐页审核结论（2027-01-01 第六轮）

以 `backend/app/structure/adapters/` 的实现为准，逐页核对 15 个格式页（中英各一份）的字段名、偏移、长度、取值含义、
版本差异与「解析的边界」，共修正约 70 处，中英同步。每页结论与主要修正：

| 页 | 结论 | 主要修正（原文 → 改为） |
| --- | --- | --- |
| PSD / PSB | 修正 6 处 | 「四段各自带长度字段」→「前三段带长度字段，图像数据延伸到文件末尾」；颜色模式枚举按 Adobe 规范改为 7 多通道 / 8 双色调 / 9 Lab；1005 分辨率改为「2 个 16.16 定点 + 4 个 u16，共 16 B」；缩略图头改为 8 个字段；图层记录补「4 B 混合模式签名 + 4 B 键」，通道长度 PSB 为 8 B |
| CR2 | 修正 4 处 | IFD0 偏移补「签名要求为 16」；私有 IFD 改名补「不在链上时单独补节点」；预取 JPEG 限定「非私有 IFD」；BigTIFF 说明改为「签名对不上则不构建结构树」（该提示只在 TIFF 适配器里） |
| 文件头对照表 | 修正 10 处 | 检测顺序改为「先签名表、猜不出才嗅探 8 KB」；TIFF 的 BIgTIFF 43 不登记签名；AI 签名改为 25 21（`%!`）；CDR 签名只认 RIFF 前缀；EPUB 条件改为 container.xml 或 mimetype「或」；PDF 结构树只在偏移 0 命中时才出现；JPEG 段链不成立的说法删除；`image/x-canon-` 归一范围收窄 |
| JPEG | 修正 6 处 | APP0 需 `JFIF\0` 才按 JFIF 解析；「四字节一行」改为「FF + 标识字节」；补 13 个帧头标记；GIF 子块「一个 0 长度子块收尾」；超时 SOS 不给「—」而是「压缩数据过大，长度未计算」 |
| PNG | 修正 4 处 | `tEXt`/`zTXt`/`iTXt` 三种文本块布局分开写；块名非全字母时按十六进制显示；gAMA/cHRM/pHYs 描述只有字节数（删掉凭空引用的 cHRM 摘要示例）；APNG 只给字节区间，GIF 的 GCE 是逐字段解析 |
| GIF | 修正 5 处 | 图像描述符「以 `0x2C` 开头 + 9 B」；Plain Text 扩展改为「1 B 块大小 + 12 B + 子块链」；循环次数只在子块以 `01` 开头时读取；OS/2 1.x 调色板每项 3 B |
| BMP | 修正 12 处 | 16/64 字节 OS/2 头同样读宽高位深与压缩方式；V2+ 的位域掩码在头内 +40、V1 在头后补 12/16 B；渲染意图只在 V5（+108）；Alpha 掩码仅 V3+；BI_JPEG / BI_PNG 的内嵌图可直接预览 |
| TIFF | 修正 4 处 | 值偏移是「从 TIFF 头起点算起」（嵌在 JPEG/PNG 时不是文件开头）；签名只重合前 4 字节（原文说 8 字节）；CR2 行补 IFD0 固定 0x10；删掉「超出即截断」改为「按分页续取」（适配器不消费探测预算） |
| CRW | 修正 3 处 | 目录「长度」不表示内联值占 8 B；内嵌 JPEG 判 `FF D8` 两个字节；「CRW 偏移 8 起是 HEAPCCDR」改为「偏移 6 起」（与本页表格自相矛盾） |
| PDF | 修正 10 处 | xref 行按空白切字段（规范 20 字节，本站可读畸形表）；流边界需 16 字节内确认 `endstream`；签名取前 16 字节并在 1024 字节内匹配；启动扫描兜底后对象仍按对象号排序（原文说按扫描顺序，属错误）；页面数取 `/Pages` `/Count` 上限 5000；加密流「只给原始字节不解码」 |
| AI | 修正 4 处 | `%!` 只看偏移 0（原文说前 1024 字节）；DSC 标签 40 字符、描述折空白后 200 字符截断；无冒号/空值/`(atend)` 不给字段；英文补回「正常情形」漏掉的描述模板 |
| CDR | 修正 5 处 | `CDST`/`DESC` 在容器判定阶段就被拒绝（原文说能识别）；记录长度按 4 字节小端、不套 RIFF 偶数对齐；`LIST` 与罕见 `RIFF` 记录同一路径且越界加「长度越界（已截断）」；font 描述示例改为「字体 · ID 12 · 「Arial」」；英文 `a archive` → `an archive` |
| ZIP | 修正 12 处 | EOCD 搜索窗口 66,000 字节；Zip64 字段「此处常为全 1」且原样显示；Zip64 触发条件是条目数 0xFFFF 或目录大小/偏移全 1；中央目录描述不含偏移（偏移在结束记录节点）；本地头字段从「版本需求」开始（签名由节点自身覆盖）；预览 Tab 的扩展名清单按实际表；零字节条目没有「数据」节点 |
| EPUB | 修正 3 处 | 元数据元素名「去掉命名空间前缀」（不是 `dc:title`）；书籍预览是页面顶部 Tab；普通 ZIP 改名 `.epub` 不会进 EPUB 语义层（`match()` 先按 zip 返回） |
| 文本家族 | 修正 17 处 | 文本嗅探只给 text/plain、application/json、application/xml 三种结论；UTF-16 判定改为「2 字节配对的零字节比例」；控制字符含 `7F`；JSON 空容器给 `{}`/`[]`；CSS 未闭合块会吞掉后续内容、只有超预算才标未解析；Markdown 渲染器无 GFM（删「表格」）；2 MB 时预览只给提示；编码置信度切换需非 UTF-8/ASCII；EPUB 章节走净化 HTML 预览而非 markup 树 |

另外发现两处代码/文档侧问题（本轮未改代码，仅记录）：`psd.py` 的 `_COLOR_MODES` 与 Adobe 规范不符
（5 多通道 / 7 双色调 / 8 Lab / 9 灰度 16 位，规范是 7 多通道 / 8 双色调 / 9 Lab），页面已按规范写，
工具显示的枚举名仍不一致；`structure-field-audit.md` 2.6 的 1005 分辨率行已按 16 B 更正。

### 7.15 文件头对照表：格式名与后缀链到格式页（2027-01-01 第七轮）

对照表页（`/filelancet/file-signature/` 与 `/en/` 版）的「格式」与「扩展名」两列改为站内链接，
链到各自的格式介绍页（中文页链中文页，英文页链英文页）。

- 表格单元格类型从 `string` 扩展为 `SiteTableCell = string | { text: string; page: ContentPageKey }`：
  纯文本与链接单元格混用，表格列宽、行高与等宽后缀列的对齐都由原有 `table` 样式维持；
  链接沿用在正文段落下划线主色，可点区域就是名称/后缀本身，不把整格变成链接。
- 渲染版（`SiteBlocks` 的 `Table`，新增 `locale` 入参）与构建期 noscript（`vite.config.ts` 的
  `renderCell`）走同一份数据，noscript 里输出生产域绝对地址。
- 13 个有页面的格式各链两处（名称 + 后缀），共 26 条：JPEG、TIFF、CR2、CRW、PNG、GIF、BMP、
  PSD/PSB、ZIP、EPUB、PDF、AI、CDR。其余保持纯文本：BigTIFF（仅在 TIFF 行的备注里出现，没有独立页面）、
  文本家族的嗅探表（没有格式名，只有特征与判定说明）、以及同为 RIFF/TIFF 变体但未做介绍页的写法。
- e2e 新增：对照表页 noscript 与渲染版都必须有 26 条单元格链接、每个格式恰好 2 条、href 与
  `LOCALE_LINKS` 一致，并对该页做站内死链扫描。

### 7.16 对照表：每行只保留名称一处链接（2027-01-01 第八轮）

上一版把「格式」与「扩展名」两列都做成链接，同一行出现两处指向同一页的入口，密度过高。
本轮改为**每行只保留格式名称一处链接**，后缀列回归纯文本（文字与信息完全保留）。

- 数据层不变（`SiteTableCell` 仍支持 `string | { text, page }`），只把后缀单元格从对象换成字符串；
  渲染版与 noscript 走同一份数据，因此两版天然一致。
- 表格列宽、行高与等宽后缀列对齐不受影响：纯文本单元格与链接单元格共用同一套 `td` 样式。
- e2e 断言同步：对照表每行 1 条名称链接（共 13 条）、后缀列 13 格均无 `<a>`（静态正则与渲染版 DOM 各查一次）、
  站内死链扫描。
