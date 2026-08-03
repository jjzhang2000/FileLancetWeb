# FileLancetWeb 设计文档

## 一、API 设计

| 方法 | 路径 | 请求参数 | 响应 | 说明 |
|---|---|---|---|---|
| POST | `/api/file/upload` | `file` (multipart) | `{ "id": "uuid", "filename": "...", "size": 1024 }` | 上传文件，返回文件 ID |
| POST | `/api/file/url` | `{ "url": "..." }` | `{ "id": "uuid", "filename": "...", "size": 1024 }` | 通过 URL 加载文件 |
| GET | `/api/file/{id}/meta` | — | `{ "filename", "size", "mime", "md5", "sha256" }` | 获取文件元信息 |
| GET | `/api/file/{id}/text` | `?encoding=utf-8` | `{ "content": "...", "encoding": "utf-8" }` | 以指定编码获取文本 |
| GET | `/api/file/{id}/hex` | `?offset=0&length=256` | `{ "offset", "bytes": [0x00, ...], "ascii": "..." }` | 分页获取 Hex 数据 |
| GET | `/api/file/{id}/base64` | — | `{ "content": "base64..." }` | 获取 Base64 编码 |
| GET | `/api/file/{id}/stats` | — | `{ "lines", "chars", "words" }` | 获取文本统计 |
| POST | `/api/file/{id}/search` | `{ "query": "...", "regex": false }` | `{ "matches": [{ "line", "col", "text" }] }` | 搜索文本 |
| GET | `/api/file/{id}/detect-encoding` | — | `{ "encoding": "utf-8", "confidence": 0.99 }` | 检测文件编码 |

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
| `compute_hashes(id)` | 计算 MD5 和 SHA256（惰性计算，首次请求时计算并缓存） |
| `cleanup()` | 清理临时目录中的过期文件 |

#### 2.1.2 `text_service.py` — 文本分析

| 职责 | 说明 |
|---|---|
| `detect_encoding(file_path)` | 使用 chardet 检测编码，返回编码名和置信度 |
| `read_text(file_path, encoding)` | 以指定编码读取文件文本内容 |
| `get_stats(file_path)` | 统计行数、字符数、字数 |
| `search(file_path, query, regex)` | 搜索文本，返回所有匹配位置 |
| `get_supported_encodings()` | 返回支持的编码列表 |

#### 2.1.3 `binary_service.py` — 二进制处理

| 职责 | 说明 |
|---|---|
| `read_hex(file_path, offset, length)` | 按偏移量和长度读取字节，返回原始字节和 ASCII 对照 |
| `get_base64(file_path)` | 读取文件并返回 Base64 编码字符串 |
| `compute_hash(file_path, algo)` | 计算指定哈希算法的值（md5 / sha256） |

#### 2.1.4 `schemas.py` — 数据模型

```
FileInfo       → id, filename, size, mime_type, md5, sha256
TextContent    → content, encoding
HexData        → offset, bytes, ascii
TextStats      → lines, chars, words
SearchResult   → matches: [{ line, col, text }]
EncodingResult → encoding, confidence
```

### 2.2 前端模块

#### 2.2.1 组件树

```
App
└── MainPage
    ├── FileDropZone          # 导入区域（切换视图模式）
    │   ├── 拖拽区域
    │   ├── 上传按钮
    │   └── URL 输入框
    ├── FileMetaInfo          # 文件信息卡片
    ├── EncodingSelector      # 编码选择器（TXT 模式显示）
    ├── SearchBar             # 搜索栏
    └── 内容区域（按文件类型切换）
        ├── TXT 模式
        │   ├── 文本预览区
        │   └── TextStatistics
        └── 二进制模式
            ├── HexViewer
            └── Base64Viewer
```

#### 2.2.2 组件职责

| 组件 | 职责 |
|---|---|
| `FileDropZone` | 三种文件导入方式；导入后通知 MainPage 切换视图 |
| `FileMetaInfo` | 展示文件元信息卡片；首次渲染时触发哈希计算 |
| `EncodingSelector` | 下拉选择编码；切换时请求后端以新编码重新解码 |
| `SearchBar` | 搜索输入框；正则开关；上一项/下一项导航 |
| `TextStatistics` | 行数/字符数/字数统计面板 |
| `HexViewer` | 左侧地址栏 + 中间十六进制 + 右侧 ASCII；分页加载 |
| `Base64Viewer` | Base64 文本展示 + 复制按钮；分页加载 |

#### 2.2.3 数据流

```
FileDropZone ──(file_id)──→ MainPage
  ├── 请求 /meta ──→ FileMetaInfo
  ├── 请求 /detect-encoding ──→ EncodingSelector
  │     └── 选择编码 ──→ 请求 /text?encoding=xxx ──→ 文本预览区
  ├── 请求 /stats ──→ TextStatistics
  ├── /search ──→ SearchBar ──→ 高亮更新
  └── /hex 或 /base64 ──→ HexViewer / Base64Viewer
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
  4. words = 按空白字符分割后统计非空 token 数量
      等效于 len([w for line in lines for w in line.split() if w])
  5. 返回 { lines, chars, words }
```

### 3.3 文本搜索（支持正则）

```
输入: 文件路径, query, is_regex
流程:
  1. 以行模式读取文件 (行号从 1 开始)
  2. 若 is_regex:
      编译正则 → 对每行执行 re.finditer()
  3. 否则:
      对每行执行 str.find() 循环查找所有出现位置
  4. 记录每个匹配: { line, col (列号), text }
  5. 返回匹配列表

性能考虑:
  - 使用流式读取 (逐行)，避免大文件全量加载
  - 搜索完成后不缓存结果，每次搜索独立执行
```

### 3.4 Hex 分页读取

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
```

### 3.5 哈希计算

```
输入: 文件路径
流程:
  1. 初始化 MD5 和 SHA256 哈希对象
  2. 以 64KB 块大小分块读取文件
  3. 逐块更新两个哈希对象
  4. 返回 { md5: hexdigest, sha256: hexdigest }

性能考虑:
  - MD5 和 SHA256 并行计算，只遍历文件一次
  - 惰性计算: 仅在首次请求 /meta 时计算，结果缓存至文件元信息
```

### 3.6 文本高亮（前端）

```
输入: 文本内容, 匹配列表 [{ line, col, text }]
流程:
  1. 将文本按行分割为字符串数组
  2. 对每个匹配位置，计算该行中 text 的起止字符索引
  3. 用 <mark> 标签包裹匹配文本
  4. 渲染时对 <mark> 应用高亮样式
  5. 当前选中项 (activeIndex) 使用不同背景色标识
```

---

## 四、项目结构

```
FileLancetWeb/
├── frontend/                    # React 前端
│   ├── src/
│   │   ├── components/
│   │   │   ├── FileDropZone.tsx     # 拖拽上传区域（含点击上传、URL输入）
│   │   │   ├── FileMetaInfo.tsx     # 文件元信息卡片
│   │   │   ├── EncodingSelector.tsx # 编码选择器
│   │   │   ├── SearchBar.tsx        # 搜索栏（含正则开关、导航按钮）
│   │   │   ├── TextStatistics.tsx   # 文本统计面板
│   │   │   ├── TextPreview.tsx      # 文本预览区域（含高亮渲染）
│   │   │   ├── HexViewer.tsx        # Hex 十六进制视图
│   │   │   └── Base64Viewer.tsx     # Base64 展示
│   │   ├── pages/
│   │   │   └── MainPage.tsx         # 主页面（状态管理、布局编排）
│   │   ├── services/
│   │   │   └── api.ts               # API 调用封装（axios/fetch）
│   │   ├── types/
│   │   │   └── index.ts             # TypeScript 类型定义
│   │   ├── hooks/
│   │   │   └── useHighlight.ts      # 文本高亮逻辑 hook
│   │   ├── lib/
│   │   │   └── utils.ts             # 工具函数（格式化文件大小等）
│   │   ├── App.tsx
│   │   └── main.tsx
│   ├── components/ui/               # shadcn/ui 自动生成的组件
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   └── tailwind.config.ts
├── backend/                     # Python FastAPI 后端
│   ├── app/
│   │   ├── main.py              # FastAPI 入口，CORS 配置
│   │   ├── config.py            # 配置（临时目录路径、分页默认值等）
│   │   ├── routers/
│   │   │   └── file_router.py   # 文件相关 API 路由
│   │   ├── services/
│   │   │   ├── file_service.py  # 文件存储与基础操作
│   │   │   ├── text_service.py  # 文本分析（编码检测、统计、搜索）
│   │   │   └── binary_service.py# 二进制处理（Hex分页、Base64、哈希）
│   │   └── models/
│   │       └── schemas.py       # Pydantic 请求/响应模型
│   ├── requirements.txt
│   └── pyproject.toml
```

---

## 五、实施计划

### 第一阶段：项目脚手架

| 步骤 | 内容 | 产出物 |
|---|---|---|
| 1.1 | 使用 Vite 创建 React + TypeScript 项目 | `frontend/` 基础结构 |
| 1.2 | 配置 Tailwind CSS + shadcn/ui | `tailwind.config.ts`, `components/ui/` |
| 1.3 | 创建 FastAPI 项目骨架，配置 Uvicorn | `backend/app/main.py`, `requirements.txt` |
| 1.4 | 配置 CORS 中间件 | 后端允许前端开发端口跨域 |
| 1.5 | 配置 Vite 代理，`/api` 转发到后端 | `vite.config.ts` |
| 1.6 | 创建 types/index.ts，定义 FileInfo 等核心类型 | 类型定义就绪 |
| 1.7 | 创建 services/api.ts，封装 fetch 请求 | API 调用层就绪 |
| 1.8 | 验证联调：前端请求 `/api/health` 获得后端响应 | 联通性确认 |

### 第二阶段：文件导入

| 步骤 | 内容 | 产出物 |
|---|---|---|
| 2.1 | 后端实现 `file_service.save_upload()` + `/api/file/upload` | 上传接口可用 |
| 2.2 | 后端实现 `file_service.download_from_url()` + `/api/file/url` | URL 加载接口可用 |
| 2.3 | 实现后端临时目录管理（启动时创建，会话结束后可手动清理） | `config.py` |
| 2.4 | 前端实现 FileDropZone 组件：拖拽区域 + 点击上传 + 拖拽高亮样式 | 组件可用 |
| 2.5 | FileDropZone 接入上传 API，成功后存储 fileId 到 MainPage 状态 | 上传流程贯通 |
| 2.6 | FileDropZone 增加 URL 输入功能：输入框 + 加载按钮 + 加载中状态 | URL 导入流程贯通 |

### 第三阶段：TXT 文件处理

| 步骤 | 内容 | 产出物 |
|---|---|---|
| 3.1 | 后端 `text_service.detect_encoding()` + `/api/file/{id}/detect-encoding` | 编码检测可用 |
| 3.2 | 后端 `text_service.read_text()` + `/api/file/{id}/text` | 文本读取可用 |
| 3.3 | 后端 `text_service.get_stats()` + `/api/file/{id}/stats` | 统计接口可用 |
| 3.4 | 后端 `text_service.search()` + `/api/file/{id}/search` | 搜索接口可用 |
| 3.5 | 前端实现 TextPreview 组件：加载文本、渲染内容 | 文本展示可用 |
| 3.6 | 前端实现 EncodingSelector 组件：调用检测接口、可选编码列表 | 编码切换可用 |
| 3.7 | 前端实现 TextStatistics 组件：展示行数/字符数/字数 | 统计面板可用 |
| 3.8 | 前端实现 SearchBar 组件：输入框 + 正则开关 + 上下导航 | 搜索 UI 可用 |
| 3.9 | 实现 useHighlight hook：匹配位置 → `<mark>` 包裹 + 活跃项样式 | 高亮渲染可用 |
| 3.10 | 串联：搜索 → 匹配 → 高亮 → 导航 | 搜索全流程贯通 |

### 第四阶段：二进制文件处理

| 步骤 | 内容 | 产出物 |
|---|---|---|
| 4.1 | 后端 `binary_service.read_hex()` + `/api/file/{id}/hex` | Hex 分页接口可用 |
| 4.2 | 后端 `binary_service.get_base64()` + `/api/file/{id}/base64` | Base64 接口可用 |
| 4.3 | 后端 `binary_service.compute_hash()` 集成到 `/api/file/{id}/meta` | 哈希计算集成 |
| 4.4 | 前端实现 HexViewer 组件：三栏布局 + 分页加载 + 上一页/下一页 | Hex 视图可用 |
| 4.5 | 前端实现 Base64Viewer 组件：文本展示 + 复制按钮 | Base64 视图可用 |
| 4.6 | 前端实现 FileMetaInfo 组件：元信息卡片 | 元信息展示可用 |
| 4.7 | MainPage 根据文件类型（TXT / 其他）切换内容区域 | 模式切换贯通 |
