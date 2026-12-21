# FileLancetWeb 设计文档

## 一、API 设计

下表为对外路径（站内其他项目同样挂在各自子路径下）。后端进程内部仍以 `/api` 为前缀，Nginx 去掉 `/filelancet` 前缀后转发；前端接口前缀由 `import.meta.env.BASE_URL + 'api'` 推导，生产即 `/filelancet/api`。

| 方法 | 路径 | 请求参数 | 响应 | 说明 |
|---|---|---|---|---|
| POST | `/filelancet/api/file/upload` | `file` (multipart) | `{ "id": "uuid", "filename": "...", "size": 1024 }` | 上传文件，返回文件 ID |
| POST | `/filelancet/api/file/url` | `{ "url": "..." }` | `{ "id": "uuid", "filename": "...", "size": 1024 }` | 通过 URL 加载文件 |
| GET | `/filelancet/api/file/{id}/meta` | — | `{ "filename", "size", "mime", "md5", "sha256" }` | 获取文件元信息 |
| GET | `/filelancet/api/file/{id}/text` | `?encoding=utf-8&start=1&lines=200` | `{ "encoding", "start_line", "lines": [{ "line", "text", "truncated" }], "has_more", "truncated_lines" }` | 按行分页获取文本，只解码当前页 |
| GET | `/filelancet/api/file/{id}/text/full` | `?encoding=utf-8` | `{ "content": "...", "encoding": "utf-8" }` | 一次性获取全文（仅小文件 Markdown 预览） |
| GET | `/filelancet/api/file/{id}/hex` | `?offset=0&length=256` | `{ "offset", "bytes": [0x00, ...], "ascii": "..." }` | 分页获取 Hex 数据 |
| GET | `/filelancet/api/file/{id}/stats` | `?encoding=utf-8` | `{ "lines", "chars", "words" }` | 获取文本统计 |
| POST | `/filelancet/api/file/{id}/search` | `{ "query", "regex" }` | `{ "matches": [{ "line", "col", "text" }] }` | 正则搜索文本 |
| GET | `/filelancet/api/file/{id}/analysis` | — | `{ "structure_kind": "tree/list/bytes", "format", "format_label", "preview", "encoding", "structure_available" }` | 判定结构种类与可用能力 |
| GET | `/filelancet/api/file/{id}/structure` | `?path=&offset=0&limit=100&value=0` | `{ "format", "kind", "total_size", "root", "references", "path", "has_more", "next_offset", "value", "value_truncated" }` | 获取统一节点模型的结构树；JSON / XML / HTML / CSS / JPEG / TIFF / PNG / GIF 统一按节点路径定位、子项分页与按需取完整值 |
| GET | `/filelancet/api/file/{id}/exif` | — | `{ "entries": [{ "tag_id", "tag_name", "value", "ifd", "detail?" }] }` | 提取图片 EXIF 属性；XMP / ICC / MakerNote 这类大段字节附带 `detail` 展开树 |
| GET | `/filelancet/api/file/{id}/raw` | — | 原始文件字节流 | 下载原始文件 |

### 文件生命周期

```
上传/URL ──→ 保存到临时目录 ──→ 生成 UUID ──→ API 操作 ──→ 会话结束自动清理
```

---

## 二、模块设计

### 2.1 后端模块

#### 2.1.1 `file_service.py` — 文件存储与基础操作

| 职责 | 说明 |
|---|---|
| `save_upload(file)` | 接收上传文件，保存到临时目录，返回文件 ID |
| `download_from_url(url)` | 通过 HTTP 下载远程文件，保存到临时目录 |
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
| `format_hexdump(data, offset)` | 唯一的 hexdump 实现：地址列 + 每行 16 字节（前 8/后 8 用 `-` 分隔）+ `\|` 起的 ASCII 列，Hex 视图与结构树字节节点共用 |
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
| `model.py` | 统一节点模型 `StructureNode`（kind/name/label/offset/length/preview/children/extra）与 `Analysis`、`StructureResult`（含惰性结构的分页与取值字段） |
| `registry.py` | 格式注册表：以结构种类（tree/list/bytes）描述各格式的分析与展示能力；`paged_builder` 表示按节点路径分页构建的惰性适配器；`signatures` 提供结构格式的文件头签名（扩展名与内容不符时不给结构能力）；图片族内容检测优先于扩展名 |
| `adapters/jpeg.py` | JPEG → tree（惰性）：段/扫描 → 头部与压缩数据，EXIF 段复用 TIFF 适配器 |
| `adapters/tiff.py` | TIFF/IFD → tree（惰性）：IFD、条目、Tag/Value 字节节点；被 JPEG 的 APP1 复用，也独立服务 `.tif/.tiff` |
| `adapters/png.py` | PNG → tree（惰性）：签名 + 块表，IHDR 字段、PLTE 颜色项、连续 IDAT 聚合、tEXt/zTXt/iTXt 文本取值 |
| `adapters/gif.py` | GIF → tree（惰性）：文件头、逻辑屏幕、全局/局部调色板、逐块图像与图像数据子块、扩展（含 NETSCAPE 循环次数） |
| `adapters/json_tree.py` | JSON → tree（惰性）：mmap 上按 JSON Pointer 定位，一次只返回一层直接子项 |
| `adapters/lazy_common.py` | 惰性适配器共享件：分页/预览/取值上限、`/0/2/1` 序号路径、统一节点构造与描述符转换 |
| `adapters/markup_tree.py` | XML / HTML → tree（惰性）：同名标签计数定位闭合，属性/文本/注释节点逐层展开；HTML 宽容错。`scan_children` 对外暴露一层子项扫描，供属性面板解析 XMP 片段复用 |
| `adapters/css_tree.py` | CSS → tree（惰性）：样式表 → 规则块/@规则 → 声明，支持嵌套规则 |

XML / HTML / CSS 在注册表里同样是 `list`（源文按行分页、编码可切换），同时提供
`paged_builder`，因此前端会出现「结构 + 源文 + Hex」三个标签页；结构结果本身
`kind=tree`。

JSON 在注册表里仍是 `list`（源文按行分页、编码可切换），同时提供 `paged_builder`，
因此前端会同时出现「源文」与「结构」两个标签页；结构结果本身 `kind=tree`。

JPEG / TIFF / PNG / GIF 是二进制格式，注册表里是 `tree` + `paged_builder`（不被当作
源文解码），只出现「结构 + 预览 + Hex」；四者的 `signatures` 用于内容校验，
`.jpg` 里装 PNG 时不会亮出结构标签页，而是回退到图片字节视图。图片族的内容检测
优先于扩展名：GIF 内容命名成 `.png` 时按 GIF 解析，JPEG 内容命名成 `.png` / `.gif`
时按 JPEG 解析。

#### 2.1.6 `analysis_service.py` — 分析入口

| 职责 | 说明 |
|---|---|
| `analyze(...)` | 按注册表判定结构种类与能力，文本类附带检测编码；`structure_available` 由 `paged_builder` 存在且文件头签名匹配（`_content_matches`）决定 |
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
StructureNode  → kind, name, label, offset, length, description, preview, children, extra
StructureResult→ format, kind, total_size, root, references, path, has_more, next_offset, value, value_truncated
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
    │   ├── 预览Tab          → ImageViewer     # 图片预览（preview=image）
    │   ├── 结构Tab          → StructureView   # 统一节点模型的结构树
    │   │       └── LazyStructureTree          # 全部有结构的格式：按节点懒加载的结构树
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
| `HexViewer` | 左侧地址栏 + 中间十六进制 + 右侧 ASCII；行文本直接渲染后端 `dump`（与结构树字节节点同一实现），分页加载，首页/前一页/后一页/末页导航 |
| `ImageViewer` | 仅负责图片预览（自适应缩放）；结构展示交给 StructureView |
| `StructureView` | 请求 `/structure`，渲染规范链接与结构树；全部格式统一走 `LazyStructureTree`。在内容区内保留挂载：切到其他标签时只隐藏（绝对定位 + `invisible`），不卸载，展开层级/已加载分页/滚动位置均保留 |
| `LazyStructureTree` | 惰性结构树（JSON/XML/HTML/CSS/JPEG/TIFF/PNG/GIF 共用）：名称/索引、类型、偏移、大小、值五列；展开节点与「加载更多」按需请求，长值展开取完整值；字节节点展示统一的 hexdump 预览（1K 上限，超出标注真实长度与「仅显示前 1K」），节点类型按中文展示 |
| `SiteIntro` | 读取 `/about.md` 并用 `MarkdownBody` 渲染，始终在页面底部显示 |

#### 2.2.3 数据流

```
FileDropZone ──(file_id)──→ MainPage
  ├── /meta + /analysis 并行 ──→ FileMetaInfo / tab 组合 / EncodingSelector
  ├── list 结构 ──→ /text 首页 ──→ TextPreview；/stats 后台加载 ──→ FileMetaInfo
  ├── 选择编码 ──→ /text?encoding=xxx&start=1（只取首页）+ /stats 后台重算 ──→ TextPreview
  ├── preview=image ──→ /exif ──→ FileProperties（XMP/ICC/MakerNote 的 detail 随之返回）；/raw ──→ ImageViewer
  ├── structure_available ──→ /structure ──→ StructureView
  └── bytes 结构 ──→ /hex ──→ HexViewer
```

#### 2.2.4 结构判定与 tab 推导

```
后端 /analysis 返回 structure_kind 与能力，前端不再按扩展名判断：

tabs = []
structure_available       → 结构（放最左，并作为默认选中的标签页）
preview == "markdown"     → 预览
structure_kind == "list"  → 源文
preview == "image"        → 预览
Hex（bytes）              → 对所有文件常驻，固定最后作为兜底

单 tab 时不渲染标签栏（如纯二进制文件直接显示 Hex）。
JSON / XML / HTML / CSS：结构 + 源文 + Hex，默认停在结构（结构固定最左）。
JPEG / TIFF：结构 + 预览 + Hex，默认停在结构。
Markdown（无结构能力）：预览 + 源文 + Hex，默认仍为预览，保持原样。

内容检测为 `application/octet-stream` 时，注册表在匹配扩展名之前直接返回
`binary`（bytes），因此即使扩展名是 `.html`/`.json`，也不会生成结构或源文
标签：只保留 Hex，默认即 Hex 兜底，不对二进制做文本解码。

图片族（内容检测为 `image/*`）里内容优先于扩展名：PNG 内容命名 `.jpg` 时按
`image`（bytes + 图片预览）处理，TIFF 内容命名 `.jpg` 时按 `tiff` 解析。
结构格式还有文件头签名兜底：`.jpg` 里是无法识别的乱码时 `structure_available=false`，
不渲染结构标签页，直接回退 Hex。
```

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

Hex 视图 / 结构树字节节点共用的行格式（唯一实现：bytes_view.format_hexdump）:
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
SiteIntro（/about.md 简介）  ─┘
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

### 3.8 JPEG / TIFF / PNG / GIF 惰性结构

```
JPEG（adapters/jpeg.py，与 JSON/XML/CSS 同一套 path/offset/limit/value 契约）:
  1. mmap 只读映射 + 逐标记扫描，段表一次只返回一层子项，默认一页 100 项；
  2. 段层级：根 → 段（SOI/APPn/DQT/DHT/SOFn/SOS/COM/DRI/EOI）；
     SOS → Header（段头 payload）+ Data（熵编码数据）；
     DQT → 每张量化表（8-bit 表 65 字节、16-bit 表 129 字节，按真实精度切分）；
     APP1(EXIF) → TIFF Header / IFD0 / ExifIFD / GPS IFD / Interop IFD …；
  3. 熵编码数据扫描（SOS 到下一个非 RST/填充标记）受单子项预算约束：
     正常文件在该预算内算出长度，超大扫描段则长度未知（显示「—」并标 truncated）；
  4. 容错：段头不足、段长非法、段长超过文件末尾都照常产出节点并标 truncated，
     不抛 IndexError；内容缺少 SOI 时抛 LazyStructureError，路由转成可读 400；
  5. 取值：COM 注释为文本值（预览超 200 字符即标 truncated，value=1 取全文），
     字节节点（Data/Tag/Value）为统一 hexdump 值（按 1K 上限截断）。

所有格式的字节节点（Data / CRC / 子块 / Tag/Value / 字段）统一走
bytes_view.format_hexdump：预览与取值都夹在 1K（1024 字节）内，超出部分不返回、
不渲染；节点描述保留真实总长度并补「仅显示前 1K」，预览末行以「 …」收尾。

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
  5. 条带 StripOffsets/StripByteCounts、瓦片 TileOffsets/TileByteCounts 按配套
     字节数切成字节节点（Strip 0 / Tile 0 …），与其它字节节点共用 hexdump 的
     1K 上限；偏移数组很长时随条目子项按 offset/limit 分页；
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
     tEXt/zTXt/iTXt 在描述里给出文本预览，value=1 按块内格式解压取全文；
     tIME/gAMA/cHRM/iCCP/sRGB/pHYs 按名称与长度列出，其余块只给长度；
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
  4. 应用扩展解析标识与校验码（如 NETSCAPE2.0），并从 0x01 子块读出循环次数
     （0 显示「循环 无限」）；注释扩展给出文本预览，value=1 取完整注释；
  5. 容错：LSD/调色板/子块越过文件末尾、缺少结束符时标 truncated 并停止后续解析，
     子块扫描超过单子项预算时长度标为未知。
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

## 四、项目结构

```
FileLancetWeb/
├── frontend/                    # React 前端
│   ├── src/
│   │   ├── components/
│   │   │   ├── FileDropZone.tsx     # 拖拽/选择文件导入
│   │   │   ├── FileProperties.tsx   # 文件属性面板（基础/图片/EXIF 分组，XMP、ICC、MakerNote 可展开）
│   │   │   ├── EncodingSelector.tsx # 编码选择器
│   │   │   ├── TextPreview.tsx      # 文本源文预览区域
│   │   │   ├── MarkdownPreview.tsx  # Markdown 渲染（MarkdownBody 共用）
│   │   │   ├── HexViewer.tsx        # Hex 十六进制视图（含分页导航）
│   │   │   ├── ImageViewer.tsx      # 图片预览
│   │   │   ├── StructureView.tsx    # 结构视图（规范链接 + 惰性结构树）
│   │   │   ├── LazyStructureTree.tsx # 惰性结构树（JSON/XML/HTML/CSS/JPEG/TIFF/PNG/GIF：懒加载 / 分页 / 完整值 / 偏移列）
│   │   │   └── SiteIntro.tsx        # 网站简介（复用 MarkdownBody）
│   │   ├── pages/
│   │   │   └── MainPage.tsx         # 主页面（按分析结果推导 tab、布局编排）
│   │   ├── services/
│   │   │   └── api.ts               # API 调用封装
│   │   ├── types/
│   │   │   └── index.ts             # TypeScript 类型定义
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── public/
│   │   └── about.md                 # 网站简介内容
│   ├── components/ui/               # Base UI 封装组件
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts
├── backend/                     # Python FastAPI 后端
│   ├── app/
│   │   ├── main.py              # FastAPI 入口，CORS 配置
│   │   ├── config.py            # 配置
│   │   ├── routers/
│   │   │   └── file_router.py   # 文件相关 API 路由
│   │   ├── services/
│   │   │   ├── file_service.py     # 文件存储与基础操作（含类型检测）
│   │   │   ├── analysis_service.py # 分析入口（结构种类与能力）
│   │   │   ├── text_service.py     # 列表结构（编码、行枚举、统计、搜索）
│   │   │   ├── binary_service.py   # 文件哈希
│   │   │   ├── bytes_view.py       # 字节序列底座（mmap、Hex、hexdump）
│   │   │   ├── image_service.py    # 图片处理（EXIF 提取）
│   │   │   ├── meta_detail.py      # 大段字节属性解析（XMP / ICC / MakerNote）
│   │   │   └── exif_tags.py        # EXIF 标签名与含义共享表
│   │   ├── structure/
│   │   │   ├── model.py            # 统一节点模型（tree/list/bytes）
│   │   │   ├── registry.py         # 格式注册表
│   │   │   └── adapters/
│   │   │       ├── jpeg.py         # JPEG 段/扫描惰性结构（含 EXIF 段）
│   │   │       ├── tiff.py         # TIFF/IFD 惰性结构（也被 JPEG 的 APP1 复用）
│   │   │       ├── png.py          # PNG 块表惰性结构（IHDR/PLTE/IDAT 聚合/文本块）
│   │   │       ├── gif.py          # GIF 块惰性结构（调色板/图像子块/扩展）
│   │   │       ├── json_tree.py    # JSON 惰性结构（按路径分页）
│   │   │       ├── lazy_common.py  # 惰性适配器共享件（路径/预览/取值上限）
│   │   │       ├── markup_tree.py  # XML / HTML 惰性结构
│   │   │       └── css_tree.py     # CSS 惰性结构
│   │   └── models/
│   │       └── schemas.py       # Pydantic 请求/响应模型
│   ├── tests/                   # 后端单元测试（unittest）
│   ├── requirements.txt
│   └── pyproject.toml
└── .trae/
    ├── agents.md                    # 项目规范
    └── documents/
        ├── requirements.md          # 需求文档
        └── design.md                # 设计文档
```
