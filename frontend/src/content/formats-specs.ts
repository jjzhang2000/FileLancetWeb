import type { FormatPageId } from "./formats-types.ts"
import type { SiteSection } from "./site.ts"

/**
 * 每个格式页末尾的「官方规范与定义」：一手来源优先（Adobe / W3C / IETF / ITU-T / PKWARE / Microsoft Learn）。
 * 厂商没有公开规范的（CR2、CRW、CDR、AI 的私有部分），在 `note` 里写明「无公开规范」并给出
 * 最常被引用的公开技术说明，不编造 URL。
 *
 * 所有 URL 都是实测可访问的最终地址（跟随重定向后的地址），与页面正文一样的中英双语说明。
 */
export interface SpecLink {
  /** 规范或来源名称（锚文本），不用裸 URL */
  name: string
  url: string
  /** 一句话说明这份来源是什么、覆盖到哪 */
  note: string
}

const HEADING = { zh: "官方规范与定义", en: "Official specification" } as const

const PSD_SPEC: Record<"zh" | "en", SpecLink> = {
  zh: {
    name: "Adobe Photoshop 文件格式规范",
    url: "https://web.archive.org/web/20250104161700/https://www.adobe.com/devnet-apps/photoshop/fileformatashtml/",
    note: "Adobe 官方的 PSD / PSB 规范（原页面已下线，此为 Wayback Machine 存档副本），含 26 字节头部、图像资源与图层记录的字段表。",
  },
  en: {
    name: "Adobe Photoshop File Format Specification",
    url: "https://web.archive.org/web/20250104161700/https://www.adobe.com/devnet-apps/photoshop/fileformatashtml/",
    note: "Adobe's own PSD / PSB specification (the live page is gone; this is a Wayback Machine copy) with the field tables for the 26-byte header, image resources and layer records.",
  },
}

const TIFF_SPEC: Record<"zh" | "en", SpecLink> = {
  zh: {
    name: "TIFF 6.0 规范（Adobe）",
    url: "https://download.osgeo.org/libtiff/doc/TIFF6.pdf",
    note: "Adobe 的 TIFF 6.0 规范，libtiff 项目提供的镜像；IFD、12 字节条目与类型码的定义都以这份为准。",
  },
  en: {
    name: "TIFF 6.0 specification (Adobe)",
    url: "https://download.osgeo.org/libtiff/doc/TIFF6.pdf",
    note: "Adobe's TIFF 6.0 specification as mirrored by the libtiff project; the IFD layout, 12-byte entries and type codes are defined here.",
  },
}

const PDF_SPEC: Record<"zh" | "en", SpecLink> = {
  zh: {
    name: "PDF 1.7（ISO 32000-1）规范",
    url: "https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf",
    note: "Adobe 发布的 PDF 1.7 规范文本，即 ISO 32000-1 的内容：对象、交叉引用表、trailer 与文件头版本都在此定义。",
  },
  en: {
    name: "PDF 1.7 (ISO 32000-1) specification",
    url: "https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf",
    note: "The PDF 1.7 specification as published by Adobe, identical in content to ISO 32000-1: objects, cross-reference tables, trailers and the header version are defined here.",
  },
}

/** 每个格式页的末尾来源；顺序即页面上的顺序 */
const SPECS: Record<FormatPageId, Record<"zh" | "en", SpecLink[]>> = {
  psd: { zh: [PSD_SPEC.zh], en: [PSD_SPEC.en] },
  cr2: {
    zh: [
      {
        name: "TIFF 6.0 规范（Adobe）",
        url: TIFF_SPEC.zh.url,
        note: "CR2 以 TIFF 为容器，IFD 与条带结构沿用这份规范；Canon 未公开 CR2 的私有 IFD 规范。",
      },
      {
        name: "LibRaw 文档",
        url: "https://www.libraw.org/docs",
        note: "最常被引用的公开 RAW 容器说明，用来交叉核对 CR2 的私有 IFD 与条带组织。",
      },
    ],
    en: [
      {
        name: "TIFF 6.0 specification (Adobe)",
        url: TIFF_SPEC.en.url,
        note: "CR2 is a TIFF container, so IFD and strip structures follow this specification; Canon does not publish a specification for CR2's private IFDs.",
      },
      {
        name: "LibRaw documentation",
        url: "https://www.libraw.org/docs",
        note: "The most widely cited public description of RAW containers, useful for cross-checking CR2's private IFD and strip layout.",
      },
    ],
  },
  tiff: { zh: [TIFF_SPEC.zh], en: [TIFF_SPEC.en] },
  dng: {
    zh: [
      {
        name: "DNG 1.4 规范（Adobe，Wayback 存档）",
        url: "https://web.archive.org/web/20220130173101/https://www.adobe.com/content/dam/acom/en/products/photoshop/pdfs/dng_spec_1.4.0.0.pdf",
        note: "Adobe 官方的 DNG 1.4 规范（Adobe 的下载链接对非浏览器请求返回 403，故给出实测可访问的存档副本）：DNGVersion、UniqueCameraModel、SubIFD 组织与 CFA / LinearRaw 都在此定义。",
      },
      {
        name: "DNG 标签表（ExifTool）",
        url: "https://exiftool.org/TagNames/DNG.html",
        note: "社区维护、被广泛引用的标签表，用来核对 0xC612 / 0xC614 与其余 DNG 私有标签的编号。",
      },
    ],
    en: [
      {
        name: "DNG 1.4 specification (Adobe, Wayback copy)",
        url: "https://web.archive.org/web/20220130173101/https://www.adobe.com/content/dam/acom/en/products/photoshop/pdfs/dng_spec_1.4.0.0.pdf",
        note: "Adobe's own DNG 1.4 specification (Adobe's download link returns 403 to non-browser requests, so this is a verified archive copy): DNGVersion, UniqueCameraModel, the SubIFD layout and CFA / LinearRaw are defined here.",
      },
      {
        name: "DNG tag list (ExifTool)",
        url: "https://exiftool.org/TagNames/DNG.html",
        note: "A community-maintained, widely cited tag table for cross-checking 0xC612 / 0xC614 and the other DNG-private tag numbers.",
      },
    ],
  },
  arw: {
    zh: [
      {
        name: "TIFF 6.0 规范（Adobe）",
        url: TIFF_SPEC.zh.url,
        note: "ARW 的容器就是 TIFF 6.0：IFD、12 字节条目与条带 / 瓦片标签都沿用这份规范；索尼未公开 ARW 私有标签的规范。",
      },
      {
        name: "ExifTool 的 Sony 标签定义",
        url: "https://exiftool.org/TagNames/Sony.html",
        note: "社区维护、被广泛引用的标签表，用来核对 ARW 里索尼私有标签与 MakerNote 覆盖的范围。",
      },
      {
        name: "LibRaw 文档",
        url: "https://www.libraw.org/docs",
        note: "最常被引用的公开 RAW 容器说明，用来交叉核对 SubIFD 与条带组织。",
      },
    ],
    en: [
      {
        name: "TIFF 6.0 specification (Adobe)",
        url: TIFF_SPEC.en.url,
        note: "An ARW container is TIFF 6.0: IFDs, 12-byte entries and the strip / tile tags all follow this specification; Sony does not publish a specification for ARW's private tags.",
      },
      {
        name: "ExifTool Sony tag definitions",
        url: "https://exiftool.org/TagNames/Sony.html",
        note: "A community-maintained, widely cited tag table for cross-checking the scope of Sony's private tags and the MakerNote.",
      },
      {
        name: "LibRaw documentation",
        url: "https://www.libraw.org/docs",
        note: "The most widely cited public description of RAW containers, useful for cross-checking the SubIFD and strip layout.",
      },
    ],
  },
  nef: {
    zh: [
      {
        name: "TIFF 6.0 规范（Adobe）",
        url: TIFF_SPEC.zh.url,
        note: "NEF 的容器同样是 TIFF 6.0，IFD 与条带 / 瓦片标签沿用这份规范；尼康未公开 NEF 私有标签与 MakerNote 的规范。",
      },
      {
        name: "ExifTool 的 Nikon 标签定义",
        url: "https://exiftool.org/TagNames/Nikon.html",
        note: "社区维护、被广泛引用的标签表，含尼康 MakerNote 的私有标签编号，本站只按字节区间列出这一段。",
      },
      {
        name: "LibRaw 文档",
        url: "https://www.libraw.org/docs",
        note: "最常被引用的公开 RAW 容器说明，用来交叉核对 SubIFD 与压缩方式。",
      },
    ],
    en: [
      {
        name: "TIFF 6.0 specification (Adobe)",
        url: TIFF_SPEC.en.url,
        note: "A NEF container is TIFF 6.0 as well, so IFDs and the strip / tile tags follow this specification; Nikon does not publish its private NEF tags or MakerNote layout.",
      },
      {
        name: "ExifTool Nikon tag definitions",
        url: "https://exiftool.org/TagNames/Nikon.html",
        note: "A community-maintained, widely cited tag table that includes Nikon's private MakerNote tags; this site only reports that block as a byte range.",
      },
      {
        name: "LibRaw documentation",
        url: "https://www.libraw.org/docs",
        note: "The most widely cited public description of RAW containers, useful for cross-checking the SubIFD and compression schemes.",
      },
    ],
  },
  raf: {
    zh: [
      {
        name: "LibRaw 文档",
        url: "https://www.libraw.org/docs",
        note: "富士的大端头部、CFA 参数表记录与 CFA 数据区在 LibRaw 的 `parse_fuji` 里正是这么读的，用来交叉核对偏移 84 / 92 与记录结构。",
      },
      {
        name: "ExifTool 的 FujiFilm 标签定义",
        url: "https://exiftool.org/TagNames/FujiFilm.html",
        note: "社区维护、被广泛引用的标签表，含 RAF 段落的公开整理。",
      },
      {
        name: "RAF 容器结构整理（文件格式 wiki）",
        url: "https://fileformats.archiveteam.org/wiki/Fujifilm_RAF",
        note: "公开整理的偏移表：0x54 / 0x58 是内嵌 JPEG、0x5C 起是 CFA 参数表、0x64 起是 CFA 数据，整数一律大端。",
      },
    ],
    en: [
      {
        name: "LibRaw documentation",
        url: "https://www.libraw.org/docs",
        note: "Fujifilm's big-endian header, CFA header records and CFA data area are read exactly this way by LibRaw's `parse_fuji`, which is what the offsets 84 / 92 and the record layout were cross-checked against.",
      },
      {
        name: "ExifTool FujiFilm tag definitions",
        url: "https://exiftool.org/TagNames/FujiFilm.html",
        note: "A community-maintained, widely cited tag table that includes the RAF section.",
      },
      {
        name: "RAF container layout notes (file formats wiki)",
        url: "https://fileformats.archiveteam.org/wiki/Fujifilm_RAF",
        note: "A public offset table: 0x54 / 0x58 hold the embedded JPEG, 0x5C starts the CFA header and 0x64 starts the CFA data, with every integer big endian.",
      },
    ],
  },
  crw: {
    zh: [
      {
        name: "LibRaw 文档",
        url: "https://www.libraw.org/docs",
        note: "Canon 未公开 CIFF（CRW）规范；这份文档与项目解析器的 CIFF 头、堆区与目录记录是对得上的公开说明。",
      },
      {
        name: "ExifTool 的 Canon 标签定义",
        url: "https://exiftool.org/TagNames/Canon.html",
        note: "社区维护、被广泛引用的标签表，可用于核对 CRW 记录标签的含义。",
      },
    ],
    en: [
      {
        name: "LibRaw documentation",
        url: "https://www.libraw.org/docs",
        note: "Canon has not published a CIFF (CRW) specification; this documentation matches the CIFF header, heap and directory records the parser reads.",
      },
      {
        name: "ExifTool Canon tag definitions",
        url: "https://exiftool.org/TagNames/Canon.html",
        note: "A community-maintained, widely cited tag table for cross-checking what CRW record tags mean.",
      },
    ],
  },
  jpeg: {
    zh: [
      {
        name: "ITU-T T.81（JPEG 规范）",
        url: "https://www.w3.org/Graphics/JPEG/itu-t81.pdf",
        note: "JPEG 的正式规范：标记段、帧头、量化与霍夫曼表、扫描与熵编码数据都在此定义。",
      },
      {
        name: "JFIF 1.02 规范",
        url: "https://www.w3.org/Graphics/JPEG/jfif3.pdf",
        note: "约定 `APP0` 里 JFIF 段的字段，也是绝大多数 JPEG 文件开头的来源。",
      },
    ],
    en: [
      {
        name: "ITU-T T.81 (the JPEG specification)",
        url: "https://www.w3.org/Graphics/JPEG/itu-t81.pdf",
        note: "The formal JPEG specification: marker segments, frame headers, quantisation and Huffman tables, scans and entropy-coded data.",
      },
      {
        name: "JFIF 1.02 specification",
        url: "https://www.w3.org/Graphics/JPEG/jfif3.pdf",
        note: "Defines the fields of the JFIF `APP0` segment that most JPEG files start with.",
      },
    ],
  },
  png: {
    zh: [
      {
        name: "PNG 规范（W3C，第三版）",
        url: "https://www.w3.org/TR/png-3/",
        note: "W3C 的 PNG 规范：8 字节签名、块结构与 CRC、`IHDR` / `PLTE` / `IDAT` / `IEND` 各块的字段。",
      },
    ],
    en: [
      {
        name: "PNG specification (W3C, third edition)",
        url: "https://www.w3.org/TR/png-3/",
        note: "The W3C PNG specification: the 8-byte signature, chunk structure and CRC, and the fields of `IHDR`, `PLTE`, `IDAT` and `IEND`.",
      },
    ],
  },
  gif: {
    zh: [
      {
        name: "GIF89a 规范",
        url: "https://www.w3.org/Graphics/GIF/spec-gif89a.txt",
        note: "GIF89a 的原文（W3C 归档）：签名与版本、逻辑屏幕描述符、图形控制扩展、图像描述符与数据子块。",
      },
    ],
    en: [
      {
        name: "GIF89a specification",
        url: "https://www.w3.org/Graphics/GIF/spec-gif89a.txt",
        note: "The original GIF89a text hosted by W3C: signature and version, logical screen descriptor, graphic control extension, image descriptors and data sub-blocks.",
      },
    ],
  },
  bmp: {
    zh: [
      {
        name: "BITMAPFILEHEADER 结构（Microsoft Learn）",
        url: "https://learn.microsoft.com/en-us/windows/win32/api/wingdi/ns-wingdi-bitmapfileheader",
        note: "14 字节文件头的官方定义：`bfType` / `bfSize` / `bfOffBits` 等字段。",
      },
      {
        name: "BITMAPINFOHEADER 结构（Microsoft Learn）",
        url: "https://learn.microsoft.com/en-us/windows/win32/api/wingdi/ns-wingdi-bitmapinfoheader",
        note: "紧随其后的信息头：宽高、位深、压缩方式与像素数据布局。",
      },
    ],
    en: [
      {
        name: "BITMAPFILEHEADER structure (Microsoft Learn)",
        url: "https://learn.microsoft.com/en-us/windows/win32/api/wingdi/ns-wingdi-bitmapfileheader",
        note: "The official definition of the 14-byte file header including `bfType`, `bfSize` and `bfOffBits`.",
      },
      {
        name: "BITMAPINFOHEADER structure (Microsoft Learn)",
        url: "https://learn.microsoft.com/en-us/windows/win32/api/wingdi/ns-wingdi-bitmapinfoheader",
        note: "The info header that follows: width, height, bit depth, compression and the pixel layout.",
      },
    ],
  },
  pdf: { zh: [PDF_SPEC.zh], en: [PDF_SPEC.en] },
  ai: {
    zh: [
      PDF_SPEC.zh,
      {
        name: "Adobe Illustrator Artwork（公开整理）",
        url: "https://en.wikipedia.org/wiki/Adobe_Illustrator_Artwork",
        note: "Adobe 未公开完整的 AI 私有数据规范；这份条目汇总了版本标记与 PDF 兼容层的公开信息，只作参考。",
      },
    ],
    en: [
      PDF_SPEC.en,
      {
        name: "Adobe Illustrator Artwork (public summary)",
        url: "https://en.wikipedia.org/wiki/Adobe_Illustrator_Artwork",
        note: "Adobe does not publish a complete specification of the private AI data; this entry summarises the public knowledge of version markers and the PDF-compatible layer.",
      },
    ],
  },
  cdr: {
    zh: [
      {
        name: "CorelDRAW 官方格式说明",
        url: "https://www.coreldraw.com/en/product/coreldraw/",
        note: "CDR 由 Corel 维护，没有公开的 RIFF 记录规范；官方页面只说明它能读写哪些格式。",
      },
      {
        name: "CorelDRAW（公开整理）",
        url: "https://en.wikipedia.org/wiki/CorelDRAW",
        note: "被广泛引用的公开整理，含 CDR 沿革与 RIFF 容器的少量信息，用来交叉核对表单类型。",
      },
    ],
    en: [
      {
        name: "CorelDRAW official format notes",
        url: "https://www.coreldraw.com/en/product/coreldraw/",
        note: "CDR is maintained by Corel and has no public RIFF record specification; the official page only lists the formats it reads and writes.",
      },
      {
        name: "CorelDRAW (public summary)",
        url: "https://en.wikipedia.org/wiki/CorelDRAW",
        note: "A widely cited summary covering CDR's history and the little that is public about its RIFF container.",
      },
    ],
  },
  zip: {
    zh: [
      {
        name: "ZIP 应用说明 APPNOTE（PKWARE）",
        url: "https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT",
        note: "ZIP 的权威定义：本地文件头、中央目录与 EOCD 的字段、压缩方式与 CRC 都在这里。",
      },
    ],
    en: [
      {
        name: "ZIP APPNOTE (PKWARE)",
        url: "https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT",
        note: "The authoritative ZIP definition: fields of local headers, the central directory and the EOCD, plus compression methods and CRC.",
      },
    ],
  },
  rar: {
    zh: [
      {
        name: "RAR 5.0 归档格式（RARLAB 官方技术说明）",
        url: "https://www.rarlab.com/technote.htm",
        note: "RAR 5.0 的一手定义：签名、vint 编码、通用块格式与扩展区、主/文件/服务/加密/结束头各字段、DATA 区与压缩信息位域。",
      },
      {
        name: "UnRAR 源码（RARLAB 官方发布）",
        url: "https://www.rarlab.com/rar_add.htm",
        note: "RAR 1.5–4.x 的块头、文件头字段顺序与扩展时间编码没有单独的规范文档，官方实现在 UnRAR 源码的 `arcread.cpp` / `headers.hpp` 里，本站按这份代码核对。",
      },
    ],
    en: [
      {
        name: "RAR 5.0 archive format (RARLAB technical note)",
        url: "https://www.rarlab.com/technote.htm",
        note: "The first-hand RAR 5.0 definition: signature, vint encoding, the general block and extra area formats, the main/file/service/encryption/end headers, the data area and the compression information bits.",
      },
      {
        name: "UnRAR source (published by RARLAB)",
        url: "https://www.rarlab.com/rar_add.htm",
        note: "RAR 1.5–4.x has no separate specification document; block headers, the file header field order and the extended time encoding are defined by RARLAB's own implementation in `arcread.cpp` / `headers.hpp`, which is what this site follows.",
      },
    ],
  },
  "7z": {
    zh: [
      {
        name: "7z 格式说明（7-Zip 官方源码文档 DOC/7zFormat.txt）",
        url: "https://github.com/ip7z/7zip/blob/main/DOC/7zFormat.txt",
        note: "7z 的一手定义：签名头与起始头、UINT64 的变长编码、属性 ID，以及 PackInfo / Coders Info / SubStreams Info / FilesInfo 的字段顺序。",
      },
      {
        name: "7-Zip 方法 ID 表（DOC/Methods.txt）",
        url: "https://github.com/ip7z/7zip/blob/main/DOC/Methods.txt",
        note: "压缩与加密方法的官方 ID 对照：`00` 复制、`21` LZMA2、`03 01 01` LZMA、`03 04 01` PPMd、`06 F1 07 01` 7zAES 等，页面上的方法名都按这张表。",
      },
    ],
    en: [
      {
        name: "7z format description (7-Zip documentation DOC/7zFormat.txt)",
        url: "https://github.com/ip7z/7zip/blob/main/DOC/7zFormat.txt",
        note: "The first-hand 7z definition: signature and start headers, the variable-length UINT64 encoding, property IDs and the field order of PackInfo / Coders Info / SubStreams Info / FilesInfo.",
      },
      {
        name: "7-Zip method ID table (DOC/Methods.txt)",
        url: "https://github.com/ip7z/7zip/blob/main/DOC/Methods.txt",
        note: "The official compression and encryption method IDs: `00` copy, `21` LZMA2, `03 01 01` LZMA, `03 04 01` PPMd, `06 F1 07 01` 7zAES and so on — the method names on this page come from this table.",
      },
    ],
  },
  epub: {
    zh: [
      {
        name: "EPUB 3.3 规范（W3C）",
        url: "https://www.w3.org/TR/epub-33/",
        note: "EPUB 的 W3C 规范：OCF 容器（`mimetype`、`META-INF/container.xml`）与出版物的包文档（OPF）。",
      },
    ],
    en: [
      {
        name: "EPUB 3.3 specification (W3C)",
        url: "https://www.w3.org/TR/epub-33/",
        note: "The W3C EPUB specification: the OCF container (`mimetype`, `META-INF/container.xml`) and the package document (OPF).",
      },
    ],
  },
  text: {
    zh: [
      {
        name: "RFC 8259（JSON）",
        url: "https://www.rfc-editor.org/rfc/rfc8259",
        note: "JSON 的 IETF 标准，规定语法与编码；本站在此基础上只做层级展示，不做 schema 校验。",
      },
      {
        name: "WHATWG HTML 标准",
        url: "https://html.spec.whatwg.org/multipage/",
        note: "HTML 的现行标准（解析规则与元素语义），也是判断「这是不是 HTML」时的依据。",
      },
      {
        name: "CommonMark 规范",
        url: "https://spec.commonmark.org/",
        note: "Markdown 的事实标准，界定标题、列表、代码块等块级结构。",
      },
    ],
    en: [
      {
        name: "RFC 8259 (JSON)",
        url: "https://www.rfc-editor.org/rfc/rfc8259",
        note: "The IETF standard for JSON syntax and encoding; the tool only renders the hierarchy and never validates against a schema.",
      },
      {
        name: "WHATWG HTML Standard",
        url: "https://html.spec.whatwg.org/multipage/",
        note: "The living HTML standard (parsing rules and element semantics) that decides what counts as HTML here.",
      },
      {
        name: "CommonMark specification",
        url: "https://spec.commonmark.org/",
        note: "The de facto Markdown standard defining headings, lists and code blocks.",
      },
    ],
  },
  signature: {
    zh: [
      {
        name: "IANA 媒体类型注册表",
        url: "https://www.iana.org/assignments/media-types/media-types.xhtml",
        note: "文件类型与 MIME 名称的官方登记处；签名表里的类型名以它为准。",
      },
      {
        name: "文件签名列表（公开整理）",
        url: "https://en.wikipedia.org/wiki/List_of_file_signatures",
        note: "文件头签名没有统一的国际标准，这份被广泛引用的整理用来交叉核对十六进制取值。",
      },
    ],
    en: [
      {
        name: "IANA media types registry",
        url: "https://www.iana.org/assignments/media-types/media-types.xhtml",
        note: "The official registry of media types and their names; the type names in the signature table follow it.",
      },
      {
        name: "List of file signatures (public summary)",
        url: "https://en.wikipedia.org/wiki/List_of_file_signatures",
        note: "There is no single international standard for file signatures; this widely cited list is used to cross-check the hex values.",
      },
    ],
  },
}

/**
 * 拼出页面末尾的「官方规范与定义」一节。
 * 渲染版（`FormatPage`）与构建期 noscript 都调用它，保证两侧文案、顺序、链接完全一致。
 */
export function officialSpecSection(locale: "zh" | "en", page: FormatPageId): SiteSection {
  const items = SPECS[page][locale]
  return {
    id: "official",
    heading: HEADING[locale],
    blocks: [{ type: "extern", items }],
  }
}
