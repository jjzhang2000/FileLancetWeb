/**
 * 格式介绍页（SEO 长尾内容页）正文数据：PSD / PSB、CR2、文件头对照表，中英各一套。
 *
 * 与 `site.ts` 的分工：`site.ts` 是工具页与常见问题页的正文（讲「这工具能做什么」），
 * 本文件是格式页的正文（讲「这个格式本身是什么结构」），两处不复制整段。
 *
 * 事实来源（不写解析器做不到的事）：
 * - `backend/app/structure/adapters/psd.py`：26 字节文件头字段与顺序、三段长度前缀的
 *   宽度（PSB 的图层与蒙版段为 8 字节）、`8BIM` 资源块结构、已解析的资源 ID 与字段、
 *   图层记录布局、通道 ID 表、图像数据压缩方式与 RLE 行字节数表、扫描上限 500/500/200；
 * - `cr2.py` + `tiff.py`：CR2 头 16 字节布局、IFD 与 12 字节条目、子 IFD 标签、
 *   条带/瓦片标签、内嵌 JPEG 标签、RAW IFD 改名与内嵌 JPEG 提示；
 * - `crw.py`：CIFF 头（26 字节、`HEAPCCDR` / `HEAPJPGM`）、堆区与目录（2 字节记录数 +
 *   每条 10 字节）、标签位（0x4000 内联 / 0x8000 损坏 / 0x28·0x30 子目录）、记录上限；
 * - `registry.py` 的 `signatures` 与 `file_service.py` 的内容检测（filetype + 文本嗅探，
 *   只读开头 8 KB）；
 * - `.trae/documents/structure-field-audit.md` 2.5 / 2.6 与 `design.md` 第五章。
 *
 * 注意：与 `site.ts` 一样必须保持「纯数据 + 类型」，`vite.config.ts` 会在 Node 侧直接
 * import 它来生成 `<noscript>` 静态正文与相关页面的绝对地址。
 */

// `vite.config.ts` 所在的 tsconfig.node 用 nodenext 解析，相对导入必须带扩展名，
// 因此这里显式写到 `.ts`（应用侧 tsconfig 同样允许导入扩展名）。
import type { ContentPageKey } from "./site.ts"
import type { FormatFamilyContent, FormatPageContent, FormatPageId } from "./formats-types.ts"
import { IMAGE_FORMATS } from "./formats-images.ts"
import { RAW_FORMATS } from "./formats-raw.ts"
import { DOC_FORMATS } from "./formats-docs.ts"
import { ARCHIVE_FORMATS } from "./formats-archive.ts"
import { TEXT_FORMATS } from "./formats-text.ts"

export type { FormatPageContent, FormatPageId } from "./formats-types.ts"

export interface FormatLocaleContent {
  /** 本语言下各页面的绝对地址：noscript、JSON-LD 与相关页面链接共用 */
  urls: Record<ContentPageKey, string>
  /** 全部格式页正文；`BASE_CONTENT` 是第一批三页，其余按家族模块合并进来 */
  pages: Record<FormatPageId, FormatPageContent>
}

/** 页面标识 → 绝对地址（构建期生成 noscript 时用，纯函数无依赖） */
export function pageAbsoluteUrl(
  locale: "zh" | "en",
  page: ContentPageKey
): string {
  return FORMAT_CONTENT[locale].urls[page]
}

/**
 * 第一批三页（PSD / PSB、CR2、文件头对照表）的原始数据；
 * 其余格式按家族拆在 `formats-*.ts`，在文件末尾合并成完整的 `FORMAT_CONTENT`。
 */
const BASE_CONTENT: Record<
  "zh" | "en",
  {
    urls: Record<ContentPageKey, string>
    pages: Partial<Record<FormatPageId, FormatPageContent>>
  }
> = {
  zh: {
    urls: {
      tool: "https://artozi.com/filelancet/",
      faq: "https://artozi.com/filelancet/faq/",
      psd: "https://artozi.com/filelancet/formats/psd/",
      cr2: "https://artozi.com/filelancet/formats/cr2/",
      crw: "https://artozi.com/filelancet/formats/crw/",
      tiff: "https://artozi.com/filelancet/formats/tiff/",
      dng: "https://artozi.com/filelancet/formats/dng/",
      arw: "https://artozi.com/filelancet/formats/arw/",
      nef: "https://artozi.com/filelancet/formats/nef/",
      raf: "https://artozi.com/filelancet/formats/raf/",
      jpeg: "https://artozi.com/filelancet/formats/jpeg/",
      png: "https://artozi.com/filelancet/formats/png/",
      gif: "https://artozi.com/filelancet/formats/gif/",
      bmp: "https://artozi.com/filelancet/formats/bmp/",
      pdf: "https://artozi.com/filelancet/formats/pdf/",
      ai: "https://artozi.com/filelancet/formats/ai/",
      cdr: "https://artozi.com/filelancet/formats/cdr/",
      zip: "https://artozi.com/filelancet/formats/zip/",
      rar: "https://artozi.com/filelancet/formats/rar/",
      "7z": "https://artozi.com/filelancet/formats/7z/",
      epub: "https://artozi.com/filelancet/formats/epub/",
      text: "https://artozi.com/filelancet/formats/text/",
      signature: "https://artozi.com/filelancet/file-signature/",
    },
    pages: {
      psd: {
        heading: "PSD / PSB 文件结构",
        lead: "PSD 是 Photoshop 的原始文档格式：26 字节定长文件头之后，是颜色模式数据、图像资源、图层与蒙版信息三段（各自带一个长度字段）再加一段图像数据。图层数、每层的边界与混合模式、每个通道的压缩方式与字节区间都写在文件里，不打开 Photoshop 也能逐项读出来。",
        sections: [
          {
            id: "what",
            heading: "这是什么",
            blocks: [
              {
                type: "p",
                text: "PSD 以 `8BPS` 开头，紧跟一个定长头声明画布尺寸、位深与颜色模式；其后依次是颜色模式数据、图像资源、图层与蒙版信息、图像数据，前三段各自带一个长度字段写明自己有多少字节，图像数据则一直延伸到文件末尾。只要顺着长度字段往前推，就能在不碰像素的前提下把整份文档切成互不重叠的区间——结构树能逐层展开，靠的就是这套显式长度。",
              },
              {
                type: "p",
                text: "PSB 是同一格式的大文件版本：签名不变，偏移 4 的版本号变成 2，画布与图层上限从 30000 px / 8000 图层提到 300000 px / 30000 图层。两者的层级完全一样，差别只在长度字段的宽度。",
              },
              {
                type: "ul",
                items: [
                  "文件头定长 26 字节，字段位置固定：先看宽、高、位深、颜色模式这四个数。",
                  "资源块是 `8BIM` + 数字资源 ID 的自描述序列，分辨率、ICC、XMP 与缩略图都住在这一段。",
                  "图层记录含边界、混合模式、不透明度、剪贴标记与通道表；通道数据全部跟在记录区之后。",
                  "图像数据只有一段：先 2 字节压缩方式，再按压缩方式给行字节数表与扫描行。",
                ],
              },
            ],
          },
          {
            id: "header",
            heading: "文件头字段（26 字节）",
            blocks: [
              {
                type: "p",
                text: "文件头的字段位置是固定的。前 4 个字节不是 `8BPS` 就不是 PSD，工具会直接给出可读错误，而不是拿错误偏移硬解下去。",
              },
              {
                type: "table",
                columns: ["字段", "偏移", "长度", "取值 / 含义"],
                rows: [
                  ["Signature", "0", "4 B", "`38 42 50 53`（ASCII `8BPS`）"],
                  [
                    "Version",
                    "4",
                    "2 B",
                    "1 = PSD（上限 30000 px / 8000 图层）；2 = PSB（上限 300000 px / 30000 图层）",
                  ],
                  ["Reserved", "6", "6 B", "保留区，规范要求全 0"],
                  ["Channels", "12", "2 B", "通道数（含 Alpha 通道）"],
                  ["Height", "14", "4 B", "画布高度，像素"],
                  ["Width", "18", "4 B", "画布宽度，像素"],
                  ["Depth", "22", "2 B", "位深：1 / 8 / 16 / 32"],
                  [
                    "Color mode",
                    "24",
                    "2 B",
                    "0 位图 / 1 灰度 / 2 索引色 / 3 RGB / 4 CMYK / 7 多通道 / 8 双色调 / 9 Lab；位深另由 Depth 字段给出（灰度 16 位仍是 1 + 16）",
                  ],
                ],
              },
            ],
          },
          {
            id: "sections",
            heading: "文件头之后：三段长度前缀 + 图像数据",
            blocks: [
              {
                type: "p",
                text: "长度字段本身占字节，所以每段的起点在长度字段之后。声明长度超出文件末尾时，工具把区间夹到文件末尾并标「截断」，不会按错误偏移继续下钻。",
              },
              {
                type: "table",
                columns: ["段", "长度字段", "内容"],
                rows: [
                  [
                    "Color Mode Data",
                    "4 B（PSD 与 PSB 相同）",
                    "只有索引色模式才真正有内容：每 3 字节一个调色板颜色；其它模式长度为 0",
                  ],
                  ["Image Resources", "4 B", "`8BIM` 资源块序列，见下一节"],
                  [
                    "Layer and Mask Information",
                    "4 B（PSB 为 8 B）",
                    "Layer Info（图层记录与通道）→ Global Layer Mask → 附加信息块",
                  ],
                  [
                    "Image Data",
                    "无（到文件末尾）",
                    "2 字节压缩方式 + 压缩后的像素数据",
                  ],
                ],
              },
            ],
          },
          {
            id: "resources",
            heading: "资源块与图层记录",
            blocks: [
              {
                type: "p",
                text: "图像资源是 PSD 里最像「小文件系统」的一段：每个资源自带签名、数字 ID、Pascal 名称与长度，跳过长度就到下一个。因此整段可以在不读缩略图与 ICC 数据的前提下扫完。",
              },
              {
                type: "table",
                columns: ["字段", "长度", "说明"],
                rows: [
                  [
                    "Signature",
                    "4 B",
                    "`8BIM`；适配器同时接受 `MeSa` / `AgHg` / `PHUT` / `DCSR` 这几种历史签名",
                  ],
                  [
                    "Resource ID",
                    "2 B",
                    "资源类型：1005 分辨率、1009 背景色、1016 版权标志、1021 ICC、1058 缩略图、1060 XMP……",
                  ],
                  ["Name", "变长", "Pascal 字符串（1 字节长度 + 文本），整段补齐到偶数"],
                  ["Size", "4 B", "数据区字节数"],
                  ["Data", "Size", "数据区，同样补齐到偶数"],
                ],
              },
              {
                type: "ul",
                items: [
                  "1005 分辨率信息是 2 个 16.16 定点数（水平、垂直）加 4 个 u16 单位字段，共 16 字节，直接折成 dpi 或 ppcm。",
                  "1015 / 1028 / 1036 / 1058 缩略图是 28 字节头 + 图像数据：格式（1 = JPEG）、宽、高、每行字节、总大小、压缩后大小、位深、平面数共 8 个字段。",
                  "1016 版权标志只有 1 字节，1057 版本信息是 u32 + 1 字节合并标记 + 两段 Unicode 字符串。",
                  "图层记录开头 16 字节是四条 i32 边界（上、左、下、右），随后是通道数、每通道 2 字节 ID + 长度（PSB 下长度是 8 字节）、4 字节混合模式签名 + 4 字节键、1 字节不透明度与 1 字节剪贴标记。",
                ],
              },
            ],
          },
          {
            id: "in-tool",
            heading: "在工具里能看到什么",
            blocks: [
              {
                type: "p",
                text: "上传一份 PSD 后，结构树的根层就是「文件头 + 四段」这五个节点，往下每一层都对应当前这一段的一层真实结构：",
              },
              {
                type: "ul",
                items: [
                  "File Header：8 个字段各给偏移、长度与取值，描述行汇总成「宽 × 高 · 位深 · 颜色模式 · 通道数」。",
                  "Image Resources：每个资源是一个 `0x03E8` 这样的节点，描述带资源 ID 的名称；已知 ID 继续展开成字段，其余只给字节区间与 Hex。",
                  "Layer and Mask Information → Layer Info → 图层：边界、混合模式（含不透明度与剪贴标记）、各通道数据、附加信息块（`luni` 图层名、`lyid` 图层 ID、`lsct` 分节类型）。",
                  "通道 ID 翻译成「透明通道 / 用户蒙版 / 真实用户蒙版 / 红·青 / 绿·洋红 / 蓝·黄 / 黑·Alpha」，并给该通道的压缩方式。",
                  "Image Data：先给压缩方式（原始 / RLE / ZIP 无预测 / ZIP 带预测）；RLE 时再给行字节数表与扫描行数据两个区间。",
                ],
              },
              {
                type: "p",
                text: "每个节点都能单独打开节点框，里面的偏移是文件绝对偏移，和 Hex 视图指的是同一处字节。",
              },
            ],
          },
          {
            id: "neighbors",
            heading: "PSD、PSB 与相邻格式的差异",
            blocks: [
              {
                type: "ul",
                items: [
                  "PSD 与 PSB：签名都是 `8BPS`，靠偏移 4 的版本号区分。PSB 把图层与蒙版段长度、Layer Info 长度、图层附加数据长度、通道数据长度、蒙版与混合范围长度、附加信息块长度全部扩到 8 字节；颜色模式段与图像资源段仍是 4 字节，RLE 的行字节数从 2 字节变 4 字节。",
                  "PSD 与 TIFF：TIFF 用 12 字节条目数组（标签、类型、数量、值或偏移）组成 IFD 链，读的时候要跟着偏移表跳；PSD 用固定位置的长度字段顺序推进，不需要跳表。",
                  "PSD 与 PNG：PNG 每块是「4 字节长度 + 4 字节 ASCII 块名 + 数据 + 4 字节 CRC」；PSD 的资源块签名是 `8BIM`、ID 是数字，含义必须查表。",
                  "扩展名与内容：Photoshop 也能存 TIFF / JPEG / PNG，那些文件按各自的格式解析，不会因为来自 Photoshop 就套上 PSD 结构。",
                ],
              },
            ],
          },
          {
            id: "limits",
            heading: "本站解析的边界",
            blocks: [
              {
                type: "ul",
                items: [
                  "文字引擎（`Txt2`）、文字图层数据（`TySh`）、矢量蒙版（`vmsk` / `vsms`）、图层效果（`lfx2`）、路径数据（`pths`）只给字节节点，不解释内部语义。",
                  "资源表里没有的 ID 只给名称位置与裸字节；ICC、XMP 这类大块按需读取，不整段塞进结构树。",
                  "为避免超大文件拖死首屏，单次最多扫 500 个资源、500 个图层、200 个附加信息块，超出即停止并标「截断」。",
                  "像素数据不解码：结构树只给偏移、长度与 Hex，不做 PSD 渲染。",
                ],
              },
            ],
          },
          {
            id: "related",
            heading: "相关页面",
            blocks: [
              {
                type: "links",
                items: [
                  { page: "tool", label: "上传 PSD，在结构树里逐层展开" },
                  { page: "cr2", label: "CR2 文件结构：TIFF 容器与私有 IFD" },
                  { page: "signature", label: "文件头（魔数）对照表" },
                  { page: "faq", label: "常见问题与使用说明" },
                ],
              },
            ],
          },
        ],
      },
      cr2: {
        heading: "CR2 文件结构",
        lead: "CR2（Canon RAW 2）没有另造容器：前 8 字节就是 TIFF 的文件头，偏移 8 起多出 8 个字节声明自己是佳能 RAW，再往里是 TIFF 的 IFD 链与一个私有的 RAW IFD。看懂它，等于同时看懂了 TIFF 与 EXIF。",
        sections: [
          {
            id: "what",
            heading: "这是什么",
            blocks: [
              {
                type: "p",
                text: "CR2 由 TIFF 6.0 扩展而来：开头 8 字节与普通 TIFF 完全一致（字节序标记、魔数 42、IFD0 偏移），从偏移 8 开始写入 `CR`、主次版本号，以及 CR2 私有 IFD 的绝对偏移。真正的大块 RAW 数据放在私有 IFD 的条带里；普通 IFD 链负责缩略图、EXIF 与拍摄参数。",
              },
              {
                type: "p",
                text: "值得拆开看的原因是：RAW 数据的偏移与长度写在 IFD 条目里，而不是固定位置，同一台相机的不同拍摄可能给出不同的条带切分。把这几项读出来，才能解释「为什么这个文件 25 MB，而能直接看的预览只有 1.4 MB」。",
              },
            ],
          },
          {
            id: "header",
            heading: "CR2 文件头（16 字节）",
            blocks: [
              {
                type: "p",
                text: "前 8 字节是 TIFF 头，后 8 字节是 CR2 自己的标记与私有 IFD 指针。偏移 8 不是 `CR` 时，工具会明确说「TIFF 结构有效但缺少 CR2 版本标记」，而不是继续按 CR2 猜结构。",
              },
              {
                type: "table",
                columns: ["字段", "偏移", "长度", "取值 / 含义"],
                rows: [
                  ["字节序", "0", "2 B", "`49 49`（II，小端）或 `4D 4D`（MM，大端）"],
                  ["魔数", "2", "2 B", "`2A 00` 或 `00 2A` = 42，TIFF 6.0"],
                  ["IFD0 偏移", "4", "4 B", "第一个 IFD 相对文件开头的绝对偏移；注册表签名要求它是 16（IFD0 紧接 16 字节头）"],
                  ["CR2 标记", "8", "2 B", "`43 52`（`CR`）"],
                  ["主版本", "10", "1 B", "格式注册表的签名要求 `02`"],
                  ["次版本", "11", "1 B", "次要版本标记；格式注册表的签名只校验主版本"],
                  ["RAW IFD 偏移", "12", "4 B", "CR2 私有 IFD（RAW 数据所在）的绝对偏移"],
                ],
              },
            ],
          },
          {
            id: "ifd",
            heading: "IFD 与条目：12 字节一条",
            blocks: [
              {
                type: "p",
                text: "IFD 是 TIFF 的索引单元：2 字节条目数，随后每条 12 字节，末尾 4 字节指向下一个 IFD。值总长不超过 4 字节时直接内联在条目里，超过时这 4 字节是一个偏移。",
              },
              {
                type: "table",
                columns: ["字段", "长度", "说明"],
                rows: [
                  ["Entry count", "2 B", "本 IFD 的条目数"],
                  [
                    "Tag",
                    "2 B",
                    "标签号决定含义：0x0100 宽 / 0x0101 高 / 0x0103 压缩 / 0x0111 条带偏移 / 0x0117 条带字节数 / 0x0201 内嵌 JPEG 偏移 / 0x0202 长度 / 0x8769 ExifIFD / 0x8825 GPS",
                  ],
                  [
                    "Type",
                    "2 B",
                    "1 BYTE、2 ASCII、3 SHORT、4 LONG、5 RATIONAL、6 SBYTE、7 UNDEFINED、8 SSHORT、9 SLONG、10 SRATIONAL、11 FLOAT、12 DFLOAT、13 IFD",
                  ],
                  ["Count", "4 B", "元素个数"],
                  ["Value / Offset", "4 B", "值总长 ≤ 4 B 时内联，否则为相对文件开头的偏移"],
                  ["Next IFD", "4 B", "下一个 IFD 的偏移，0 表示链结束"],
                ],
              },
              {
                type: "ul",
                items: [
                  "ExifIFD（0x8769）、GPS IFD（0x8825）、Interop IFD（0xA005）是子 IFD，工具会把它们各自展开成节点。",
                  "条带（0x0111 配 0x0117）与瓦片（0x0144 配 0x0145）成对出现：前者给偏移、后者给字节数，缺一组时只能标「长度未知」。",
                ],
              },
            ],
          },
          {
            id: "in-tool",
            heading: "在工具里能看到什么",
            blocks: [
              {
                type: "ul",
                items: [
                  "根层第一个节点是 CR2 Header，描述直接给出「小端 · TIFF 6.0 · CR2 2.0 · IFD0 @ 0x… · RAW IFD @ 0x…」。",
                  "随后是 IFD 链：IFD0、ExifIFD、GPS IFD、Interop IFD、IFD1……；私有 IFD 命中链上某一页时改名成「CR2 私有 IFD」并补上 RAW 数据的条带总字节与内嵌 JPEG 原图字节，不在链上时单独补一个同名节点。",
                  "普通 IFD 的描述会补一句「内嵌 JPEG 缩略图 N B」：偏移与长度取自 0x0201 / 0x0202，越界或为 0 时不写这句。",
                  "条目节点是 `0x0100` 这样的标签号，描述形如「ImageWidth: LONG ×1 = 6000」；展开后是 Tag 与 Value 两个字节节点，条带偏移条目还会展开出 Strip 0、Strip 1…… 的数据区。",
                  "条目值按类型格式化：SHORT / LONG 列数值，RATIONAL 折成小数，ASCII 去掉尾零，GPS 坐标补出度分秒。",
                ],
              },
              {
                type: "p",
                text: "图片预览 Tab 不交给浏览器解码：后端在 IFD0 / IFD1 等非私有 IFD 里找最大的完整内嵌 JPEG（校验 SOI / EOI）后下发，因此私有 IFD 里的原始条带不会被当成预览图。",
              },
            ],
          },
          {
            id: "neighbors",
            heading: "CR2 与 TIFF 的关系",
            blocks: [
              {
                type: "p",
                text: "CR2 就是 TIFF 容器的佳能扩展：前 8 个字节与 TIFF 完全一致，偏移 8 起才是 `CR` 标记、CR2 版本与私有 RAW IFD 偏移；IFD 机制、12 字节条目与条带标签全部直接沿用 TIFF。",
              },
              {
                type: "table",
                columns: ["格式", "容器", "文件头特征", "结构单元"],
                rows: [
                  [
                    { text: "TIFF", page: "tiff" },
                    "TIFF 6.0",
                    "`II 2A 00` / `MM 00 2A` 加 IFD0 偏移",
                    "IFD 链与 12 字节条目",
                  ],
                  [
                    { text: "CR2", page: "cr2" },
                    "TIFF 6.0 + CR2 扩展",
                    "前 8 字节同 TIFF；偏移 8 起是 `CR`、版本与 RAW IFD 偏移",
                    "IFD 链 + 私有 RAW IFD",
                  ],
                ],
              },
              {
                type: "ul",
                items: [
                  "扩展名决定走哪条路：`.cr2` 且内容检测为 TIFF / Canon CR2 时按 CR2 解析，`.tif` / `.tiff` 仍按 TIFF 解析；把 `.cr2` 改名成 `.tif`，私有 IFD 就不会出现在结构树里。",
                  "内嵌 JPEG 的位置：CR2 在内嵌 JPEG 标签或 Compression=6 的条带里；RAW 本身不是浏览器能直接解码的格式，预览都靠内嵌 JPEG。",
                ],
              },
            ],
          },
          {
            id: "limits",
            heading: "本站解析的边界",
            blocks: [
              {
                type: "ul",
                items: [
                  "BigTIFF（魔数 43、64 位偏移）不在支持范围：CR2 的签名要求 TIFF 6.0 的魔数 42，签名对不上时结构树不会构建，只能看 Hex。",
                  "MakerNote 是厂商私有数据，结构树里按 UNDEFINED 给 Hex；属性区的 MakerNote 解析是另一条路径。",
                  "RAW 像素不解码，只给条带的偏移、字节数与 Hex。",
                  "CR3 是 ISO BMFF 容器，与 CR2 不是一回事，不在支持范围。",
                ],
              },
            ],
          },
          {
            id: "related",
            heading: "相关页面",
            blocks: [
              {
                type: "links",
                items: [
                  { page: "tool", label: "上传 CR2，在结构树里展开 IFD 与条带" },
                  { page: "psd", label: "PSD / PSB 文件结构" },
                  { page: "signature", label: "文件头（魔数）对照表" },
                  { page: "faq", label: "常见问题与使用说明" },
                ],
              },
            ],
          },
        ],
      },
      signature: {
        heading: "文件头（魔数）对照表",
        lead: "文件头是文件开头固定位置的几个字节，通常叫魔数（magic number）。它比扩展名可靠：扩展名可以随手改，魔数改了文件就打不开。这张表列的是本站真正能识别的签名——能建结构树的格式列到字节级，其余只做内容类型判定。",
        sections: [
          {
            id: "what",
            heading: "这张表怎么用",
            blocks: [
              {
                type: "p",
                text: "本站的类型判定分两步：先按扩展名推一个 MIME，再读文件头做内容检测——先按魔数表猜类型，猜不出时才读开头 8 KB 做文本嗅探。两者分属「文本 / 二进制」不同族，或同属图片但具体格式不同时，属性区给出「扩展名与内容不符」的告警。声明了签名的格式只有在签名对得上时才构建结构树，改过名的文件不会得到一份错位的结构。",
              },
              {
                type: "p",
                text: "下表里的偏移都相对文件开头的字节位置，多数格式是 0。签名校验只读开头 16 字节（表里最长的 CRW 签名占 14 字节），所以签名必须落在这一小段里。十六进制按文件里的原始字节顺序给出（例如 `II` 说明写入方用的是小端），空格只是分隔可读性。",
              },
            ],
          },
          {
            id: "binary",
            heading: "二进制格式的签名",
            blocks: [
              {
                type: "table",
                columns: ["格式", "扩展名", "文件头十六进制", "偏移", "备注"],
                rows: [
                  [
                    { text: "JPEG", page: "jpeg" },
                    ".jpg .jpeg .jpe .jfif",
                    "FF D8",
                    "0",
                    "SOI；EXIF 在 APP1 段里按 TIFF / IFD 继续展开",
                  ],
                  [
                    { text: "TIFF", page: "tiff" },
                    ".tif .tiff",
                    "49 49 2A 00（小端）/ 4D 4D 00 2A（大端）",
                    "0",
                    "魔数 42；BigTIFF 用 43，不是登记的签名，因此不给结构树",
                  ],
                  [
                    { text: "CR2", page: "cr2" },
                    ".cr2",
                    "49 49 2A 00 10 00 00 00 43 52 02",
                    "0",
                    "前 8 字节与 TIFF 相同，且 IFD0 偏移固定为 16（`10 00 00 00`）；偏移 8 起是 `CR` + 版本 `02`；大端文件对应 `4D 4D 00 2A 00 00 00 10 43 52 02`",
                  ],
                  [
                    { text: "CRW", page: "crw" },
                    ".crw",
                    "49 49 1A 00 00 00 48 45 41 50 43 43 44 52",
                    "0",
                    "`II` + 头长度 26（0x1A）+ `HEAPCCDR`；JPEG 变体是 `HEAPJPGM`",
                  ],
                  [
                    { text: "DNG", page: "dng" },
                    ".dng",
                    "49 49 2A 00（小端）/ 4D 4D 00 2A（大端）",
                    "0",
                    "与 TIFF 完全同签名：扩展名为 .dng 且 IFD0 带 0xC612（DNG 版本）时才按 DNG 解析，SubIFD 与 DNG 私有标签一并展开；.tif / .tiff 仍按 TIFF 解析",
                  ],
                  [
                    { text: "ARW", page: "arw" },
                    ".arw",
                    "49 49 2A 00（小端）/ 4D 4D 00 2A（大端）",
                    "0",
                    "与 TIFF 完全同签名：扩展名为 .arw 且 IFD0 的相机厂商含 SONY 时才按 ARW 解析，SR2 私有数据与 MakerNote 只给字节区间",
                  ],
                  [
                    { text: "NEF", page: "nef" },
                    ".nef",
                    "49 49 2A 00（小端）/ 4D 4D 00 2A（大端）",
                    "0",
                    "与 TIFF 完全同签名：扩展名为 .nef 且 IFD0 的相机厂商含 NIKON 时才按 NEF 解析，MakerNote 只给字节区间",
                  ],
                  [
                    { text: "RAF", page: "raf" },
                    ".raf",
                    "46 55 4A 49 46 49 4C 4D 43 43 44 2D 52 41 57",
                    "0",
                    "`FUJIFILMCCD-RAW`（15 字节，第 16 字节是空格）；头部偏移 84 / 88 / 92 处三个 u32 分别指向内嵌 JPEG 偏移、内嵌 JPEG 长度与内嵌 TIFF 偏移",
                  ],
                  [
                    { text: "PNG", page: "png" },
                    ".png",
                    "89 50 4E 47 0D 0A 1A 0A",
                    "0",
                    "8 字节定长；块序列从 IHDR 开始",
                  ],
                  [
                    { text: "GIF", page: "gif" },
                    ".gif",
                    "47 49 46 38 37 61 / 47 49 46 38 39 61",
                    "0",
                    "`GIF87a` / `GIF89a`",
                  ],
                  [{ text: "BMP", page: "bmp" }, ".bmp .dib", "42 4D", "0", "`BM`，其后是 14 字节文件头"],
                  [
                    { text: "PSD / PSB", page: "psd" },
                    ".psd .psb",
                    "38 42 50 53",
                    "0",
                    "`8BPS`；偏移 4 的版本号 1 = PSD、2 = PSB",
                  ],
                  [
                    { text: "ZIP", page: "zip" },
                    ".zip",
                    "50 4B 03 04（空包为 50 4B 05 06）",
                    "0",
                    "条目头或结束记录；两种都算有效 ZIP 头",
                  ],
                  [
                    { text: "RAR", page: "rar" },
                    ".rar",
                    "52 61 72 21 1A 07 00（RAR 5.0 为 …07 01 00）",
                    "0",
                    "RAR 1.5–4.x 是 7 字节 `Rar!\\x1a\\x07\\x00`；RAR 5.0 在其后多一个 `01 00`，共 8 字节，两种靠最后两个字节区分",
                  ],
                  [
                    { text: "7z", page: "7z" },
                    ".7z",
                    "37 7A BC AF 27 1C",
                    "0",
                    "6 字节定长签名；偏移 6 的两个字节是格式版本（当前为 0.4），偏移 8 起是起始头 CRC32",
                  ],
                  [
                    { text: "EPUB", page: "epub" },
                    ".epub",
                    "50 4B 03 04",
                    "0",
                    "与 ZIP 同签名；容器里有 `META-INF/container.xml`，或 `mimetype` 声明为 `application/epub+zip`，才认成电子书",
                  ],
                  [
                    { text: "PDF", page: "pdf" },
                    ".pdf",
                    "25 50 44 46",
                    "0",
                    "`%PDF`；规范允许文件头落在前 1024 字节内，适配器也按这个窗口查找，但结构树只在偏移 0 命中签名时才出现",
                  ],
                  [
                    { text: "AI", page: "ai" },
                    ".ai",
                    "25 50 44 46（PDF 兼容）/ 25 21（PostScript 版，`%!`）",
                    "0",
                    "注册表不单独给 AI 登记签名：`.ai` 靠扩展名加内容分流，`%PDF` 落在前 1024 字节内按 PDF 兼容版解析，`%!` 开头按 PostScript 版解析",
                  ],
                  [
                    { text: "CDR", page: "cdr" },
                    ".cdr",
                    "52 49 46 46",
                    "0",
                    "注册的签名只是 RIFF 前缀；偏移 8 的表单类型（`CDR9` / `CDRE` 等）由适配器再校验，它同时决定 CorelDRAW 版本",
                  ],
                ],
              },
            ],
          },
          {
            id: "text",
            heading: "没有魔数的格式：文本嗅探",
            blocks: [
              {
                type: "p",
                text: "JSON、XML、HTML、CSS、Markdown 与纯文本没有固定签名，本站按可解码性判定：先看 BOM，再按零字节分布猜无 BOM 的 UTF-16，最后按 UTF-8 解码；都解不出来时用控制字符占比区分「其它编码的文本」（例如 GBK）与真正的二进制。",
              },
              {
                type: "table",
                columns: ["特征", "检测窗口", "判定"],
                rows: [
                  ["`EF BB BF`", "偏移 0", "UTF-8 BOM，按 UTF-8 解码"],
                  ["`FF FE` / `FE FF`", "偏移 0", "UTF-16 LE / BE BOM"],
                  [
                    "零字节集中在奇数位或偶数位",
                    "前 8 KB",
                    "按 UTF-16 LE / BE 尝试解码",
                  ],
                  [
                    "首个非空白字符是 `{` 或 `[`",
                    "前 8 KB",
                    "JSON（完整文件直接解析校验，大文件看键值分隔特征）",
                  ],
                  [
                    "首个非空白字符是 `<`",
                    "前 8 KB",
                    "XML（`<?xml` 声明，或以字母开头的元素）；HTML 不走这条路径，只按扩展名认领",
                  ],
                  ["其余可解码文本", "前 8 KB", "text/plain"],
                ],
              },
              {
                type: "p",
                text: "文本嗅探只读开头 8 KB，不会把整份文件读进内存；也因此大文件只按「像不像」判断，不做全文解析。",
              },
            ],
          },
          {
            id: "confusions",
            heading: "最容易混淆的几处",
            blocks: [
              {
                type: "ul",
                items: [
                  "TIFF / CR2：前 8 字节完全一样，区别从偏移 8 开始（`CR` + 版本 + RAW IFD 偏移）。只看 `49 49 2A 00` 无法分辨两者。",
                  "TIFF / DNG / ARW / NEF：四者的签名完全相同，只能靠扩展名加内容检测分流；把 .dng 改名成 .tif 后走的是 TIFF 适配器，SubIFD 只当普通 LONG 数组列出、不再展开，DNG 版本字段也不会出现在文件头里。",
                  "RAF 的开头是 `FUJIFILMCCD-RAW`，既不是 TIFF 也不是 CIFF：头部是大端定长表，偏移 84 是内嵌 JPEG，偏移 92 指向 CFA 参数表（4 字节记录数 + 每条「2 字节标签 + 2 字节长度 + 数据」），没有 TIFF 头可找。",
                  "ZIP / EPUB：EPUB 就是一个 ZIP，签名同样是 `50 4B 03 04`；本站再看容器里有没有 `META-INF/container.xml`，或 `mimetype` 是否声明为 `application/epub+zip`，两样都没有才归入压缩包。",
                  "PDF / AI：Illustrator 9 起 .ai 与 PDF 共用 `%PDF` 头，所以扩展名为 .ai 且内容是 PDF 时按 AI 解析（给出 AI 私有数据位置），.pdf 仍按 PDF 解析；更老的 AI 是 `%!` 开头的 PostScript。",
                  "JPEG 的签名只有 2 字节 `FF D8`，比其它格式弱得多；被截断或拼错的文件也可能以它开头，所以工具会继续按标记一段段往下走，段头被截断或段长非法时只在该段标「截断」并停下。",
                  "RIFF 家族：CDR 与 WAV / AVI 都以 `52 49 46 46` 开头，靠偏移 8 的表单类型区分；CDR 注册的签名只认这个前缀，表单类型由适配器再校验，其它 RIFF 子类型不会按 CDR 解析。",
                  "PNG 的 8 字节签名里带 `0D 0A 1A 0A`：这一段是为传输损坏设计的（换行转换与 EOF 检测），因此它能帮助判断文件是否被文本模式传输破坏过。",
                ],
              },
            ],
          },
          {
            id: "howto",
            heading: "拿到一个陌生文件时怎么排查",
            blocks: [
              {
                type: "ul",
                items: [
                  "属性区同时给出「MIME」（按扩展名推导）与「内容检测」（按文件头），两者不一致时出现类型告警——先看内容检测那一栏。",
                  "内容检测给的是 MIME 而不是格式名：同一格式常被写成 `image/CR2` 与 `image/x-canon-cr2` 两种，比较前会统一成小写并去掉 `image/x-canon-` 前缀，不会因写法不同误报不符。",
                  "TIFF 派生的 RAW 也是同一回事：DNG / ARW / NEF 的内容检测一律给 `image/tiff`，扩展名却推成 `image/DNG` 之类，比较前按「同一个 TIFF 容器」归一，同样不会误报类型不符。",
                  "没有结构树不代表文件坏了：未列入签名的格式按二进制处理，仍可看 Hex 与 MD5 / SHA256。",
                  "要确认某个字节区间到底是什么，用结构树里的偏移对照 Hex 视图，两者是同一套绝对偏移。",
                ],
              },
            ],
          },
          {
            id: "related",
            heading: "相关页面",
            blocks: [
              {
                type: "links",
                items: [
                  { page: "tool", label: "上传文件，对照内容检测与 Hex" },
                  { page: "psd", label: "PSD / PSB 文件结构" },
                  { page: "cr2", label: "CR2 文件结构：TIFF 容器与私有 IFD" },
                  { page: "faq", label: "常见问题与使用说明" },
                ],
              },
            ],
          },
        ],
      },
    },
  },
  en: {
    urls: {
      tool: "https://artozi.com/filelancet/en/",
      faq: "https://artozi.com/filelancet/en/faq/",
      psd: "https://artozi.com/filelancet/en/formats/psd/",
      cr2: "https://artozi.com/filelancet/en/formats/cr2/",
      crw: "https://artozi.com/filelancet/en/formats/crw/",
      tiff: "https://artozi.com/filelancet/en/formats/tiff/",
      dng: "https://artozi.com/filelancet/en/formats/dng/",
      arw: "https://artozi.com/filelancet/en/formats/arw/",
      nef: "https://artozi.com/filelancet/en/formats/nef/",
      raf: "https://artozi.com/filelancet/en/formats/raf/",
      jpeg: "https://artozi.com/filelancet/en/formats/jpeg/",
      png: "https://artozi.com/filelancet/en/formats/png/",
      gif: "https://artozi.com/filelancet/en/formats/gif/",
      bmp: "https://artozi.com/filelancet/en/formats/bmp/",
      pdf: "https://artozi.com/filelancet/en/formats/pdf/",
      ai: "https://artozi.com/filelancet/en/formats/ai/",
      cdr: "https://artozi.com/filelancet/en/formats/cdr/",
      zip: "https://artozi.com/filelancet/en/formats/zip/",
      rar: "https://artozi.com/filelancet/en/formats/rar/",
      "7z": "https://artozi.com/filelancet/en/formats/7z/",
      epub: "https://artozi.com/filelancet/en/formats/epub/",
      text: "https://artozi.com/filelancet/en/formats/text/",
      signature: "https://artozi.com/filelancet/en/file-signature/",
    },
    pages: {
      psd: {
        heading: "PSD / PSB file structure",
        lead: "A PSD is Photoshop's native document format: a fixed 26-byte header, then colour mode data, image resources and layer and mask information — each with its own length field — followed by one image data section. Layer count, per-layer bounds, blend modes and the exact byte range and compression of every channel are all written in the file, so none of it needs Photoshop to read.",
        sections: [
          {
            id: "what",
            heading: "What it is",
            blocks: [
              {
                type: "p",
                text: "A PSD starts with `8BPS` and a fixed-length header that states canvas size, bit depth and colour mode. After it come colour mode data, image resources, layer and mask information, and image data; the first three each carry their own length field, while image data simply runs to the end of the file. Following those length fields cuts the whole document into non-overlapping ranges without ever touching a pixel, which is exactly why a structure tree can expand it layer by layer.",
              },
              {
                type: "p",
                text: "PSB is the large-document version of the same format: same signature, but the version field at offset 4 reads 2 and the limits rise from 30000 px / 8000 layers to 300000 px / 30000 layers. The hierarchy is identical — only the width of the length fields changes.",
              },
              {
                type: "ul",
                items: [
                  "The header is a fixed 26 bytes, so field positions never move: read width, height, depth and colour mode first.",
                  "Image resources are a self-describing `8BIM` + numeric resource ID sequence that carries resolution, ICC, XMP and thumbnails.",
                  "A layer record holds bounds, blend mode, opacity, the clipping flag and a channel table; all channel payloads follow the record area.",
                  "Image data is a single section: a 2-byte compression code, then either raw bytes or a row-byte table plus scanlines.",
                ],
              },
            ],
          },
          {
            id: "header",
            heading: "The header fields (26 bytes)",
            blocks: [
              {
                type: "p",
                text: "Every header field sits at a fixed offset. If the first four bytes are not `8BPS` the file is not a PSD, and the tool says so instead of parsing at a wrong offset.",
              },
              {
                type: "table",
                columns: ["Field", "Offset", "Length", "Value / meaning"],
                rows: [
                  ["Signature", "0", "4 B", "`38 42 50 53` (ASCII `8BPS`)"],
                  [
                    "Version",
                    "4",
                    "2 B",
                    "1 = PSD (up to 30000 px / 8000 layers); 2 = PSB (up to 300000 px / 30000 layers)",
                  ],
                  ["Reserved", "6", "6 B", "Reserved; the specification requires zeroes"],
                  ["Channels", "12", "2 B", "Channel count, alpha included"],
                  ["Height", "14", "4 B", "Canvas height in pixels"],
                  ["Width", "18", "4 B", "Canvas width in pixels"],
                  ["Depth", "22", "2 B", "Bit depth: 1 / 8 / 16 / 32"],
                  [
                    "Color mode",
                    "24",
                    "2 B",
                    "0 bitmap / 1 grayscale / 2 indexed / 3 RGB / 4 CMYK / 7 multichannel / 8 duotone / 9 Lab; bit depth comes from the separate Depth field (16-bit grayscale is still 1 plus a depth of 16)",
                  ],
                ],
              },
            ],
          },
          {
            id: "sections",
            heading: "After the header: three length prefixes plus image data",
            blocks: [
              {
                type: "p",
                text: "The length field itself occupies bytes, so each section starts after its own length field. When a declared length runs past the end of the file the range is clamped to the file end and marked truncated, rather than following a wrong offset further down.",
              },
              {
                type: "table",
                columns: ["Section", "Length field", "Content"],
                rows: [
                  [
                    "Color Mode Data",
                    "4 B (same in PSD and PSB)",
                    "Only indexed colour has real content here: three bytes per palette entry. Other modes declare length 0",
                  ],
                  ["Image Resources", "4 B", "A sequence of `8BIM` resource blocks, see the next section"],
                  [
                    "Layer and Mask Information",
                    "4 B (8 B in PSB)",
                    "Layer Info (records and channels) → Global Layer Mask → additional info blocks",
                  ],
                  [
                    "Image Data",
                    "None (runs to end of file)",
                    "2-byte compression code followed by the compressed pixel data",
                  ],
                ],
              },
            ],
          },
          {
            id: "resources",
            heading: "Resource blocks and layer records",
            blocks: [
              {
                type: "p",
                text: "Image resources behave like a small file system: each block carries its own signature, numeric ID, Pascal name and length, so skipping the length lands exactly on the next block. The whole section can therefore be scanned without reading any thumbnail or ICC payload.",
              },
              {
                type: "table",
                columns: ["Field", "Length", "Notes"],
                rows: [
                  [
                    "Signature",
                    "4 B",
                    "`8BIM`; the adapter also accepts the historical `MeSa` / `AgHg` / `PHUT` / `DCSR`",
                  ],
                  [
                    "Resource ID",
                    "2 B",
                    "Resource kind: 1005 resolution, 1009 background colour, 1016 copyright flag, 1021 ICC, 1058 thumbnail, 1060 XMP and so on",
                  ],
                  ["Name", "variable", "Pascal string (1-byte length + text), padded to an even boundary"],
                  ["Size", "4 B", "Payload length in bytes"],
                  ["Data", "Size", "Payload, also padded to an even boundary"],
                ],
              },
              {
                type: "ul",
                items: [
                  "Resource 1005 is two 16.16 fixed-point values (horizontal and vertical) plus four u16 unit fields, 16 bytes in total, resolved straight into dpi or ppcm.",
                  "Resources 1015 / 1028 / 1036 / 1058 are a 28-byte header plus image data: format (1 = JPEG), width, height, bytes per row, total size, size after compression, bit depth and plane count — eight fields in all.",
                  "Resource 1016 is a single byte, and 1057 is a u32, a 1-byte merged-data flag and two Unicode strings.",
                  "A layer record opens with four i32 bounds (top, left, bottom, right), then the channel count, 2-byte channel ID + length pairs (8-byte lengths in PSB), a 4-byte blend signature plus a 4-byte key, one byte of opacity and one clipping byte.",
                ],
              },
            ],
          },
          {
            id: "in-tool",
            heading: "What you see in the tool",
            blocks: [
              {
                type: "p",
                text: "After uploading a PSD the root level of the structure tree is exactly the header plus the four sections, and every level below matches one real level of that section:",
              },
              {
                type: "ul",
                items: [
                  "File Header: eight fields, each with offset, length and value; the description summarises them as width × height · depth · colour mode · channels.",
                  "Image Resources: one node per resource such as `0x03E8`, described with its resource name; known IDs expand into fields, the rest expose the byte range and hex only.",
                  "Layer and Mask Information → Layer Info → layer: bounds, blend mode (with opacity and clipping), each channel payload, and the additional info blocks (`luni` layer name, `lyid` layer ID, `lsct` section type).",
                  "Channel IDs are shown as transparency, user mask, real user mask, red/cyan, green/magenta, blue/yellow, black/alpha, together with that channel's compression.",
                  "Image Data: the compression code first (raw / RLE / ZIP without prediction / ZIP with prediction); under RLE the row-byte table and the scanline data are two separate ranges.",
                ],
              },
              {
                type: "p",
                text: "Any node can be opened in the node panel; its offsets are absolute file offsets and point at the same bytes as the hex view.",
              },
            ],
          },
          {
            id: "neighbors",
            heading: "How PSD, PSB and neighbouring formats differ",
            blocks: [
              {
                type: "ul",
                items: [
                  "PSD versus PSB: the signature is the same `8BPS`; the version at offset 4 decides. PSB widens the layer-and-mask section length, the Layer Info length, layer extra-data lengths, channel-data lengths, the mask and blending-range lengths and additional-info block lengths to 8 bytes, while colour mode and image resources stay at 4 bytes; RLE row byte counts go from 2 to 4 bytes.",
                  "PSD versus TIFF: TIFF indexes everything with 12-byte entries (tag, type, count, value or offset) chained into IFDs, so reading it means following offset tables; a PSD advances strictly by fixed-position length fields.",
                  "PSD versus PNG: each PNG chunk is a 4-byte length, a 4-byte ASCII type, the data and a 4-byte CRC; PSD resource blocks use the `8BIM` signature and a numeric ID whose meaning has to be looked up.",
                  "Extension versus content: Photoshop also writes TIFF, JPEG and PNG, and those files are parsed as what they are — nothing is forced into the PSD structure just because Photoshop produced it.",
                ],
              },
            ],
          },
          {
            id: "limits",
            heading: "Where this site stops",
            blocks: [
              {
                type: "ul",
                items: [
                  "The text engine (`Txt2`), type layer data (`TySh`), vector masks (`vmsk` / `vsms`), layer effects (`lfx2`) and path data (`pths`) are shown as byte nodes without interpreting their contents.",
                  "Resource IDs outside the table get a name position and raw bytes; large payloads such as ICC and XMP are read on demand and never poured into the tree.",
                  "To keep very large files from stalling the first render, a single pass scans at most 500 resources, 500 layers and 200 additional info blocks, then stops and marks the rest truncated.",
                  "Pixel data is not decoded: the tree reports offsets, lengths and hex, and does not render the PSD.",
                ],
              },
            ],
          },
          {
            id: "related",
            heading: "Related pages",
            blocks: [
              {
                type: "links",
                items: [
                  { page: "tool", label: "Upload a PSD and expand it level by level" },
                  { page: "cr2", label: "CR2 structure: TIFF container and private IFD" },
                  { page: "signature", label: "File signature (magic number) reference" },
                  { page: "faq", label: "FAQ and guide" },
                ],
              },
            ],
          },
        ],
      },
      cr2: {
        heading: "CR2 file structure",
        lead: "CR2 (Canon RAW 2) did not invent a container: its first eight bytes are a plain TIFF header, offset 8 adds eight bytes that declare it a Canon RAW, and inside are the usual TIFF IFD chain plus one private RAW IFD. Reading it therefore teaches you TIFF and EXIF at the same time.",
        sections: [
          {
            id: "what",
            heading: "What it is",
            blocks: [
              {
                type: "p",
                text: "CR2 extends TIFF 6.0. The first eight bytes match an ordinary TIFF exactly (byte-order mark, magic number 42, IFD0 offset); from offset 8 come `CR`, major and minor version numbers, and the absolute offset of the private CR2 IFD. The bulk RAW data lives in that private IFD's strips, while the regular IFD chain carries thumbnails, EXIF and shooting parameters.",
              },
              {
                type: "p",
                text: "It is worth unpacking because the RAW offset and length are stated in IFD entries rather than at a fixed position, and two shots from the same camera can split those strips differently. Reading them is how you explain why a file is 25 MB while the preview you can actually look at is 1.4 MB.",
              },
            ],
          },
          {
            id: "header",
            heading: "The CR2 header (16 bytes)",
            blocks: [
              {
                type: "p",
                text: "The first eight bytes are the TIFF header; the next eight are CR2's own marker and the private IFD pointer. When offset 8 is not `CR`, the tool says the TIFF structure is valid but the CR2 version marker is missing, instead of guessing a CR2 layout.",
              },
              {
                type: "table",
                columns: ["Field", "Offset", "Length", "Value / meaning"],
                rows: [
                  ["Byte order", "0", "2 B", "`49 49` (II, little endian) or `4D 4D` (MM, big endian)"],
                  ["Magic", "2", "2 B", "`2A 00` or `00 2A` = 42, TIFF 6.0"],
                  ["IFD0 offset", "4", "4 B", "Absolute offset of the first IFD from the start of the file; the registry signature expects 16 (IFD0 right after the 16-byte header)"],
                  ["CR2 marker", "8", "2 B", "`43 52` (`CR`)"],
                  ["Major version", "10", "1 B", "The format registry signature expects `02`"],
                  ["Minor version", "11", "1 B", "Secondary version marker; the registry signature only checks the major version"],
                  ["RAW IFD offset", "12", "4 B", "Absolute offset of the private CR2 IFD that holds the RAW data"],
                ],
              },
            ],
          },
          {
            id: "ifd",
            heading: "IFDs and 12-byte entries",
            blocks: [
              {
                type: "p",
                text: "An IFD is TIFF's index unit: a 2-byte entry count, then 12 bytes per entry, then 4 bytes pointing at the next IFD. A value of four bytes or less is stored inline in the entry; anything larger uses those four bytes as an offset.",
              },
              {
                type: "table",
                columns: ["Field", "Length", "Notes"],
                rows: [
                  ["Entry count", "2 B", "Number of entries in this IFD"],
                  [
                    "Tag",
                    "2 B",
                    "The tag decides the meaning: 0x0100 width / 0x0101 height / 0x0103 compression / 0x0111 strip offsets / 0x0117 strip byte counts / 0x0201 embedded JPEG offset / 0x0202 length / 0x8769 ExifIFD / 0x8825 GPS",
                  ],
                  [
                    "Type",
                    "2 B",
                    "1 BYTE, 2 ASCII, 3 SHORT, 4 LONG, 5 RATIONAL, 6 SBYTE, 7 UNDEFINED, 8 SSHORT, 9 SLONG, 10 SRATIONAL, 11 FLOAT, 12 DFLOAT, 13 IFD",
                  ],
                  ["Count", "4 B", "Number of elements"],
                  ["Value / offset", "4 B", "Inline when the total length is 4 bytes or less, otherwise an offset from the file start"],
                  ["Next IFD", "4 B", "Offset of the next IFD; 0 ends the chain"],
                ],
              },
              {
                type: "ul",
                items: [
                  "ExifIFD (0x8769), GPS IFD (0x8825) and Interop IFD (0xA005) are sub-IFDs and appear as their own nodes.",
                  "Strips (0x0111 with 0x0117) and tiles (0x0144 with 0x0145) come in pairs: one gives offsets, the other byte counts. With one half missing the length is reported as unknown.",
                ],
              },
            ],
          },
          {
            id: "in-tool",
            heading: "What you see in the tool",
            blocks: [
              {
                type: "ul",
                items: [
                  "The first root node is CR2 Header, described as little endian · TIFF 6.0 · CR2 2.0 · IFD0 @ 0x… · RAW IFD @ 0x….",
                  "Then the IFD chain: IFD0, ExifIFD, GPS IFD, Interop IFD, IFD1 and so on. When a chain entry matches the private IFD it is renamed CR2 private IFD and annotated with the total strip bytes of the RAW data and the size of the embedded JPEG preview; when it is not on the chain, a node under that name is added.",
                  "Regular IFDs gain an “Embedded JPEG thumbnail N B” note, taken from tags 0x0201 / 0x0202; it is omitted when the offset is out of range or the length is zero.",
                  "Each entry node is labelled with its tag such as `0x0100` and reads “ImageWidth: LONG ×1 = 6000”. Expanding it gives Tag and Value byte nodes, and strip offset entries expand further into Strip 0, Strip 1 and so on.",
                  "Entry values are formatted per type: SHORT and LONG as numbers, RATIONAL as decimals, ASCII trimmed of trailing NULs, GPS coordinates expanded into degrees, minutes and seconds.",
                ],
              },
              {
                type: "p",
                text: "The image preview tab does not rely on the browser: the backend finds the largest complete embedded JPEG in the non-private IFDs (IFD0 / IFD1 and so on, validating SOI and EOI) and serves that, so raw sensor strips from the private IFD are never mistaken for a preview.",
              },
            ],
          },
          {
            id: "neighbors",
            heading: "How CR2 relates to TIFF",
            blocks: [
              {
                type: "p",
                text: "CR2 is Canon's extension of the TIFF container: the first eight bytes are plain TIFF, and only from offset 8 do the `CR` marker, the CR2 version and the private RAW IFD offset appear. The IFD mechanism, the 12-byte entries and the strip tags are all inherited from TIFF.",
              },
              {
                type: "table",
                columns: ["Format", "Container", "Header signature", "Structural unit"],
                rows: [
                  [
                    { text: "TIFF", page: "tiff" },
                    "TIFF 6.0",
                    "`II 2A 00` / `MM 00 2A` plus an IFD0 offset",
                    "IFD chain with 12-byte entries",
                  ],
                  [
                    { text: "CR2", page: "cr2" },
                    "TIFF 6.0 + CR2 extension",
                    "Same first 8 bytes as TIFF; from offset 8 `CR`, version and RAW IFD offset",
                    "IFD chain plus a private RAW IFD",
                  ],
                ],
              },
              {
                type: "ul",
                items: [
                  "The extension decides which path is taken: `.cr2` with content detected as TIFF / Canon CR2 goes through the CR2 adapter, while `.tif` / `.tiff` stay TIFF. Rename a `.cr2` to `.tif` and the private IFD disappears from the tree.",
                  "Embedded JPEGs: CR2 keeps its preview in the embedded JPEG tags or in Compression=6 strips. The RAW itself is not something a browser can decode, so every preview comes from that embedded JPEG.",
                ],
              },
            ],
          },
          {
            id: "limits",
            heading: "Where this site stops",
            blocks: [
              {
                type: "ul",
                items: [
                  "BigTIFF (magic 43, 64-bit offsets) is out of scope: the CR2 signature requires TIFF 6.0's magic 42, and when the signature does not match no structure tree is built — only the hex view remains.",
                  "MakerNote is vendor-private data and appears as UNDEFINED hex in the tree; the MakerNote breakdown in the properties panel is a separate path.",
                  "RAW pixels are not decoded — only strip offsets, byte counts and hex.",
                  "CR3 is an ISO BMFF container, not a CR2, and is out of scope.",
                ],
              },
            ],
          },
          {
            id: "related",
            heading: "Related pages",
            blocks: [
              {
                type: "links",
                items: [
                  { page: "tool", label: "Upload a CR2 and walk the IFDs and strips" },
                  { page: "psd", label: "PSD / PSB file structure" },
                  { page: "signature", label: "File signature (magic number) reference" },
                  { page: "faq", label: "FAQ and guide" },
                ],
              },
            ],
          },
        ],
      },
      signature: {
        heading: "File signature (magic number) reference",
        lead: "A file signature is the few bytes at a fixed position at the start of a file, usually called a magic number. It is more reliable than an extension: extensions get renamed casually, signatures break the file when changed. The table below lists the signatures this site actually recognises — formats with a structure tree down to the byte, everything else for content-type detection only.",
        sections: [
          {
            id: "what",
            heading: "How to read this table",
            blocks: [
              {
                type: "p",
                text: "Type detection here runs in two steps: a MIME type is derived from the extension, then the file header is read to detect the content — a magic-number table first, and only when that fails are the first 8 KB sniffed as text. When the two land in different text/binary families, or are both images of different formats, the properties panel raises an extension/content mismatch warning. Formats that declare a signature only get a structure tree when that signature matches, so renamed files never get a misaligned tree.",
              },
              {
                type: "p",
                text: "Offsets are byte positions from the start of the file and are 0 for most formats. Signature checks read only the first 16 bytes (the longest signature in the table, CRW's, is 14 bytes), so a signature has to sit inside that window. Hex bytes are listed in the order they appear in the file (`II` means the writer used little endian); the spaces only make them readable.",
              },
            ],
          },
          {
            id: "binary",
            heading: "Signatures of binary formats",
            blocks: [
              {
                type: "table",
                columns: ["Format", "Extensions", "Header bytes", "Offset", "Notes"],
                rows: [
                  [
                    { text: "JPEG", page: "jpeg" },
                    ".jpg .jpeg .jpe .jfif",
                    "FF D8",
                    "0",
                    "SOI; EXIF inside APP1 continues as TIFF / IFD",
                  ],
                  [
                    { text: "TIFF", page: "tiff" },
                    ".tif .tiff",
                    "49 49 2A 00 (little endian) / 4D 4D 00 2A (big endian)",
                    "0",
                    "Magic 42; BigTIFF uses 43, which is not a registered signature, so no structure tree is offered",
                  ],
                  [
                    { text: "CR2", page: "cr2" },
                    ".cr2",
                    "49 49 2A 00 10 00 00 00 43 52 02",
                    "0",
                    "First 8 bytes match TIFF, with the IFD0 offset fixed at 16 (`10 00 00 00`); offset 8 holds `CR` and version `02`; a big-endian file reads `4D 4D 00 2A 00 00 00 10 43 52 02`",
                  ],
                  [
                    { text: "CRW", page: "crw" },
                    ".crw",
                    "49 49 1A 00 00 00 48 45 41 50 43 43 44 52",
                    "0",
                    "`II` + header length 26 (0x1A) + `HEAPCCDR`; the JPEG variant is `HEAPJPGM`",
                  ],
                  [
                    { text: "DNG", page: "dng" },
                    ".dng",
                    "49 49 2A 00 (little endian) / 4D 4D 00 2A (big endian)",
                    "0",
                    "Identical to the TIFF signature: `.dng` is parsed as DNG only when IFD0 carries 0xC612 (the DNG version), which also expands the SubIFDs and the DNG-private tags; `.tif` / `.tiff` stay TIFF",
                  ],
                  [
                    { text: "ARW", page: "arw" },
                    ".arw",
                    "49 49 2A 00 (little endian) / 4D 4D 00 2A (big endian)",
                    "0",
                    "Identical to the TIFF signature: `.arw` is parsed as ARW only when the IFD0 make contains SONY; the SR2 private data and the MakerNote are reported as byte ranges only",
                  ],
                  [
                    { text: "NEF", page: "nef" },
                    ".nef",
                    "49 49 2A 00 (little endian) / 4D 4D 00 2A (big endian)",
                    "0",
                    "Identical to the TIFF signature: `.nef` is parsed as NEF only when the IFD0 make contains NIKON; the MakerNote is reported as a byte range only",
                  ],
                  [
                    { text: "RAF", page: "raf" },
                    ".raf",
                    "46 55 4A 49 46 49 4C 4D 43 43 44 2D 52 41 57",
                    "0",
                    "`FUJIFILMCCD-RAW` (15 bytes, the 16th is a space); the three u32 values at header offsets 84 / 88 / 92 point at the embedded JPEG offset, its length and the embedded TIFF offset",
                  ],
                  [
                    { text: "PNG", page: "png" },
                    ".png",
                    "89 50 4E 47 0D 0A 1A 0A",
                    "0",
                    "Fixed 8 bytes; chunks start with IHDR",
                  ],
                  [
                    { text: "GIF", page: "gif" },
                    ".gif",
                    "47 49 46 38 37 61 / 47 49 46 38 39 61",
                    "0",
                    "`GIF87a` / `GIF89a`",
                  ],
                  [{ text: "BMP", page: "bmp" }, ".bmp .dib", "42 4D", "0", "`BM`, followed by a 14-byte file header"],
                  [
                    { text: "PSD / PSB", page: "psd" },
                    ".psd .psb",
                    "38 42 50 53",
                    "0",
                    "`8BPS`; the version at offset 4 is 1 for PSD and 2 for PSB",
                  ],
                  [
                    { text: "ZIP", page: "zip" },
                    ".zip",
                    "50 4B 03 04 (50 4B 05 06 for an empty archive)",
                    "0",
                    "Either an entry header or the end record is a valid ZIP start",
                  ],
                  [
                    { text: "RAR", page: "rar" },
                    ".rar",
                    "52 61 72 21 1A 07 00 (RAR 5.0: … 07 01 00)",
                    "0",
                    "RAR 1.5–4.x starts with the 7-byte `Rar!\\x1a\\x07\\x00`; RAR 5.0 appends `01 00`, so eight bytes — the last two tell the two containers apart",
                  ],
                  [
                    { text: "7z", page: "7z" },
                    ".7z",
                    "37 7A BC AF 27 1C",
                    "0",
                    "A fixed 6-byte signature; bytes 6–7 hold the format version (currently 0.4) and byte 8 starts the start header CRC-32",
                  ],
                  [
                    { text: "EPUB", page: "epub" },
                    ".epub",
                    "50 4B 03 04",
                    "0",
                    "Same signature as ZIP; a `META-INF/container.xml` inside, or a `mimetype` declaring `application/epub+zip`, is what makes it an ebook",
                  ],
                  [
                    { text: "PDF", page: "pdf" },
                    ".pdf",
                    "25 50 44 46",
                    "0",
                    "`%PDF`; the spec allows the header within the first 1024 bytes and the adapter searches that window, but the structure tree only appears when the signature matches at offset 0",
                  ],
                  [
                    { text: "AI", page: "ai" },
                    ".ai",
                    "25 50 44 46 (PDF-compatible) / 25 21 (PostScript, `%!`)",
                    "0",
                    "The registry declares no signature for AI: `.ai` is routed by extension plus content — `%PDF` within the first 1024 bytes goes down the PDF-compatible path, a leading `%!` down the PostScript path",
                  ],
                  [
                    { text: "CDR", page: "cdr" },
                    ".cdr",
                    "52 49 46 46",
                    "0",
                    "The registered signature is the RIFF prefix only; the adapter then checks the form type at offset 8 (`CDR9` / `CDRE` and so on), which also carries the CorelDRAW version",
                  ],
                ],
              },
            ],
          },
          {
            id: "text",
            heading: "Formats without a magic number: text sniffing",
            blocks: [
              {
                type: "p",
                text: "JSON, XML, HTML, CSS, Markdown and plain text have no fixed signature, so decodability decides: BOM first, then a NUL-distribution guess for UTF-16 without BOM, then UTF-8. When none of them decode, the share of control characters separates other text encodings (GBK, for instance) from genuine binary data.",
              },
              {
                type: "table",
                columns: ["Feature", "Window", "Verdict"],
                rows: [
                  ["`EF BB BF`", "offset 0", "UTF-8 BOM; decode as UTF-8"],
                  ["`FF FE` / `FE FF`", "offset 0", "UTF-16 LE / BE BOM"],
                  [
                    "NUL bytes concentrated on odd or even positions",
                    "first 8 KB",
                    "Try UTF-16 LE / BE",
                  ],
                  [
                    "First non-space character is `{` or `[`",
                    "first 8 KB",
                    "JSON (whole file parsed when complete, key/value features otherwise)",
                  ],
                  [
                    "First non-space character is `<`",
                    "first 8 KB",
                    "XML (`<?xml`, or an element starting with a letter); HTML never comes out of this path and is claimed by extension only",
                  ],
                  ["Any other decodable text", "first 8 KB", "text/plain"],
                ],
              },
              {
                type: "p",
                text: "Text sniffing reads only the first 8 KB, so the whole file never enters memory — which also means large files are judged by shape rather than fully parsed.",
              },
            ],
          },
          {
            id: "confusions",
            heading: "Where signatures get confused",
            blocks: [
              {
                type: "ul",
                items: [
                  "TIFF / CR2: the first eight bytes are identical and the difference starts at offset 8 (`CR`, version, RAW IFD offset). `49 49 2A 00` alone cannot tell them apart.",
                  "TIFF / DNG / ARW / NEF: all four share the very same signature, so only the extension plus content detection can route them; rename a .dng to .tif and the TIFF adapter takes over, listing 0x014A as a plain LONG array without expanding it, and the DNG version never shows up in the header.",
                  "RAF starts with `FUJIFILMCCD-RAW` and is neither TIFF nor CIFF: the header is a big-endian fixed-length table where offset 84 is the embedded JPEG and offset 92 points at the CFA header (a 4-byte record count followed by 2-byte tag, 2-byte length and data per record), with no TIFF header to find.",
                  "ZIP / EPUB: an EPUB is a ZIP and shares `50 4B 03 04`. Whether a `META-INF/container.xml` exists inside, or `mimetype` declares `application/epub+zip`, decides the routing; only when both are missing does the file stay an archive.",
                  "PDF / AI: since Illustrator 9, `.ai` files share the `%PDF` header, so an `.ai` whose content is PDF is parsed as AI (including the private AI data position) while `.pdf` stays PDF; older AI files start with `%!` PostScript.",
                  "The JPEG signature is only two bytes, `FF D8`, far weaker than most. A truncated or hand-edited file can start with it, so the parser keeps walking marker by marker; a cut-off segment header or an illegal segment length only marks that segment truncated and stops there.",
                  "The RIFF family: CDR, WAV and AVI all start with `52 49 46 46`, separated by the form type at offset 8. CDR's registered signature is that prefix alone, the adapter then checks the form type, and other RIFF subtypes are never parsed as CDR.",
                  "The PNG signature contains `0D 0A 1A 0A`: those bytes exist to catch transfer damage (newline conversion and EOF detection), which makes them useful for spotting a file mangled by a text-mode transfer.",
                ],
              },
            ],
          },
          {
            id: "howto",
            heading: "Working through an unknown file",
            blocks: [
              {
                type: "ul",
                items: [
                  "The properties panel shows both the extension-derived MIME type and the detected content type; when they disagree a warning appears — read the detected column first.",
                  "Detection reports MIME types rather than format names: the same format may be spelled `image/CR2` or `image/x-canon-cr2`, and comparison lowercases the value and strips the `image/x-canon-` prefix, so the spelling alone is never reported as a mismatch.",
                  "The TIFF-derived RAW formats behave the same way: DNG / ARW / NEF are always detected as `image/tiff` while the extension suggests `image/DNG` and friends, so comparison normalises them to the same TIFF container and never raises a false mismatch.",
                  "No structure tree does not mean a broken file: formats outside the signature table are treated as binary and still get the hex view plus MD5 / SHA256.",
                  "To confirm what a byte range is, compare an offset from the structure tree against the hex view — both use the same absolute offsets.",
                ],
              },
            ],
          },
          {
            id: "related",
            heading: "Related pages",
            blocks: [
              {
                type: "links",
                items: [
                  { page: "tool", label: "Upload a file and compare detection with hex" },
                  { page: "psd", label: "PSD / PSB file structure" },
                  { page: "cr2", label: "CR2 structure: TIFF container and private IFD" },
                  { page: "faq", label: "FAQ and guide" },
                ],
              },
            ],
          },
        ],
      },
    },
  },
}

/**
 * 各家族模块的正文：按「页面标识」合并进各自语言。
 * 顺序无关（键互不重叠），但保留清晰的分组便于日后加页。
 */
const FAMILY_CONTENT: FormatFamilyContent[] = [
  IMAGE_FORMATS,
  RAW_FORMATS,
  DOC_FORMATS,
  ARCHIVE_FORMATS,
  TEXT_FORMATS,
]

function mergePages(locale: "zh" | "en"): Record<FormatPageId, FormatPageContent> {
  const merged = { ...BASE_CONTENT[locale].pages } as Record<FormatPageId, FormatPageContent>
  for (const family of FAMILY_CONTENT) {
    Object.assign(merged, family[locale])
  }
  return merged
}

export const FORMAT_CONTENT: Record<"zh" | "en", FormatLocaleContent> = {
  zh: { urls: BASE_CONTENT.zh.urls, pages: mergePages("zh") },
  en: { urls: BASE_CONTENT.en.urls, pages: mergePages("en") },
}
