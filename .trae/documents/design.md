# FileLancetWeb 设计文档

## 一、API 设计

| 方法 | 路径 | 请求参数 | 响应 | 说明 |
|---|---|---|---|---|
| POST | `/api/file/upload` | `file` (multipart) | `{ "id": "uuid", "filename": "...", "size": 1024 }` | 上传文件，返回文件 ID |
| POST | `/api/file/url` | `{ "url": "..." }` | `{ "id": "uuid", "filename": "...", "size": 1024 }` | 通过 URL 加载文件 |
| GET | `/api/file/{id}/meta` | — | `{ "filename", "size", "mime", "md5", "sha256" }` | 获取文件元信息 |
| GET | `/api/file/{id}/text` | `?encoding=utf-8` | `{ "content": "...", "encoding": "utf-8" }` | 以指定编码获取文本 |
| GET | `/api/file/{id}/hex` | `?offset=0&length=256` | `{ "offset", "bytes": [0x00, ...], "ascii": "..." }` | 分页获取 Hex 数据 |
| GET | `/api/file/{id}/stats` | `?encoding=utf-8` | `{ "lines", "chars", "words" }` | 获取文本统计 |
| POST | `/api/file/{id}/search` | `{ "query", "regex" }` | `{ "matches": [{ "line", "col", "text" }] }` | 正则搜索文本 |
| GET | `/api/file/{id}/detect-encoding` | — | `{ "encoding": "utf-8", "confidence": 0.99 }` | 检测文件编码 |
| GET | `/api/file/{id}/exif` | — | `{ "entries": [{ "tag_id", "tag_name", "value", "ifd" }] }` | 提取图片 EXIF 属性 |
| GET | `/api/file/{id}/raw` | — | 原始文件字节流 | 下载原始文件 |
| GET | `/api/file/{id}/jpeg-structure` | — | `{ "file_size", "segments": [...] }` | 解析 JPEG 二进制结构 |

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

#### 2.1.2 `text_service.py` — 文本分析

| 职责 | 说明 |
|---|---|
| `detect_encoding(file_path)` | 使用 chardet 检测编码，返回编码名和置信度 |
| `read_text(file_path, encoding)` | 以指定编码读取文件文本内容 |
| `get_stats(file_path)` | 统计行数、字符数、字数 |

#### 2.1.3 `binary_service.py` — 二进制处理

| 职责 | 说明 |
|---|---|
| `read_hex(file_path, offset, length)` | 按偏移量和长度读取字节，返回原始字节和 ASCII 对照 |
| `compute_hashes(file_path)` | 计算 MD5 和 SHA256 哈希值 |

#### 2.1.4 `image_service.py` — 图片处理

| 职责 | 说明 |
|---|---|
| `extract_exif(file_path)` | 提取图片 EXIF 属性（Image / Exif / GPS / Interop 等 IFD） |

#### 2.1.5 `jpeg_structure.py` — JPEG 结构解析

| 职责 | 说明 |
|---|---|
| `parse_jpeg(file_path)` | 解析 JPEG 段结构，含 TIFF/EXIF 内部结构，返回树形段列表 |

#### 2.1.6 `schemas.py` — 数据模型

```
FileInfo       → id, filename, size, mime_type, md5, sha256
TextContent    → content, encoding
HexData        → offset, total_size, bytes, ascii
TextStats      → lines, chars, words
SearchMatch    → line, col, text
EncodingResult → encoding, confidence
ExifEntry      → tag_id, tag_name, value, ifd
ExifData       → entries
JpegSegment    → marker, marker_name, offset, length, description, children
JpegStructure  → file_size, segments
```

### 2.2 前端模块

#### 2.2.1 组件树

```
App
└── MainPage
    ├── FileDropZone          # 导入区域
    │   ├── 拖拽区域
    │   ├── 上传按钮
    │   └── URL 输入框
    ├── FileMetaInfo          # 文件信息卡片（基础属性 + 行数/字符数）
    ├── EncodingSelector      # 编码选择器（TXT模式显示）
    ├── 内容区域（按文件类型切换）
    │   ├── TXT 模式
    │   │   ├── 源文Tab      → TextPreview   # 等宽字体源文预览
    │   │   └── 预览Tab      → MarkdownPreview # MD渲染（仅.md文件）
    │   ├── 图片模式
    │   │   └── ImageViewer   # 图片预览 + EXIF 属性 + JPEG 结构树
    │   └── 二进制模式
    │       └── HexViewer     # Hex 十六进制视图（分页导航）
    └── SiteIntro             # 网站简介（底部about框，读取about.md）
```

#### 2.2.2 组件职责

| 组件 | 职责 |
|---|---|
| `FileDropZone` | 三种文件导入方式；导入后通知 MainPage 切换视图 |
| `FileMetaInfo` | 展示文件元信息卡片；文本文件额外显示行数和字符数 |
| `EncodingSelector` | 下拉选择编码；切换时请求后端以新编码重新解码 |
| `TextPreview` | 等宽字体源文预览，固定 400px 高度，超出可滚动 |
| `MarkdownPreview` | 使用 react-markdown 渲染 Markdown 格式化效果，高度 400px |
| `HexViewer` | 左侧地址栏 + 中间十六进制 + 右侧 ASCII；分页加载，首页/前一页/后一页/末页导航 |
| `ImageViewer` | 图片预览/结构双 tab；预览自适应缩放，结构 tab 树形展示 JPEG 段结构（可展开嵌套子段） |
| `SiteIntro` | 读取 `/about.md` 渲染网站简介，始终在页面底部显示 |

#### 2.2.3 数据流

```
FileDropZone ──(file_id)──→ MainPage
  ├── 请求 /meta ──→ FileMetaInfo
  ├── 请求 /detect-encoding ──→ EncodingSelector
  │     └── 选择编码 ──→ 请求 /text?encoding=xxx ──→ TextPreview
  └── /hex ──→ HexViewer
```

#### 2.2.4 文件类型判断

```
getViewMode(filename) → 扩展名为 .txt / .md → "txt"
                     → 否则 → "binary"

isTextMime(mime):
  text/* 开头 → true
  application/json、application/xml → true
  其他 → false

handleFileLoaded():
  mode = getViewMode(filename)
  若 mode !== "txt" 且 isTextMime(mime_type) → mode = "txt"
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
  5. 返回 { offset, bytes, ascii }

Hex 视图布局:
  地址(8位)  十六进制(16字节每组)  ASCII
  00000000   48 65 6C 6C 6F 20 57 6F 72 6C 64 21 0A 00 FF 00   Hello World!....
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

SiteIntro 组件从 `/about.md` 读取内容，客户端解析 Markdown：

```
支持语法: # h1, ## h2, ### h3, **加粗**, - 列表, 段落
解析流程:
  1. 按行分割文本
  2. 逐行匹配标题/列表/段落模式
  3. 内联解析 **加粗** 标记
  4. 渲染为 React 元素
```

---

## 四、项目结构

```
FileLancetWeb/
├── frontend/                    # React 前端
│   ├── src/
│   │   ├── components/
│   │   │   ├── FileDropZone.tsx     # 拖拽上传区域（含点击上传、URL输入）
│   │   │   ├── FileMetaInfo.tsx     # 文件元信息卡片（含行数/字符数）
│   │   │   ├── EncodingSelector.tsx # 编码选择器
│   │   │   ├── TextPreview.tsx      # 文本源文预览区域
│   │   │   ├── MarkdownPreview.tsx  # Markdown 渲染预览（react-markdown）
│   │   │   ├── HexViewer.tsx        # Hex 十六进制视图（含分页导航）
│   │   │   ├── ImageViewer.tsx      # 图片预览 + EXIF + JPEG 结构树
│   │   │   └── SiteIntro.tsx        # 网站简介（Markdown渲染）
│   │   ├── pages/
│   │   │   └── MainPage.tsx         # 主页面（状态管理、布局编排）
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
│   │   │   ├── file_service.py  # 文件存储与基础操作
│   │   │   ├── text_service.py  # 文本分析（编码检测、统计、搜索）
│   │   │   ├── binary_service.py# 二进制处理（Hex分页、哈希）
│   │   │   ├── image_service.py # 图片处理（EXIF 提取）
│   │   │   └── jpeg_structure.py# JPEG 段结构解析
│   │   └── models/
│   │       └── schemas.py       # Pydantic 请求/响应模型
│   ├── requirements.txt
│   └── pyproject.toml
└── .trae/
    ├── agents.md                    # 项目规范
    └── documents/
        ├── requirements.md          # 需求文档
        └── design.md                # 设计文档
```
