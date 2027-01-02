/**
 * 站点正文内容（中英两套）：既是工具页定位段与常见问题页正文的唯一数据源，
 * 也是构建期生成 `<noscript>` 静态正文与 JSON-LD 结构化数据的来源，
 * 避免同一份文案在多处各写一遍。
 *
 * 页面分工：工具页（`/filelancet/`、`/filelancet/en/`）只保留「定位句 + 格式概览 +
 * 常见问题页入口」；完整正文（七个 H2）由常见问题页（`/filelancet/faq/`、
 * `/filelancet/en/faq/`）承载，`FAQPage` 结构化数据也只挂在常见问题页。
 *
 * 事实来源：`README.md` 的格式表、`frontend/public/about.zh.md` / `about.en.md`，
 * 以及各格式解析器（`backend/app/structure`）实际给出的层级。改动正文即同时改动
 * 页面、noscript 与 JSON-LD，不需要额外同步。
 *
 * 注意：本文件必须保持「纯数据 + 类型」，不引入任何运行时依赖，
 * 因为 `vite.config.ts` 会在 Node 侧直接 import 它来生成静态 HTML。
 */

/**
 * 站点页面标识：正文块里的内部链接按它指认目标页，实际 href 由语言与页面标识解析，
 * 文案里不写死路径（中英两套文案共用同一份页面标识）。
 */
export type ContentPageKey =
  | "tool"
  | "faq"
  | "psd"
  | "cr2"
  | "crw"
  | "tiff"
  | "dng"
  | "arw"
  | "nef"
  | "raf"
  | "jpeg"
  | "png"
  | "gif"
  | "bmp"
  | "pdf"
  | "ai"
  | "cdr"
  | "zip"
  | "rar"
  | "7z"
  | "epub"
  | "text"
  | "signature"

/** 正文块：段落 / 列表 / 分类格式说明 / 问答 / 字段表 / 相关页面 */
export type SiteBlock =
  | { type: "p"; text: string }
  | { type: "ul"; items: string[] }
  | { type: "groups"; groups: SiteFormatGroup[] }
  | { type: "qa"; items: SiteQaItem[] }
  /**
   * 外链清单（格式页末尾的官方规范）：新窗口打开并带 `noopener noreferrer`，
   * 锚文本用来源名称而不是裸 URL。
   */
  | { type: "extern"; items: { name: string; url: string; note: string }[] }
  /** 字段表：`columns` 是表头，`rows` 的每一行长度与表头一致 */
  /**
   * 表格：单元格可以是纯文本，也可以是带 `page` 的行内片段（文件头对照表里格式名与后缀
   * 就链到各自的格式页）。两种写法混用不会影响列宽与行高。
   */
  | { type: "table"; columns: string[]; rows: SiteTableCell[][] }
  /** 相关页面入口：链接文字走文案，href 由页面标识解析 */
  | { type: "links"; items: { page: ContentPageKey; label: string }[] }

/** 行内富文本片段：带 `page` 的片段渲染成站内链接（href 由语言与页面标识解析） */
export type SiteInlinePart = { text: string; page?: ContentPageKey }

/** 表格单元格：纯文本，或一个指向站内某格式页的链接（文件头对照表的格式名与后缀） */
export type SiteTableCell = string | { text: string; page: ContentPageKey }

/** 问答条目：`link` 给出答句末尾指向的站内页面（FAQ JSON-LD 里以锚文本并进答句） */
export interface SiteQaItem {
  q: string
  a: string
  link?: { page: ContentPageKey; label: string }
}

/** 一类格式（图片 / 矢量图 / 压缩包……）及其逐条说明 */
export interface SiteFormatGroup {
  title: string
  items: {
    name: string
    detail: string
    /** 有专属格式介绍页时给出页面标识：此时格式名本身即链接 */
    page?: ContentPageKey
    /**
     * 链接不落在格式名上时用它：格式名保持纯文本，说明之后追加这条锚文本。
     * 「未列出的格式」没有对应格式页，只能挂「文件头（魔数）对照表」。
     */
    linkLabel?: string
  }[]
}

export interface SiteSection {
  id: string
  heading: string
  blocks: SiteBlock[]
}

/** 常见问题页（`faq/`）的 head 引用与页内导航文案 */
export interface SiteFaq {
  /** 常见问题页 canonical（同时用作工具页 noscript 里的入口绝对地址） */
  url: string
  /** 常见问题页 H1 与 noscript 标题 */
  heading: string
  /** 常见问题页底部回到工具页的锚文本 */
  backLink: string
}

export interface SiteLocale {
  /** `<html lang>` 与 JSON-LD `inLanguage` */
  lang: string
  /** 工具页的 canonical / og:url */
  url: string
  /** 工具页 noscript 的 H1（站名 + 定位，与页首 h1 同义） */
  h1: string
  /** 定位句：JSON-LD description 与常见问题页开头引言 */
  summary: string
  /** 工具页概览：四段，一段一行；带 `page` 的片段是站内链接（href 由语言与页面标识解析） */
  overview: SiteInlinePart[][]
  /** 另一语言版本的锚文本（无脚本时 noscript 里的语言切换就是它） */
  otherLangLabel: string
  /** 常见问题页 */
  faq: SiteFaq
  /** 常见问题页正文：七个 H2 与各自内容 */
  sections: SiteSection[]
  /** noscript 末尾：无脚本环境的说明（后面会接 GitHub 链接与备案号） */
  jsNotice: string
}

export const SITE_CONTENT: Record<"zh" | "en", SiteLocale> = {
  zh: {
    lang: "zh-CN",
    url: "https://artozi.com/filelancet/",
    h1: "File Lancet · 文件结构解析与预览",
    summary:
      "File Lancet 是免费在线的文件结构解析与预览工具：把文件按字节拆成可展开的结构树，查看每个字段的偏移、长度与取值，并直接预览图片、PDF、电子书与文本内容。",
    // 工具页概览：四段文案按用户给定逐字照用，链接只落在指定片段上
    overview: [
      [
        {
          text: "File Lancet 是免费在线的文件结构解析与预览工具，能把文件拆成可展开的结构树，查看每个字段的偏移、长度与取值，并直接预览图片、PDF、电子书与文本内容。",
        },
      ],
      [
        {
          text: "怎么判断格式：以文件头（签名 / 魔数）为准，先看内容、再看扩展名，两者不符时以内容为准。详见",
        },
        { text: "文件头（魔数）对照表", page: "signature" },
        { text: "。" },
      ],
      [
        { text: "支持 " },
        { text: "PSD/PSB", page: "psd" },
        { text: "、" },
        { text: "JPEG", page: "jpeg" },
        { text: "、" },
        { text: "TIFF", page: "tiff" },
        { text: "、" },
        { text: "CR2", page: "cr2" },
        { text: "/" },
        { text: "CRW", page: "crw" },
        { text: "、" },
        { text: "DNG", page: "dng" },
        { text: "/" },
        { text: "ARW", page: "arw" },
        { text: "/" },
        { text: "NEF", page: "nef" },
        { text: "/" },
        { text: "RAF", page: "raf" },
        { text: "（RAW）" },
        { text: "、" },
        { text: "PNG", page: "png" },
        { text: "、" },
        { text: "GIF", page: "gif" },
        { text: "、" },
        { text: "BMP", page: "bmp" },
        { text: "、" },
        { text: "PDF", page: "pdf" },
        { text: "、" },
        { text: "EPUB", page: "epub" },
        { text: "、" },
        { text: "ZIP", page: "zip" },
        { text: "、" },
        { text: "RAR", page: "rar" },
        { text: "、" },
        { text: "7z", page: "7z" },
        { text: "、" },
        { text: "AI", page: "ai" },
        { text: "、" },
        { text: "CDR", page: "cdr" },
        { text: " 与 " },
        { text: "JSON/XML/HTML/CSS/MD/TXT", page: "text" },
        {
          text: "；未列出的格式按二进制处理，仍可查看 Hex 与哈希。",
        },
      ],
      [{ text: "更多常见问题与使用说明。", page: "faq" }],
    ],
    otherLangLabel: "English version",
    faq: {
      url: "https://artozi.com/filelancet/faq/",
      heading: "常见问题与使用说明",
      backLink: "返回文件解析工具",
    },
    jsNotice: "正文与交互需要启用 JavaScript；源码公开在",
    sections: [
      {
        id: "what",
        heading: "这是什么",
        blocks: [
          {
            type: "p",
            text: "File Lancet 是一个跑在浏览器里的文件解剖台：把文件拖进页面，先看清它是什么格式、有多大、哈希是多少，再把整份文件按字节拆成一棵可以逐层展开的结构树，确认每个字段落在哪个偏移、占了几个字节、取值是什么。",
          },
          {
            type: "p",
            text: "同一个文件有两种视角。能预览的格式直接渲染内容——图片原样显示，PDF 与 EPUB 按页或按章阅读，Markdown 与纯文本按行分页；需要追到字节层面时再切到结构树或 Hex，两侧用的是同一份数据、同一套偏移。",
          },
          {
            type: "ul",
            items: [
              "所有结论都来自真实字节：结构树的节点、字段取值、Hex 与哈希由后端读取文件本身得出，不靠扩展名猜测。",
              "任意节点都能单独取出自己的字节：图片与 HTML 节点可直接预览，压缩包条目按需解压后继续解析。",
              "文件只在当前会话里存在：上传后落在服务器临时目录，不做持久化，也不会发送给任何第三方。",
              "中英双语界面，两种语言各有独立 URL；单文件上限 100MB。",
            ],
          },
        ],
      },
      {
        id: "formats",
        heading: "支持的文件格式",
        blocks: [
          {
            type: "p",
            text: "下面按类别列出每种格式能看到的层级。表中没有的格式按二进制处理：仍可用 Hex 与 MD5 / SHA256 校验，只是不构建结构树。",
          },
          {
            type: "groups",
            groups: [
              {
                title: "图片",
                items: [
                  {
                    name: "JPG / JPEG",
                    page: "jpeg",
                    detail:
                      "按段展开 SOI、APPn、DQT、SOF、SOS 与扫描数据；APP1 里的 EXIF 继续按 TIFF / IFD 展开到每个标签。",
                  },
                  {
                    name: "PNG",
                    page: "png",
                    detail:
                      "签名之后是 IHDR、PLTE、gAMA、tIME、IDAT、IEND 等块，每块的长度、类型与 CRC 都能单独展开。",
                  },
                  {
                    name: "GIF",
                    page: "gif",
                    detail:
                      "文件头、逻辑屏幕描述符、全局调色板，以及逐帧的图像描述符与图像数据。",
                  },
                  {
                    name: "BMP",
                    page: "bmp",
                    detail:
                      "File Header、DIB Header、调色板与像素数据；位深、压缩方式与图像尺寸在头部字段里可直接对照。",
                  },
                  {
                    name: "TIFF",
                    page: "tiff",
                    detail:
                      "IFD 链与条目逐个展开（标签、类型、数量、取值），条带与瓦片给出偏移和长度。",
                  },
                  {
                    name: "PSD / PSB",
                    page: "psd",
                    detail:
                      "File Header、Color Mode Data、Image Resources（每个资源 ID 带说明）、Layer and Mask Information（图层、通道、混合模式、边界）、Image Data。",
                  },
                  {
                    name: "CR2",
                    page: "cr2",
                    detail:
                      "CR2 文件头加上 TIFF 结构与 RAW IFD，RAW 数据的偏移可以直接定位。",
                  },
                  {
                    name: "CRW",
                    page: "crw",
                    detail: "CIFF 容器与目录项，按层级展开到具体数据块。",
                  },
                  {
                    name: "DNG",
                    page: "dng",
                    detail:
                      "TIFF 容器加 DNG 标签：文件头给出 DNG 版本与唯一机型，SubIFD 展开出 RAW 传感器数据与内嵌 JPEG 预览。",
                  },
                  {
                    name: "ARW",
                    page: "arw",
                    detail:
                      "索尼的 TIFF 容器：相机厂商固定为 SONY，RAW 数据在 SubIFD 里，SR2 私有数据与 MakerNote 只给字节区间。",
                  },
                  {
                    name: "NEF",
                    page: "nef",
                    detail:
                      "尼康的 TIFF 容器：相机厂商为 NIKON CORPORATION，MakerNote 里是拍摄参数与镜头数据，只按字节区间列出。",
                  },
                  {
                    name: "RAF",
                    page: "raf",
                    detail:
                      "富士私有容器：大端定长头给出内嵌 JPEG、CFA 参数表与 CFA 数据三段区间，头部偏移会就地校验目标字节。",
                  },
                ],
              },
              {
                title: "矢量图形",
                items: [
                  {
                    name: "AI",
                    page: "ai",
                    detail:
                      "PostScript 版按 DSC 注释与页面解析；与 PDF 兼容的版本复用 PDF 结构，并可按页渲染预览。",
                  },
                  {
                    name: "CDR",
                    page: "cdr",
                    detail: "RIFF 容器与 cmpr 压缩列表，压缩数据可以继续展开。",
                  },
                ],
              },
              {
                title: "压缩包",
                items: [
                  {
                    name: "ZIP",
                    page: "zip",
                    detail:
                      "本地文件头、中央目录与条目；条目按需解压，解压出的图片、文本与 HTML 还能接着预览和解析。",
                  },
                  {
                    name: "RAR",
                    page: "rar",
                    detail:
                      "RAR 1.5–4.x 与 RAR 5.0 两套头部链逐块展开；存储条目可直接预览，压缩条目只给结构与说明。",
                  },
                  {
                    name: "7z",
                    page: "7z",
                    detail:
                      "签名头、打包流、文件夹与编码器链、文件条目表；被压缩的头部会先解压再列出条目。",
                  },
                ],
              },
              {
                title: "书籍",
                items: [
                  {
                    name: "EPUB",
                    page: "epub",
                    detail:
                      "container.xml → OPF 的 metadata / manifest / spine / guide，加上目录与章节；阅读视图按章分页渲染。",
                  },
                  {
                    name: "PDF",
                    page: "pdf",
                    detail:
                      "交叉引用表或对象流、页面树与页面对象；阅读视图按页渲染，页面尺寸取自 MediaBox。",
                  },
                ],
              },
              {
                title: "结构化文本",
                items: [
                  {
                    name: "JSON",
                    page: "text",
                    detail: "惰性结构树：只展开你看的那一层，大文件不会整篇解析。",
                  },
                  {
                    name: "XML / HTML",
                    page: "text",
                    detail:
                      "元素、属性、文本、注释与 doctype 各成节点；HTML 节点还可以按浏览器渲染预览。",
                  },
                  {
                    name: "CSS",
                    page: "text",
                    detail: "规则、@规则与声明逐条展开。",
                  },
                  {
                    name: "MD",
                    page: "text",
                    detail:
                      "Markdown 整体渲染预览；文件超过 2MB 时降级为源文分页，避免一次性传输与渲染整篇内容。",
                  },
                ],
              },
              {
                title: "纯文本",
                items: [
                  {
                    name: "TXT",
                    page: "text",
                    detail:
                      "自动检测编码并支持手动切换，按行分页，正则搜索高亮命中。",
                  },
                ],
              },
              {
                title: "其它",
                items: [
                  {
                    name: "未列出的格式",
                    page: "signature",
                    linkLabel: "文件头（魔数）对照表",
                    detail:
                      "按二进制处理：Hex 视图与 MD5 / SHA256，不构建结构树。",
                  },
                ],
              },
            ],
          },
        ],
      },
      {
        id: "structure",
        heading: "结构树与字段级解析",
        blocks: [
          {
            type: "p",
            text: "结构树只为能识别的格式构建。根层是格式的主干，往下逐层是段、块、条目与字段，一直展开到单个数值。",
          },
          {
            type: "ul",
            items: [
              "字段级信息：每个节点都给出名称、类型、文件内偏移、大小与取值；字节类字段还能继续展开成数据与 CRC 子项。",
              "惰性加载：子项按需向接口请求，一层一层取；PSD 图层、ZIP 条目、PDF 对象这些体积很大的结构不会一次性铺满页面。",
              "节点级查看：点任意数据节点，会在结构框下方打开节点框，单独给出这段字节的 Hex、预览，以及压缩条目的解压结构。",
              "地址始终以文件开头为基准：节点框里的偏移是文件绝对偏移，而不是节点内的相对位置。",
              "切到别的标签页再切回来，已展开的层级、已加载的分页与滚动位置都会保留。",
            ],
          },
        ],
      },
      {
        id: "hex",
        heading: "HEX 与绝对偏移",
        blocks: [
          {
            type: "p",
            text: "Hex 视图对任何文件都可用，包括结构树解析不了的格式。",
          },
          {
            type: "ul",
            items: [
              "每页固定 16 行，地址是文件内绝对偏移；翻页支持按钮与滚轮。",
              "结构树里的字段与 Hex 共用同一套偏移：看到一个字段的偏移，可以直接在 Hex 里定位到同一处。",
              "节点框的 Hex 会在工具栏标出节点范围（节点内起点 — 终点 / 节点总长），并单独标注对应的文件偏移。",
              "末页不会越界读取，文件尾部不足一行的部分原样展示。",
            ],
          },
        ],
      },
      {
        id: "checks",
        heading: "EXIF、哈希与扩展名校验",
        blocks: [
          {
            type: "p",
            text: "除了结构树，页面还给出几项常用的校验信息，用来判断一份文件「到底是什么」。",
          },
          {
            type: "ul",
            items: [
              "MD5 与 SHA256：上传完成后直接算好，属性区可一键复制。",
              "EXIF：拍摄时间、相机与镜头、曝光参数、GPS（按度分秒展示）逐项列出，XMP、ICC 与 MakerNote 可以展开细看。",
              "扩展名校验：内容类型由文件头识别，与扩展名不符时给出类型告警，避免只凭文件名误判。",
              "基础属性：文件大小、MIME、识别出的内容类型，以及文本文件的行数与字符数。",
            ],
          },
        ],
      },
      {
        id: "faq",
        heading: "常见问题",
        blocks: [
          {
            type: "qa",
            items: [
              {
                q: "怎么判断文件格式？",
                a: "顺序是「先内容、后扩展名」：先读文件开头的签名（魔数）判断内容类型，再看扩展名；两者不一致时以内容为准，并在属性区给出类型告警。JSON、XML、HTML 这类文本没有魔数，改看 BOM、零字节分布与能否按 UTF-8 解码。每种格式的具体签名、偏移与备注在",
                link: { page: "signature", label: "文件头（魔数）对照表" },
              },
              {
                q: "上传的文件会被保存吗？",
                a: "不会。文件只写进服务器临时目录，仅在当前会话内可访问，不做持久化，也不会发送给任何第三方。",
              },
              {
                q: "需要注册或付费吗？",
                a: "不需要。本站免费、无需注册；单文件上限 100MB，超过会直接拒绝。",
              },
              {
                q: "为什么有些文件没有结构树？",
                a: "结构树只对能识别的格式构建。其余格式按二进制处理，仍可以用 Hex 查看字节、用 MD5 / SHA256 做校验。",
              },
              {
                q: "大文件会不会卡住？",
                a: "结构树按层懒加载，Hex 与文本按页取，不会一次性把整份文件塞进页面；单文件仍受 100MB 上限约束。",
              },
              {
                q: "Markdown 为什么有时只显示源文？",
                a: "超过 2MB 的文件会关闭整体渲染，改为源文分页查看，避免一次性传输与渲染整篇内容。",
              },
              {
                q: "文本编码不对怎么办？",
                a: "页面会自动检测编码，也可以在源文工具栏里手动切换，切换后按新编码重新分页。",
              },
            ],
          },
        ],
      },
      {
        id: "disclaimer",
        heading: "免责声明",
        blocks: [
          {
            type: "ul",
            items: [
              "本站仅供个人为学习与研究目的免费使用。",
              "本站不提供任何商业支持，不对分析产生的任何信息的准确性、完整性或安全性负责。",
              "上传的文件仅临时保存在后端服务器的临时目录中，仅在当前会话内可访问，不会发送给任何第三方服务。",
              "请勿上传包含敏感信息的文件。",
            ],
          },
        ],
      },
    ],
  },
  en: {
    lang: "en",
    url: "https://artozi.com/filelancet/en/",
    h1: "File Lancet · File Structure Analysis & Preview",
    summary:
      "File Lancet is a free online file structure workbench: expand a file into a browsable byte-level structure tree with offsets, sizes and values, then preview images, PDFs, ebooks and text in the same page.",
    // 工具页概览：与中文四段同结构、同语序（说明 → 判断依据 + 对照表链接 → 支持格式 → 常见问题）
    overview: [
      [
        {
          text: "File Lancet is a free online file structure analysis and preview tool that expands a file into a structure tree you can drill into, showing the offset, length and value of every field, and previews images, PDFs, ebooks and text in place.",
        },
      ],
      [
        {
          text: "How the format is decided: the file header (signature / magic number) comes first, content before extension, and content wins whenever the two disagree. See the",
        },
        { text: "file signature (magic number) reference", page: "signature" },
        { text: "." },
      ],
      [
        { text: "Supports " },
        { text: "PSD/PSB", page: "psd" },
        { text: ", " },
        { text: "JPEG", page: "jpeg" },
        { text: ", " },
        { text: "TIFF", page: "tiff" },
        { text: ", " },
        { text: "CR2", page: "cr2" },
        { text: "/" },
        { text: "CRW", page: "crw" },
        { text: ", " },
        { text: "DNG", page: "dng" },
        { text: "/" },
        { text: "ARW", page: "arw" },
        { text: "/" },
        { text: "NEF", page: "nef" },
        { text: "/" },
        { text: "RAF", page: "raf" },
        { text: " (RAW)" },
        { text: ", " },
        { text: "PNG", page: "png" },
        { text: ", " },
        { text: "GIF", page: "gif" },
        { text: ", " },
        { text: "BMP", page: "bmp" },
        { text: ", " },
        { text: "PDF", page: "pdf" },
        { text: ", " },
        { text: "EPUB", page: "epub" },
        { text: ", " },
        { text: "ZIP", page: "zip" },
        { text: ", " },
        { text: "RAR", page: "rar" },
        { text: ", " },
        { text: "7z", page: "7z" },
        { text: ", " },
        { text: "AI", page: "ai" },
        { text: ", " },
        { text: "CDR", page: "cdr" },
        { text: " and " },
        { text: "JSON/XML/HTML/CSS/MD/TXT", page: "text" },
        {
          text: "; anything not listed is treated as binary and still gets the hex view and hashes.",
        },
      ],
      [{ text: "More FAQ and usage notes.", page: "faq" }],
    ],
    otherLangLabel: "中文版本",
    faq: {
      url: "https://artozi.com/filelancet/en/faq/",
      heading: "FAQ and guide",
      backLink: "Back to the file analyzer",
    },
    jsNotice: "The content and the tool require JavaScript; the source code is public at",
    sections: [
      {
        id: "what",
        heading: "What this is",
        blocks: [
          {
            type: "p",
            text: "File Lancet is a file anatomy workbench that runs in your browser: drop a file in to see what format it really is, how large it is and what its hashes are, then unfold the whole file into a structure tree you can walk layer by layer — every field with its offset, length and value.",
          },
          {
            type: "p",
            text: "The same file is offered from two angles. Formats we can render are previewed directly — images as they are, PDFs and EPUBs page by page or chapter by chapter, Markdown and plain text with line paging; when you need the bytes, switch to the structure tree or the hex view, which share the same data and the same offsets.",
          },
          {
            type: "ul",
            items: [
              "Every result comes from the real bytes: structure nodes, field values, hex dumps and hashes are read from the file itself instead of being guessed from the extension.",
              "Any node can hand over its own bytes: image and HTML nodes can be previewed, archive entries are decompressed on demand before parsing continues.",
              "Files live only in the current session: uploads land in the server's temporary directory, are never persisted and are not sent to any third party.",
              "The interface is bilingual with a separate URL per language; a single file may be up to 100MB.",
            ],
          },
        ],
      },
      {
        id: "formats",
        heading: "Supported file formats",
        blocks: [
          {
            type: "p",
            text: "Each category below lists what you can actually see. Formats outside the list are treated as binary: hex view plus MD5 / SHA256, without a structure tree.",
          },
          {
            type: "groups",
            groups: [
              {
                title: "Images",
                items: [
                  {
                    name: "JPG / JPEG",
                    page: "jpeg",
                    detail:
                      "Segments are unpacked as SOI, APPn, DQT, SOF, SOS and the scan data; EXIF inside APP1 continues as TIFF / IFD down to each tag.",
                  },
                  {
                    name: "PNG",
                    page: "png",
                    detail:
                      "After the signature come the IHDR, PLTE, gAMA, tIME, IDAT and IEND chunks, each with its own length, type and CRC.",
                  },
                  {
                    name: "GIF",
                    page: "gif",
                    detail:
                      "Header, logical screen descriptor, global colour table, then per-frame image descriptors and image data.",
                  },
                  {
                    name: "BMP",
                    page: "bmp",
                    detail:
                      "File header, DIB header, colour table and pixel data; bit depth, compression and dimensions can be checked against the header fields.",
                  },
                  {
                    name: "TIFF",
                    page: "tiff",
                    detail:
                      "IFD chains and entries are expanded one by one (tag, type, count, value); strips and tiles report their offset and length.",
                  },
                  {
                    name: "PSD / PSB",
                    page: "psd",
                    detail:
                      "File header, colour mode data, image resources (each resource ID carries a description), layer and mask information (layers, channels, blend mode, bounds) and image data.",
                  },
                  {
                    name: "CR2",
                    page: "cr2",
                    detail:
                      "The CR2 header plus the TIFF structure and RAW IFDs, so RAW data offsets can be located directly.",
                  },
                  {
                    name: "CRW",
                    page: "crw",
                    detail:
                      "The CIFF container and its directory entries, expanded down to individual data blocks.",
                  },
                  {
                    name: "DNG",
                    page: "dng",
                    detail:
                      "TIFF container plus DNG tags: the header reports the DNG version and unique camera model, and SubIFDs expand into the RAW sensor data and the embedded JPEG preview.",
                  },
                  {
                    name: "ARW",
                    page: "arw",
                    detail:
                      "Sony's TIFF container: the camera make is SONY, the RAW data lives in a SubIFD, and the SR2 private data and MakerNote are reported as byte ranges only.",
                  },
                  {
                    name: "NEF",
                    page: "nef",
                    detail:
                      "Nikon's TIFF container: the camera make is NIKON CORPORATION, and the MakerNote carrying shooting parameters and lens data is listed as a byte range.",
                  },
                  {
                    name: "RAF",
                    page: "raf",
                    detail:
                      "Fujifilm's private container: a big-endian fixed-length header gives the embedded JPEG, CFA header and CFA data ranges, with header offsets checked against the bytes they point at.",
                  },
                ],
              },
              {
                title: "Vector graphics",
                items: [
                  {
                    name: "AI",
                    page: "ai",
                    detail:
                      "PostScript-based files are parsed through DSC comments and pages; PDF-compatible files reuse the PDF structure and can be rendered page by page.",
                  },
                  {
                    name: "CDR",
                    page: "cdr",
                    detail:
                      "RIFF container with the cmpr compressed list; compressed payloads can be expanded further.",
                  },
                ],
              },
              {
                title: "Archives",
                items: [
                  {
                    name: "ZIP",
                    page: "zip",
                    detail:
                      "Local file headers, the central directory and its entries; entries are decompressed on demand, and the resulting images, text or HTML can be previewed and parsed in turn.",
                  },
                  {
                    name: "RAR",
                    page: "rar",
                    detail:
                      "Both the RAR 1.5–4.x and the RAR 5.0 header chains are walked block by block; stored entries can be previewed while compressed ones report readable notes.",
                  },
                  {
                    name: "7z",
                    page: "7z",
                    detail:
                      "Signature and start headers, packed streams, folders and coder chains, the file table; a compressed header is decoded before the entries are listed.",
                  },
                ],
              },
              {
                title: "Books",
                items: [
                  {
                    name: "EPUB",
                    page: "epub",
                    detail:
                      "container.xml → OPF metadata / manifest / spine / guide, plus the table of contents and chapters; the reader renders chapter by chapter with page breaks.",
                  },
                  {
                    name: "PDF",
                    page: "pdf",
                    detail:
                      "Cross-reference table or object streams, page tree and page objects; the reader renders page by page, with page size taken from the MediaBox.",
                  },
                ],
              },
              {
                title: "Structured text",
                items: [
                  {
                    name: "JSON",
                    page: "text",
                    detail:
                      "A lazy structure tree: only the level you open is parsed, so large files are never loaded whole.",
                  },
                  {
                    name: "XML / HTML",
                    page: "text",
                    detail:
                      "Elements, attributes, text, comments and doctype each become a node; HTML nodes can also be previewed as the browser renders them.",
                  },
                  {
                    name: "CSS",
                    page: "text",
                    detail: "Rules, at-rules and declarations, expanded entry by entry.",
                  },
                  {
                    name: "MD",
                    page: "text",
                    detail:
                      "Full Markdown rendering; files above 2MB fall back to paged source text to avoid transferring and rendering the whole document.",
                  },
                ],
              },
              {
                title: "Plain text",
                items: [
                  {
                    name: "TXT",
                    page: "text",
                    detail:
                      "Encoding is detected automatically and can be switched manually; text is paged by line and regex search highlights every match.",
                  },
                ],
              },
              {
                title: "Other",
                items: [
                  {
                    name: "Anything not listed",
                    page: "signature",
                    linkLabel: "File signature (magic number) reference",
                    detail:
                      "Treated as binary: hex view plus MD5 / SHA256, without a structure tree.",
                  },
                ],
              },
            ],
          },
        ],
      },
      {
        id: "structure",
        heading: "Structure tree and field-level parsing",
        blocks: [
          {
            type: "p",
            text: "A structure tree is built only for recognised formats. The root level is the format's backbone; below it come segments, chunks, entries and fields, down to individual values.",
          },
          {
            type: "ul",
            items: [
              "Field-level detail: every node reports its name, type, offset in the file, size and value; byte fields expand further into data and CRC children.",
              "Lazy loading: children are requested on demand, one level at a time, so heavy structures such as PSD layers, ZIP entries or PDF objects never flood the page.",
              "Node-level inspection: clicking any data node opens a panel below the tree with the hex dump of those bytes, a preview, and the decompressed structure for archive entries.",
              "Addresses are always relative to the start of the file: offsets in the node panel are absolute file offsets, not positions inside the node.",
              "Switching tabs and coming back keeps the expanded levels, loaded pages and scroll position.",
            ],
          },
        ],
      },
      {
        id: "hex",
        heading: "HEX and absolute offsets",
        blocks: [
          {
            type: "p",
            text: "The hex view works for every file, including formats without a structure tree.",
          },
          {
            type: "ul",
            items: [
              "Sixteen rows per page with the absolute offset of each row; paging works with buttons and with the wheel.",
              "Structure fields and the hex view share one offset space: an offset seen in the tree can be located at the same place in the hex dump.",
              "The node panel marks the node range in its toolbar (start — end inside the node / total node length) and states the corresponding file offset.",
              "The last page never reads past the end; a partial final row is shown as is.",
            ],
          },
        ],
      },
      {
        id: "checks",
        heading: "EXIF, hashes and extension checks",
        blocks: [
          {
            type: "p",
            text: "Besides the structure tree, the page reports a few checks that help answer what a file really is.",
          },
          {
            type: "ul",
            items: [
              "MD5 and SHA256: computed right after the upload and copyable from the properties panel.",
              "EXIF: capture time, camera and lens, exposure settings and GPS (shown in degrees, minutes and seconds), with XMP, ICC and MakerNote available for a closer look.",
              "Extension check: the content type comes from the file header, so a mismatch raises a type warning instead of trusting the file name.",
              "Basic properties: file size, MIME type, the detected content type, and line and character counts for text files.",
            ],
          },
        ],
      },
      {
        id: "faq",
        heading: "Frequently asked questions",
        blocks: [
          {
            type: "qa",
            items: [
              {
                q: "How to tell what format a file is",
                a: "Content first, extension second: read the signature (magic number) at the start of the file to decide the content type, then compare it with the extension. When the two disagree, the content wins and the properties panel raises a type warning. Text formats such as JSON, XML and HTML have no magic number, so a BOM, the NUL-byte distribution and whether the bytes decode as UTF-8 are used instead. Per-format signatures, offsets and notes are in",
                link: { page: "signature", label: "the file signature reference" },
              },
              {
                q: "Are uploaded files stored?",
                a: "No. Files are written to the server's temporary directory and are reachable only within the current session; nothing is persisted and nothing is sent to a third party.",
              },
              {
                q: "Do I need an account or a payment?",
                a: "No. The tool is free and requires no registration; a single file may be up to 100MB and larger files are rejected.",
              },
              {
                q: "Why does a file have no structure tree?",
                a: "A structure tree is built only for recognised formats. Everything else is treated as binary and can still be inspected in the hex view and verified with MD5 / SHA256.",
              },
              {
                q: "Will large files freeze the page?",
                a: "The tree loads one level at a time, and hex and text are fetched page by page, so the whole file is never pushed into the page at once; the 100MB upload cap still applies.",
              },
              {
                q: "Why is Markdown sometimes shown as source only?",
                a: "Files above 2MB skip full rendering and fall back to paged source text, avoiding a one-shot transfer and render of the whole document.",
              },
              {
                q: "What if the detected encoding is wrong?",
                a: "Switch it manually in the source toolbar; the text is then re-paged with the encoding you picked.",
              },
            ],
          },
        ],
      },
      {
        id: "disclaimer",
        heading: "Disclaimer",
        blocks: [
          {
            type: "ul",
            items: [
              "This site is free for personal study and research use only.",
              "No commercial support is provided, and no warranty is given for the accuracy, completeness or safety of any information produced by the analysis.",
              "Uploaded files are kept only in the backend server's temporary directory and are reachable only within the current session; they are never sent to any third-party service.",
              "Do not upload files containing sensitive information.",
            ],
          },
        ],
      },
    ],
  },
}
