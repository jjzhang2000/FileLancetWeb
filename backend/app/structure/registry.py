"""格式注册表：以结构种类为核心描述每种格式的分析与展示能力。

匹配顺序即优先级：先按扩展名，再按扩展名推断的 MIME，最后按内容检测的 MIME。
新增格式只需在 FORMATS 中登记，并（可选）提供结构构建函数。
"""

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Callable

from app.services.file_service import mime_family
from app.structure.adapters import (
    ai,
    arw,
    bmp,
    cdr,
    cr2,
    crw,
    css_tree,
    dng,
    epub,
    gif,
    jpeg,
    json_tree,
    markup_tree,
    nef,
    pdf,
    png,
    psd,
    raf,
    rar,
    seven_zip,
    tiff,
    zip_tree,
)
from app.structure.model import (
    NodeKind,
    StructureReference,
    StructureResult,
)


# 惰性结构构建函数：按节点路径与子项分页返回，避免一次性解析整份大文件
PagedStructureBuilder = Callable[..., StructureResult]


@dataclass(frozen=True)
class FormatSpec:
    """一种格式的结构种类与分析能力描述。"""

    id: str
    label: str
    # label 的英文版（界面按语言取；为空时前端回退中文）
    label_en: str = ""
    kind: NodeKind = NodeKind.BYTES
    extensions: frozenset[str] = frozenset()
    mimes: frozenset[str] = frozenset()
    mime_prefixes: tuple[str, ...] = ()
    # 内容检测出的 MIME 也算命中（用于纠正错误扩展名）
    detected_mimes: frozenset[str] = frozenset()
    # 结构格式的文件头签名：扩展名与内容不符时不给结构能力
    signatures: tuple[bytes, ...] = ()
    image_preview: bool = False
    markdown_preview: bool = False
    # 书籍预览：按 OPF 阅读顺序逐章渲染（EPUB）
    epub_book_preview: bool = False
    # 书籍预览：按页渲染（PDF）
    pdf_book_preview: bool = False
    # 惰性构建：结构很大、需要按节点分页展开时使用（JSON / XML / JPEG 等）
    paged_builder: PagedStructureBuilder | None = None
    # 图片预览数据提供器：浏览器不能直接解码的容器（CR2 / CRW）从内嵌 JPEG 取图；
    # 返回 (原始字节, MIME)，找不到可用图片时抛 LazyStructureError
    image_preview_provider: Callable[[Path], tuple[bytes, str]] | None = None
    references: tuple[StructureReference, ...] = ()


# 图片扩展名（与原前端 IMAGE_EXTS 保持一致）
IMAGE_EXTS = frozenset({
    "jpg", "jpeg", "tiff", "tif", "webp", "heic", "heif", "png", "gif",
    "bmp", "psd", "psb",
    "cr2", "crw", "nef", "arw", "dng", "orf", "rw2", "raf", "pef",
})


JPEG_FORMAT = FormatSpec(
    id="jpeg",
    label="JPEG 图片",
    label_en="JPEG image",
    kind=NodeKind.TREE,
    extensions=frozenset({"jpg", "jpeg", "jpe", "jfif"}),
    mimes=frozenset({"image/jpeg"}),
    detected_mimes=frozenset({"image/jpeg"}),
    signatures=(b"\xff\xd8",),
    image_preview=True,
    paged_builder=jpeg.build_result,
    references=jpeg.JPEG_REFERENCES,
)

TIFF_FORMAT = FormatSpec(
    id="tiff",
    label="TIFF 图片",
    label_en="TIFF image",
    kind=NodeKind.TREE,
    extensions=frozenset({"tif", "tiff"}),
    mimes=frozenset({"image/tiff"}),
    # filetype 对 CR2 内容会给出 image/x-canon-cr2；按 TIFF 容器记录即可，
    # .cr2 扩展名在 match() 里优先走 CR2（含私有 IFD）
    detected_mimes=frozenset({"image/tiff", "image/x-canon-cr2"}),
    signatures=(b"II*\x00", b"MM\x00*"),
    image_preview=True,
    paged_builder=tiff.build_result,
    references=tiff.TIFF_REFERENCES,
)

# CR2 是 TIFF 变体：签名包含 TIFF 头 + CR2 版本标记（偏移 8）。
# 不登记 detected_mimes，避免把普通 TIFF 抢成 CR2；扩展名 .cr2 且内容检测为
# TIFF / Canon CR2 时的优先规则见 match()。
CR2_FORMAT = FormatSpec(
    id="cr2",
    label="CR2 图片",
    label_en="CR2 image",
    kind=NodeKind.TREE,
    extensions=frozenset({"cr2"}),
    mimes=frozenset({"image/cr2", "image/x-canon-cr2"}),
    signatures=(
        b"II*\x00\x10\x00\x00\x00CR\x02",
        b"MM\x00*\x00\x00\x00\x10CR\x02",
    ),
    image_preview=True,
    paged_builder=cr2.build_result,
    image_preview_provider=cr2.preview_jpeg,
    references=cr2.CR2_REFERENCES,
)

# CRW 是佳能 CIFF 容器：II + 头长度 26 + HEAPCCDR 标记（HEAPJPGM 是 CIFF 的
# JPEG 变体）。签名足够具体，不会与 TIFF / JPEG 互相认领。
CRW_FORMAT = FormatSpec(
    id="crw",
    label="CRW 图片",
    label_en="CRW image",
    kind=NodeKind.TREE,
    extensions=frozenset({"crw"}),
    mimes=frozenset({"image/crw", "image/x-canon-crw"}),
    signatures=crw.SIGNATURES,
    image_preview=True,
    paged_builder=crw.build_result,
    image_preview_provider=crw.preview_jpeg,
    references=crw.CRW_REFERENCES,
)

# TIFF 派生的厂商 RAW：DNG / ARW / NEF 与 TIFF 共用同一个文件头签名，因此都不登记
# detected_mimes，避免把普通 TIFF 抢成 RAW；只有扩展名匹配且内容检测为 TIFF 族时
# 才优先走各自适配器（见 match()），.tif / .tiff 仍按 TIFF 解析。
DNG_FORMAT = FormatSpec(
    id="dng",
    label="DNG 图片",
    label_en="DNG image",
    kind=NodeKind.TREE,
    extensions=frozenset({"dng"}),
    mimes=frozenset({"image/dng", "image/x-dng", "image/x-adobe-dng"}),
    signatures=(b"II*\x00", b"MM\x00*"),
    image_preview=True,
    paged_builder=dng.build_result,
    image_preview_provider=dng.preview_jpeg,
    references=dng.DNG_REFERENCES,
)

ARW_FORMAT = FormatSpec(
    id="arw",
    label="ARW 图片",
    label_en="ARW image",
    kind=NodeKind.TREE,
    extensions=frozenset({"arw"}),
    mimes=frozenset({"image/arw", "image/x-sony-arw"}),
    signatures=(b"II*\x00", b"MM\x00*"),
    image_preview=True,
    paged_builder=arw.build_result,
    image_preview_provider=arw.preview_jpeg,
    references=arw.ARW_REFERENCES,
)

NEF_FORMAT = FormatSpec(
    id="nef",
    label="NEF 图片",
    label_en="NEF image",
    kind=NodeKind.TREE,
    extensions=frozenset({"nef"}),
    mimes=frozenset({"image/nef", "image/x-nikon-nef"}),
    signatures=(b"II*\x00", b"MM\x00*"),
    image_preview=True,
    paged_builder=nef.build_result,
    image_preview_provider=nef.preview_jpeg,
    references=nef.NEF_REFERENCES,
)

# RAF 是富士的私有容器：定长头 + 内嵌 TIFF 元数据 + 内嵌 JPEG 预览，
# 签名与 TIFF / CIFF 都不重合，按扩展名或内容签名都能命中。
RAF_FORMAT = FormatSpec(
    id="raf",
    label="RAF 图片",
    label_en="RAF image",
    kind=NodeKind.TREE,
    extensions=frozenset({"raf"}),
    mimes=frozenset({"image/raf", "image/x-fuji-raf"}),
    signatures=(raf.SIGNATURE,),
    image_preview=True,
    paged_builder=raf.build_result,
    image_preview_provider=raf.preview_jpeg,
    references=raf.RAF_REFERENCES,
)

# 扩展名 → TIFF 派生 RAW 的注册项（match() 里的内容优先分流用）
TIFF_RAW_FORMATS: dict[str, FormatSpec] = {
    "dng": DNG_FORMAT,
    "arw": ARW_FORMAT,
    "nef": NEF_FORMAT,
}

# 内容检测给这些 MIME 时才把 .dng / .arw / .nef 交给各自的适配器
TIFF_RAW_MIMES = frozenset(
    {"image/tiff", "image/x-tiff"}
    | {mime for spec in TIFF_RAW_FORMATS.values() for mime in spec.mimes}
)

PNG_FORMAT = FormatSpec(
    id="png",
    label="PNG 图片",
    label_en="PNG image",
    kind=NodeKind.TREE,
    extensions=frozenset({"png"}),
    mimes=frozenset({"image/png"}),
    detected_mimes=frozenset({"image/png"}),
    signatures=(png.SIGNATURE,),
    image_preview=True,
    paged_builder=png.build_result,
    references=png.PNG_REFERENCES,
)

GIF_FORMAT = FormatSpec(
    id="gif",
    label="GIF 图片",
    label_en="GIF image",
    kind=NodeKind.TREE,
    extensions=frozenset({"gif"}),
    mimes=frozenset({"image/gif"}),
    detected_mimes=frozenset({"image/gif"}),
    signatures=gif.SIGNATURES,
    image_preview=True,
    paged_builder=gif.build_result,
    references=gif.GIF_REFERENCES,
)

# BMP：扩展名在不同平台会推成 image/bmp 或 image/x-ms-bmp，内容检测统一是 image/bmp
BMP_FORMAT = FormatSpec(
    id="bmp",
    label="BMP 图片",
    label_en="BMP image",
    kind=NodeKind.TREE,
    extensions=frozenset({"bmp", "dib"}),
    mimes=frozenset({"image/bmp", "image/x-bmp", "image/x-ms-bmp"}),
    detected_mimes=frozenset({"image/bmp", "image/x-ms-bmp", "image/x-bmp"}),
    signatures=(bmp.SIGNATURE,),
    image_preview=True,
    paged_builder=bmp.build_result,
    references=bmp.BMP_REFERENCES,
)

# PSD：.psb 是同一签名的 PSB 大文件版本，结构树里明确给「暂不支持」的可读说明
PSD_FORMAT = FormatSpec(
    id="psd",
    label="PSD 图片",
    label_en="PSD image",
    kind=NodeKind.TREE,
    extensions=frozenset({"psd", "psb"}),
    mimes=frozenset({
        "image/vnd.adobe.photoshop", "image/x-photoshop", "application/x-photoshop",
    }),
    detected_mimes=frozenset({
        "image/vnd.adobe.photoshop", "image/x-photoshop", "application/x-photoshop",
    }),
    signatures=(psd.SIGNATURE,),
    image_preview=True,
    paged_builder=psd.build_result,
    references=psd.PSD_REFERENCES,
)

IMAGE_FORMAT = FormatSpec(
    id="image",
    label="图片",
    label_en="Image",
    kind=NodeKind.BYTES,
    extensions=IMAGE_EXTS,
    image_preview=True,
)

# 压缩包：条目取自中央目录，结构按条目分页；扩展名在不同平台会推成
# application/zip 或 application/x-zip-compressed，两者都登记
ZIP_FORMAT = FormatSpec(
    id="zip",
    label="ZIP 压缩包",
    label_en="ZIP archive",
    kind=NodeKind.TREE,
    extensions=frozenset({"zip"}),
    mimes=frozenset({
        "application/zip", "application/x-zip-compressed", "application/x-zip",
    }),
    detected_mimes=frozenset({"application/zip", "application/x-zip-compressed"}),
    signatures=zip_tree.SIGNATURES,
    paged_builder=zip_tree.build_result,
    references=zip_tree.ZIP_REFERENCES,
)

# RAR：结构按头部链惰性分页；RAR 1.5–4.x 与 RAR 5.0 两套容器由适配器按签名分流。
# 扩展名推断的 MIME 在各平台会给出 application/vnd.rar 或 application/x-rar-compressed
RAR_FORMAT = FormatSpec(
    id="rar",
    label="RAR 压缩包",
    label_en="RAR archive",
    kind=NodeKind.TREE,
    extensions=frozenset({"rar"}),
    mimes=frozenset({
        "application/vnd.rar", "application/x-rar-compressed",
        "application/x-rar", "application/rar",
    }),
    detected_mimes=frozenset({
        "application/vnd.rar", "application/x-rar-compressed",
    }),
    signatures=rar.SIGNATURES,
    paged_builder=rar.build_result,
    references=rar.RAR_REFERENCES,
)

# 7z：签名头 + 打包流 + （通常是压缩过的）头部，结构按头部里的条目表惰性分页
SEVEN_ZIP_FORMAT = FormatSpec(
    id="7z",
    label="7z 压缩包",
    label_en="7z archive",
    kind=NodeKind.TREE,
    extensions=frozenset({"7z"}),
    mimes=frozenset({
        "application/x-7z-compressed", "application/7z-compressed",
    }),
    detected_mimes=frozenset({"application/x-7z-compressed"}),
    signatures=seven_zip.SIGNATURES,
    paged_builder=seven_zip.build_result,
    references=seven_zip.SEVEN_ZIP_REFERENCES,
)

# EPUB 是 ZIP 之上的书籍格式：容器层复用 ZIP 适配器，语义层由 epub 适配器补
EPUB_FORMAT = FormatSpec(
    id="epub",
    label="EPUB 电子书",
    label_en="EPUB e-book",
    kind=NodeKind.TREE,
    extensions=frozenset({"epub"}),
    mimes=frozenset({"application/epub+zip"}),
    detected_mimes=frozenset({"application/epub+zip"}),
    signatures=zip_tree.SIGNATURES,
    epub_book_preview=True,
    paged_builder=epub.build_result,
    references=epub.EPUB_REFERENCES,
)

# PDF 也是「书籍」类格式：整体预览按页渲染，结构按对象/页面树惰性展开
PDF_FORMAT = FormatSpec(
    id="pdf",
    label="PDF 文档",
    label_en="PDF document",
    kind=NodeKind.TREE,
    extensions=frozenset({"pdf"}),
    mimes=frozenset({"application/pdf", "application/x-pdf"}),
    detected_mimes=frozenset({"application/pdf"}),
    signatures=(pdf.SIGNATURE,),
    pdf_book_preview=True,
    paged_builder=pdf.build_result,
    references=pdf.PDF_REFERENCES,
)

# AI 与 PDF 共用 %PDF 文件头（Illustrator 9 起的 PDF 兼容版本），老版本则是
# PostScript（%!PS）。这里不登记 detected_mimes，避免把普通 PDF / EPS 误判成 AI；
# 扩展名 .ai 的内容优先规则见 match()。PDF 预览由 analysis_service 按容器形态放行。
AI_FORMAT = FormatSpec(
    id="ai",
    label="AI 矢量图",
    label_en="AI vector graphic",
    kind=NodeKind.TREE,
    extensions=frozenset({"ai"}),
    mimes=frozenset({
        "application/illustrator", "application/x-illustrator",
        "application/vnd.adobe.illustrator",
    }),
    pdf_book_preview=True,
    paged_builder=ai.build_result,
    references=ai.AI_REFERENCES,
)

# CDR：CorelDRAW 3.0–X5 的 RIFF 容器（RIFF + 表单类型 CDR9/CDRE …）。
# 表单类型（偏移 8）由适配器校验；签名只做 RIFF 前缀的粗筛。
CDR_FORMAT = FormatSpec(
    id="cdr",
    label="CDR 矢量图",
    label_en="CDR vector graphic",
    kind=NodeKind.TREE,
    extensions=frozenset({"cdr"}),
    mimes=frozenset({
        "image/vnd.corel-draw", "application/x-cdr", "application/cdr",
        "application/coreldraw",
    }),
    signatures=(cdr.SIGNATURE,),
    paged_builder=cdr.build_result,
    references=cdr.CDR_REFERENCES,
)

MARKDOWN_FORMAT = FormatSpec(
    id="markdown",
    label="Markdown 文本",
    label_en="Markdown text",
    kind=NodeKind.LIST,
    extensions=frozenset({"md", "markdown"}),
    mimes=frozenset({"text/markdown"}),
    markdown_preview=True,
)

# JSON 仍是文本（list），源文按行分页；结构由惰性适配器按节点展开成 tree
JSON_FORMAT = FormatSpec(
    id="json",
    label="JSON 数据",
    label_en="JSON data",
    kind=NodeKind.LIST,
    extensions=frozenset({"json", "jsonc", "geojson"}),
    mimes=frozenset({"application/json", "application/geo+json"}),
    detected_mimes=frozenset({"application/json"}),
    paged_builder=json_tree.build_result,
    references=json_tree.JSON_REFERENCES,
)

# XML / HTML / CSS 都是文本（list，源文按行分页），结构由惰性适配器按节点展开。
# 匹配顺序在 TEXT_FORMAT 之前：否则 text/css 会被 mime_prefixes 的 text/ 先截走。
XML_FORMAT = FormatSpec(
    id="xml",
    label="XML 文档",
    label_en="XML document",
    kind=NodeKind.LIST,
    extensions=frozenset({
        "xml", "xsl", "xslt", "svg", "xsd", "plist", "rss", "atom", "bpmn",
    }),
    mimes=frozenset({"application/xml", "text/xml", "image/svg+xml"}),
    detected_mimes=frozenset({"application/xml"}),
    paged_builder=partial(markup_tree.build_result, mode="xml"),
    references=markup_tree.XML_REFERENCES,
)

HTML_FORMAT = FormatSpec(
    id="html",
    label="HTML 文档",
    label_en="HTML document",
    kind=NodeKind.LIST,
    extensions=frozenset({"html", "htm", "xhtml"}),
    mimes=frozenset({"text/html", "application/xhtml+xml"}),
    paged_builder=partial(markup_tree.build_result, mode="html"),
    references=markup_tree.HTML_REFERENCES,
)

CSS_FORMAT = FormatSpec(
    id="css",
    label="CSS 样式表",
    label_en="CSS stylesheet",
    kind=NodeKind.LIST,
    extensions=frozenset({"css"}),
    mimes=frozenset({"text/css"}),
    paged_builder=css_tree.build_result,
    references=css_tree.CSS_REFERENCES,
)

TEXT_FORMAT = FormatSpec(
    id="text",
    label="纯文本",
    label_en="Plain text",
    kind=NodeKind.LIST,
    extensions=frozenset({"txt"}),
    mimes=frozenset({"application/json", "application/xml"}),
    mime_prefixes=("text/",),
    # 内容检测出的结构化文本同样按文本展示
    detected_mimes=frozenset(
        {"text/plain", "application/json", "application/xml"}
    ),
)

BINARY_FORMAT = FormatSpec(
    id="binary",
    label="二进制文件",
    label_en="Binary file",
    kind=NodeKind.BYTES,
)

# 顺序即匹配优先级
FORMATS: tuple[FormatSpec, ...] = (
    JPEG_FORMAT,
    TIFF_FORMAT,
    CR2_FORMAT,
    CRW_FORMAT,
    DNG_FORMAT,
    ARW_FORMAT,
    NEF_FORMAT,
    RAF_FORMAT,
    PNG_FORMAT,
    GIF_FORMAT,
    BMP_FORMAT,
    PSD_FORMAT,
    EPUB_FORMAT,
    CDR_FORMAT,
    AI_FORMAT,
    PDF_FORMAT,
    ZIP_FORMAT,
    RAR_FORMAT,
    SEVEN_ZIP_FORMAT,
    IMAGE_FORMAT,
    MARKDOWN_FORMAT,
    JSON_FORMAT,
    XML_FORMAT,
    HTML_FORMAT,
    CSS_FORMAT,
    TEXT_FORMAT,
)


def match(filename: str, mime_type: str, mime_detected: str | None) -> FormatSpec:
    """按文件名与 MIME 判定格式，未命中任何格式时归入字节序列兜底。

    内容检测为二进制、而扩展名属于文本类时，不再信任扩展名，直接走字节兜底，
    避免把二进制内容按 HTML/JSON 等文本格式解析出乱码结构（图片扩展名等
    本身即二进制的格式不受影响）。

    图片族里内容检测优先于扩展名：PNG 改名成 .jpg 不会再按 JPEG 解析出空结构，
    直接走图片字节兜底。

    压缩包同样内容优先：ZIP 内容（内容检测为 application/zip）即使命名成 .txt /
    .html 也按压缩包解析，不按文本格式解出乱码；RAR 与 7z 同样按内容检测优先。
    扩展名为 .zip 而内容不是 ZIP 时仍归 ZIP，由签名校验把结构能力关掉、回退 Hex。
    内容检测为 EPUB 时先按 EPUB 解析（EPUB 也是 ZIP，必须排在 ZIP 之前）。

    PDF 同样内容优先：内容检测为 application/pdf 时按 PDF 解析，与扩展名无关。
    扩展名为 .pdf 而内容是文本族时跳过 PDF，让文本格式命中——把文本文件改名成
    .pdf 时仍能按原文阅读，而不是给出一个空结构。

    AI 与 PDF 共用 %PDF 文件头：扩展名为 .ai 且内容检测为 PDF 时按 AI 解析
    （由 AI 适配器区分 PDF 兼容容器与 PostScript 版本并给出 AI 私有数据位置），
    避免 PDF 兼容的 .ai 被当成普通 PDF；.pdf 仍按 PDF 解析，两者互不误判。

    CR2 与 TIFF 同样共用一个文件头：扩展名为 .cr2 且内容检测为 TIFF / Canon
    CR2 时按 CR2 解析（TIFF 适配器 + CR2 私有 IFD）；.tif/.tiff 仍按 TIFF
    解析，避免两者互相误判。CRW 是独立的 CIFF 容器，按扩展名或内容签名命中，
    不会被 TIFF / JPEG 认领。

    DNG / ARW / NEF 都是 TIFF 容器，签名与 TIFF 完全重合：只有扩展名为 .dng /
    .arw / .nef 且内容检测为 TIFF 族（或该格式自己的 MIME）时才走各自适配器，
    .tif/.tiff 仍按 TIFF 解析。RAF 是富士的独立容器，按扩展名或内容签名命中。
    """
    ext = Path(filename).suffix.lower().lstrip(".")

    # TIFF 派生的厂商 RAW：仅扩展名匹配 + 内容检测为 TIFF 族时优先，
    # 避免把普通 TIFF 抢成 DNG / ARW / NEF
    tiff_raw = TIFF_RAW_FORMATS.get(ext)
    if (
        tiff_raw is not None
        and mime_detected is not None
        and mime_detected in TIFF_RAW_MIMES
    ):
        return tiff_raw

    # CR2 是 TIFF 变体：只有扩展名为 .cr2 且内容检测为 TIFF / Canon CR2 时
    # 才优先按 CR2 解析；.tif/.tiff 仍走 TIFF，两者不互相误判
    if (
        ext == "cr2"
        and mime_detected is not None
        and (
            mime_detected in TIFF_FORMAT.detected_mimes
            or mime_detected in {"image/cr2", "image/x-canon-cr2"}
        )
    ):
        return CR2_FORMAT

    if (
        ext == "ai"
        and mime_detected is not None
        and mime_detected in PDF_FORMAT.detected_mimes
    ):
        return AI_FORMAT

    if mime_detected is not None and mime_detected in PDF_FORMAT.detected_mimes:
        return PDF_FORMAT

    if mime_detected is not None and mime_detected in EPUB_FORMAT.detected_mimes:
        return EPUB_FORMAT

    if mime_detected is not None and mime_detected in ZIP_FORMAT.detected_mimes:
        return ZIP_FORMAT

    if mime_detected is not None and mime_detected in RAR_FORMAT.detected_mimes:
        return RAR_FORMAT

    if mime_detected is not None and mime_detected in SEVEN_ZIP_FORMAT.detected_mimes:
        return SEVEN_ZIP_FORMAT

    if (
        mime_detected is not None
        and mime_family(mime_detected) == "binary"
        and mime_family(mime_type) == "text"
    ):
        return BINARY_FORMAT

    if (
        mime_detected is not None
        and mime_detected.startswith("image/")
        and mime_family(mime_detected) == "binary"
    ):
        for spec in FORMATS:
            if mime_detected in spec.detected_mimes:
                return spec
        # 已知是图片但不是有结构解析的格式（PNG / WebP / HEIC 等）
        return IMAGE_FORMAT

    # 文本内容被改名成 .pdf：跳过 PDF，让文本格式命中（可读降级）
    pdf_is_text = (
        ext == "pdf"
        and mime_detected is not None
        and mime_family(mime_detected) == "text"
    )

    for spec in FORMATS:
        if pdf_is_text and spec.id == "pdf":
            continue
        if ext and ext in spec.extensions:
            return spec
        if mime_type and (
            mime_type in spec.mimes
            or any(mime_type.startswith(prefix) for prefix in spec.mime_prefixes)
        ):
            return spec
        if mime_detected and mime_detected in spec.detected_mimes:
            return spec

    return BINARY_FORMAT


def match_path(
    path: Path, filename: str, mime_type: str, mime_detected: str | None
) -> FormatSpec:
    """在 `match` 之后补一道内容判定：只认出 ZIP 时再看是不是 EPUB 容器。

    真实电子书的 mimetype 条目常常排在 container.xml 之后或压缩存储，按文件头只能
    认出「ZIP」，若就此归入压缩包，书籍预览与 OPF 语义结构都会消失。这里按 ZIP 内的
    OCF 标记兜底；普通 ZIP（没有 container.xml、也没有 mimetype 声明）仍然归 ZIP。
    """
    spec = match(filename, mime_type, mime_detected)
    if spec.id == "zip" and epub.looks_like_epub(path):
        return EPUB_FORMAT
    return spec
