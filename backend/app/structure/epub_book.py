"""EPUB 书籍预览：按 OPF 阅读顺序逐章取内容，输出可直接渲染的安全 HTML。

结构层（``adapters/epub.py``）回答「这本书由哪些部分组成」，本模块回答「这本书
读起来是什么样」：按 spine 顺序串起各章节 xhtml，把内嵌资源解析成包内路径交给
前端按需取，并做白名单净化，保证注入页面的只有静态排版内容。

约定：

- 章节来源与结构层完全一致：``META-INF/container.xml`` → OPF → spine；
  ``linear="no"`` 的辅助章节不进阅读顺序；单次最多取 500 章；
- 章节标题优先取导航文档（toc.ncx / nav.xhtml），其次章节自身的 ``<title>``，
  都没有时用「第 N 章」；
- 净化只保留排版类标签与属性：脚本、样式、表单、内嵌框架、事件属性、
  ``javascript:`` 链接、``style`` 属性全部丢弃，``<a>`` 降级为 ``<span>``（不产生
  跳转）；``<img>`` 的 ``src`` 换成 ``data-epub-path``（包内路径），由前端换成
  资源接口地址，路径按章节所在目录解析（与结构层的 href 解析同一套规则）；
- 体积：单章解压上限 1 MB、单章输出 HTML 上限 1 MB、图片资源沿用节点预览的
  8 MB；spine 声明解压总量超过 64 MB 时只在说明里提示「按需读取当前章节」，
  预览本身不整书解压——每次请求只解压一章；
- 容错：不是 ZIP、缺少 container.xml / OPF / spine、章节解压失败、章节 xhtml
  非法，都给出可读说明（``EpubBookError`` 或带 note 的空内容），不抛原生异常。
"""

from __future__ import annotations

import html as html_module
import html.entities
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app import i18n
from app.services import bytes_view
from app.structure import node_view
from app.structure.adapters import epub, zip_tree
from app.structure.adapters.lazy_common import LazyStructureError, ProbeDeadline

# 本模块自有文案（中文模板 → 英文模板）
_M = i18n.Catalog({
    "文件为空或过短，不是有效的 EPUB": (
        "The file is empty or too short to be a valid EPUB"
    ),
    "不是有效的 EPUB 文件（文件头签名不符）": (
        "Not a valid EPUB file (header signature mismatch)"
    ),
    "缺少 META-INF/container.xml，无法按书籍顺序预览": (
        "META-INF/container.xml is missing; the book cannot be previewed in order"
    ),
    "container.xml 无法读取：{}": "container.xml cannot be read: {}",
    "container.xml 不是合法 XML，无法按书籍顺序预览": (
        "container.xml is not valid XML; the book cannot be previewed in order"
    ),
    "container.xml 未声明 OPF 路径": "container.xml declares no OPF path",
    "OPF 文件不在压缩包内：{}": "The OPF file is not inside the archive: {}",
    "OPF 无法读取：{}": "The OPF cannot be read: {}",
    "OPF 不是合法 XML，无法按书籍顺序预览": (
        "The OPF is not valid XML; the book cannot be previewed in order"
    ),
    "OPF 缺少 spine，无法确定阅读顺序": (
        "The OPF has no spine; the reading order is unknown"
    ),
    "阅读顺序里没有可预览的章节": "The reading order has no previewable chapter",
    "全书约 {:.1f} MB，超过整书预览上限（{} MB），按需读取当前章节": (
        "The book is about {:.1f} MB, beyond the whole-book preview limit ({} MB); "
        "chapters are read on demand"
    ),
    "阅读顺序超过 {} 项，仅预览前 {} 章": (
        "The reading order has more than {} items; only the first {} chapters are previewed"
    ),
    "章节序号 {} 超出范围（共 {} 章）": (
        "Chapter index {} is out of range ({} chapters in total)"
    ),
    "章节文件不在压缩包内：{}": "The chapter file is not inside the archive: {}",
    "该章节已加密，无法预览": "This chapter is encrypted and cannot be previewed",
    "该章节解压后 {:,} B，超过单章预览上限（{} KB），请用结构 Tab 查看": (
        "This chapter inflates to {:,} B, beyond the per-chapter preview limit ({} KB); "
        "use the Structure tab instead"
    ),
    "该章节无法解压：{}": "This chapter cannot be inflated: {}",
    "该章节内容较长，已截断到预览上限": (
        "This chapter is long and has been truncated to the preview limit"
    ),
    "该章节没有可显示的正文": "This chapter has no body text to display",
    "该章节 xhtml 解析失败，已按纯文本显示。": (
        "This chapter could not be parsed as XHTML; showing plain text."
    ),
    "该文档解析失败，已按纯文本显示。": (
        "This document could not be parsed; showing plain text."
    ),
    "图片缺少地址": "Image has no address",
    "外链图片不加载：{}": "External image not loaded: {}",
    "资源不存在：{}": "Resource not found: {}",
    "资源已加密，无法预览：{}": "Resource is encrypted and cannot be previewed: {}",
    "不是可预览的图片：{}": "Not a previewable image: {}",
    "图片 {:,} B 超过预览上限（{} MB）": (
        "Image ({:,} B) exceeds the preview limit ({} MB)"
    ),
    "预览只取图片资源（{}）": "Only image resources can be previewed ({})",
    "资源不在压缩包内：{}": "The resource is not inside the archive: {}",
    "该资源已加密，无法预览": "This resource is encrypted and cannot be previewed",
    "资源 {:,} B 超过预览上限（{} MB）": (
        "Resource ({:,} B) exceeds the preview limit ({} MB)"
    ),
    "资源数据区无法定位": "The resource data area cannot be located",
    "资源数据为空": "The resource data is empty",
    "压缩数据 {:,} B 超过解压上限（{} MB）": (
        "Compressed data ({:,} B) exceeds the inflation limit ({} MB)"
    ),
    "资源解压结果为空": "The inflated resource is empty",
})

# 单章解压上限：一页一屏的阅读体验不需要更大的章节，超出即降级为说明
MAX_CHAPTER_BYTES = 1024 * 1024
# 单章输出 HTML 的字符上限（净化后）
MAX_HTML_CHARS = 1024 * 1024
# 图片资源上限：与节点预览的图片上限同一口径
MAX_RESOURCE_BYTES = node_view.MAX_PREVIEW_IMAGE_BYTES
# spine 声明解压总量的上限：只用于提示，不阻拦逐章预览
MAX_BOOK_BYTES = 64 * 1024 * 1024
# 预览章节数上限（与结构层的阅读顺序一致）
MAX_PREVIEW_CHAPTERS = epub.MAX_SPINE_ITEMS
# 章节无法按 xhtml 解析时，纯文本兜底展示的字符上限
MAX_FALLBACK_CHARS = 20_000

# 资源接口只服务图片：字体、脚本、样式表一律不对外提供
_RESOURCE_MIMES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jpe": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


class EpubBookError(LazyStructureError):
    """EPUB 书籍预览不可用（不是 EPUB、缺少 OPF/spine、章节或资源超限）。"""


# ---------------------------------------------------------------------------
# 文本工具
# ---------------------------------------------------------------------------

_ENTITY_RE = re.compile(r"&([A-Za-z][A-Za-z0-9]{1,31});")
_TAG_RE = re.compile(r"<[^>]*>")


def _numeric_entities(text: str) -> str:
    """把 HTML 命名实体换成数字实体。

    EPUB2 的 xhtml 常带 ``&nbsp;`` 这类由外部 DTD 声明的实体，ElementTree 不加载
    外部 DTD，直接解析会报「undefined entity」；换成数字实体后可以正常解析。
    未知实体保持原样，最终由解析失败的兜底路径处理。
    """

    def replace(match: re.Match[str]) -> str:
        value = html.entities.html5.get(match.group(1) + ";")
        if value is None:
            return match.group(0)
        return "".join(f"&#{ord(ch)};" for ch in value)

    return _ENTITY_RE.sub(replace, text)


def _escape(text: str) -> str:
    return html_module.escape(text, quote=False)


def _escape_attr(value: str) -> str:
    return html_module.escape(value, quote=False).replace('"', "&quot;")


def _plain_text(markup: str, limit: int = MAX_FALLBACK_CHARS) -> str:
    """去标签后的纯文本（章节无法按 xhtml 解析时的兜底展示）。"""
    text = _TAG_RE.sub(" ", markup)
    text = html_module.unescape(text)
    return " ".join(text.split())[:limit]


# ---------------------------------------------------------------------------
# 白名单净化
# ---------------------------------------------------------------------------

# 排版类标签：书籍正文用得到的全部保留
_ALLOWED_TAGS = frozenset({
    "p", "div", "section", "article", "header", "footer", "aside", "main",
    "blockquote", "figure", "figcaption", "h1", "h2", "h3", "h4", "h5", "h6",
    "ul", "ol", "li", "dl", "dt", "dd", "pre", "hr", "br", "table", "thead",
    "tbody", "tfoot", "tr", "th", "td", "caption", "colgroup", "col", "span",
    "em", "strong", "b", "i", "u", "s", "small", "sub", "sup", "code", "kbd",
    "samp", "var", "cite", "q", "abbr", "ruby", "rt", "rp", "img",
})

# 内联 SVG（封面常见）：只保留图形标签，不含脚本与外部引用
_SVG_TAGS = frozenset({
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline",
    "polygon", "text", "tspan", "defs", "title", "desc", "symbol", "image",
})

# 整棵子树丢弃：脚本、样式、表单、媒体、框架与文档头
_DROP_SUBTREE = frozenset({
    "script", "style", "link", "meta", "base", "head", "iframe", "frame",
    "frameset", "object", "embed", "applet", "form", "input", "button",
    "select", "option", "textarea", "label", "fieldset", "legend", "video",
    "audio", "source", "track", "canvas", "noscript", "template", "map",
    "area", "math", "foreignobject",
})

# 只输出内容、不输出标签的容器（根节点与 body/html 不该被嵌进页面）
_CONTENT_ONLY_TAGS = frozenset({"html", "body"})

_VOID_TAGS = frozenset({
    "br", "hr", "img", "col", "path", "rect", "circle", "ellipse", "line",
    "polyline", "polygon",
})

# 属性白名单：只保留语义与尺寸，样式与事件一律丢弃
_ALLOWED_ATTRS = frozenset({
    "title", "alt", "colspan", "rowspan", "scope", "headers", "width",
    "height", "lang", "dir",
})

# SVG 呈现属性：值为数字/颜色/路径，逐项校验取值
_SVG_ATTRS = frozenset({
    "viewbox", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry",
    "d", "points", "fill", "fill-rule", "fill-opacity", "stroke",
    "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-opacity",
    "transform", "preserveaspectratio", "offset", "stop-color",
    "stop-opacity", "gradientunits",
})

# 属性取值里出现这些片段一律丢弃（脚本协议与外部资源引用）
_BAD_ATTR_VALUES = ("javascript:", "vbscript:", "data:text/html", "url(", "expression(")
# 尺寸类属性只接受数字加可选单位，避免奇怪的表达式
_SIZE_RE = re.compile(r"^\d{1,5}(\.\d{1,3})?(px|%|em|rem)?$")

# 由 PDF / 排版软件转出的电子书常常没有 h1~h6，层级全靠 class（如 title1 /
# subtitle3 / contents2）。这里只做「类名 → 语义标签」的映射，绝不执行书内 CSS：
# 命中的块换成站内的 h2~h4，没命中的仍按正文段落。
_TITLE_TOKEN_RES = (
    (re.compile(r"^(?:chapter|part|book-?title|contents-?title|section-?title)$"), 2),
    (re.compile(r"^h([1-6])$"), None),
    (re.compile(r"^(?:h([1-6]))?(?:title|head|heading)(\d*)$"), None),
    (re.compile(r"^(?:subtitle|subhead|sub-?title)(\d*)$"), 4),
    (re.compile(r"^contents(\d*)$"), 3),
    (re.compile(r"^(?:bt|note|tip|caution)$"), 4),
)
# 图注类：不升标题，改用站内的图注样式（只会输出我们自己的类名）
_CAPTION_TOKENS = frozenset({"tz", "tz1", "tz2", "caption", "figcaption", "pic-caption", "note1"})
# 可以安全升成标题的块：内容全是行内元素（段落 / 纯行内 div）
_PROMOTABLE_TAGS = frozenset({"p", "div"})
_INLINE_TAGS = frozenset({
    "span", "b", "strong", "i", "em", "u", "s", "sub", "sup", "small", "code",
    "kbd", "samp", "var", "cite", "q", "abbr", "ruby", "rt", "rp", "br", "img",
})

# 书内样式表里的类字号：数字后缀与层级无关（有的书 title10 是章名 1.5em、title3 只是
# 1.3em 的小节），真正能判断层级的是 font-size。这里只解析 ``.类名 { font-size: N em }``，
# 不执行任何书内样式，也不把样式写回页面。
_CSS_BLOCK_RE = re.compile(r"([^{}]*)\{([^{}]*)\}")
_CSS_CLASS_RE = re.compile(r"\.([A-Za-z_][\w-]*)")
_CSS_SIZE_RE = re.compile(
    r"font-size\s*:\s*([0-9]*\.?[0-9]+)\s*(em|rem|%|pt|px)", re.IGNORECASE
)
# 只有这些类名才按字号判级，避免把「字号偏大的正文」（normaltext6 等）升成标题
_SIZE_TOKEN_RE = re.compile(
    r"^(?:title|subtitle|sub-title|head|heading|subhead|contents|chapter|part|bt|note|tip|caution)\d*$"
)
# 字号分档（相对正文 em）：越大越靠上
_SIZE_LEVELS = ((1.6, 2), (1.35, 3), (1.15, 4), (1.02, 5))
# 样式表解析预算：单个文件与文件数上限
MAX_CSS_BYTES = 256 * 1024
MAX_CSS_FILES = 16


def _class_tokens(element) -> list[str]:
    raw = epub._attr(element, "class").strip().lower()
    return raw.replace("_", "-").split() if raw else []


def _size_factor(value: str, unit: str) -> float:
    """把 font-size 归一化成相对正文的倍数（12pt / 16px 视为正文）。"""
    number = float(value)
    unit = unit.lower()
    if unit == "%":
        return number / 100
    if unit == "pt":
        return number / 12
    if unit == "px":
        return number / 16
    return number


def _class_sizes(css_texts: list[str]) -> dict[str, float]:
    """样式表 → {类名: 最大 font-size 倍数}。同一类出现多次时取最大值。"""
    sizes: dict[str, float] = {}
    for text in css_texts:
        for block in _CSS_BLOCK_RE.finditer(text):
            selector, body = block.group(1), block.group(2)
            if "@" in selector:
                continue
            matched = _CSS_SIZE_RE.search(body)
            if not matched:
                continue
            factor = _size_factor(matched.group(1), matched.group(2))
            if not 0.5 <= factor <= 4:
                continue
            for token in _CSS_CLASS_RE.findall(selector):
                token = token.lower().replace("_", "-")
                if not _SIZE_TOKEN_RE.match(token):
                    continue
                sizes[token] = max(sizes.get(token, 0.0), factor)
    return sizes


def _inline_css(text: str) -> list[str]:
    """章节 head 里的 <style> 块（有些书把字号写在这里而不是外部样式表）。"""
    blocks = re.findall(r"<style[^>]*>(.*?)</style>", text, re.DOTALL | re.IGNORECASE)
    return [block[:MAX_CSS_BYTES] for block in blocks[:4]]


def _level_from_size(size: float) -> int | None:
    for threshold, level in _SIZE_LEVELS:
        if size >= threshold:
            return level
    return None


def _heading_level(element, sizes: dict[str, float] | None = None) -> int | None:
    """推断标题级别（2~5），推断不出返回 None。

    先看类名：类名语义明确（contents-title / subtitle / hN）就直接定级；``titleN``
    这类只有书内 CSS 说得清的字号类，按样式表里的 font-size 分档，没有样式表时
    退回按数字后缀推断。
    """
    for token in _class_tokens(element):
        size = (sizes or {}).get(token)
        if size is not None and _SIZE_TOKEN_RE.match(token):
            level = _level_from_size(size)
            if level is not None:
                return level
            # 样式表明确说它不显眼（如 0.85em 的注释类）：不再按类名猜
            continue
        for pattern, fixed in _TITLE_TOKEN_RES:
            matched = pattern.match(token)
            if not matched:
                continue
            if fixed is not None:
                return fixed
            if token.startswith("h") and token[1:2].isdigit():
                return int(token[1])
            digits = next((group for group in matched.groups() if group), "")
            number = int(digits) if digits.isdigit() else 1
            if token.startswith(("subtitle", "subhead", "sub-title")):
                return 4
            return max(2, min(1 + number, 4))
    return None



def _is_caption(element) -> bool:
    return any(token in _CAPTION_TOKENS for token in _class_tokens(element))


def _text_outside_bold(element) -> str:
    """段落里不在 b/strong 内的可见文字（用于识别「整段加粗」的小标题）。"""
    chunks: list[str] = []

    def walk(node, in_bold: bool) -> None:
        if node.text and not in_bold:
            chunks.append(node.text)
        for child in node:
            if not isinstance(child.tag, str):
                continue
            tag = epub._local(child.tag).lower()
            walk(child, in_bold or tag in ("b", "strong"))
            if child.tail and not in_bold:
                chunks.append(child.tail)

    walk(element, False)
    return "".join(chunks).strip()


def _bold_lead_level(element) -> int | None:
    """整段加粗、且长度像标题的段落，当作小标题（h4）。"""
    text = "".join(element.itertext()).strip()
    if not text or len(text) > 40:
        return None
    if not any(True for node in element.iter() if epub._local(node.tag).lower() in ("b", "strong")):
        return None
    return 4 if not _text_outside_bold(element) else None


def _has_block_child(element) -> bool:
    for child in element:
        if not isinstance(child.tag, str):
            continue
        if epub._local(child.tag).lower() not in _INLINE_TAGS:
            return True
    return False


def _attr_value_ok(name: str, value: str) -> bool:
    lowered = value.strip().lower()
    if any(token in lowered for token in _BAD_ATTR_VALUES):
        return False
    if name in ("width", "height"):
        return bool(_SIZE_RE.match(lowered))
    if name in _SVG_ATTRS:
        return value.isprintable() and len(value) <= 4096
    return len(value) <= 512


class _Sanitizer:
    """把一节 xhtml 转成安全 HTML，并把内嵌资源解析成包内路径。

    ``image_renderer`` 为空时按书籍预览处理（``data-epub-path`` 交给前端换成
    资源接口直链）；传入渲染函数时按调用方口径输出（节点框预览用它输出
    ``data-node-path`` 或可读占位），图片解析规则仍由调用方复用同一套。
    """

    def __init__(
        self,
        index: dict[str, dict],
        chapter_name: str,
        image_renderer=None,
        class_sizes: dict[str, float] | None = None,
    ):
        self._index = index
        self._base = chapter_name.rsplit("/", 1)[0] if "/" in chapter_name else ""
        self._image_renderer = image_renderer
        self._class_sizes = class_sizes or {}
        self._parts: list[str] = []
        self._length = 0
        self.truncated = False

    def render(self, root) -> str:
        body = None
        for element in root.iter():
            if epub._local(element.tag).lower() == "body":
                body = element
                break
        self._children(root if body is None else body, in_svg=False)
        return "".join(self._parts)

    # -- 实现 ---------------------------------------------------------------

    def _emit(self, chunk: str) -> bool:
        if not chunk:
            return True
        if self._length + len(chunk) > MAX_HTML_CHARS:
            self.truncated = True
            return False
        self._parts.append(chunk)
        self._length += len(chunk)
        return True

    def _children(self, element, in_svg: bool) -> None:
        if element.text:
            self._emit(_escape(element.text))
        for child in element:
            self._node(child, in_svg)
            if child.tail:
                self._emit(_escape(child.tail))

    def _node(self, element, in_svg: bool) -> None:
        if self.truncated:
            return
        tag = epub._local(element.tag).lower()
        if not tag:
            # 注释 / 处理指令等非元素节点：文字照常输出
            if element.text:
                self._emit(_escape(element.text))
            return
        if tag in _DROP_SUBTREE:
            return
        svg_here = in_svg or tag in _SVG_TAGS
        if tag in _CONTENT_ONLY_TAGS:
            self._children(element, svg_here)
            return
        if tag == "a":
            # 章节间 / 外部跳转不在预览范围内：保留文字、去掉链接
            self._emit("<span>")
            self._children(element, svg_here)
            self._emit("</span>")
            return
        if tag == "img" or (svg_here and tag == "image"):
            self._emit(self._image_tag(element))
            return
        if tag not in (_SVG_TAGS if svg_here else _ALLOWED_TAGS):
            # 未知标签：丢标签留内容，避免整段文字消失
            self._children(element, svg_here)
            return
        if not svg_here and tag in _PROMOTABLE_TAGS and not _has_block_child(element):
            # 书内层级不靠 h1~h6 而靠 class 表达时，按类名换成站内标题标签；
            # 整段加粗的短段落（内嵌小标题）同样升级，图注改用站内图注样式
            level = _heading_level(element, self._class_sizes) or _bold_lead_level(element)
            if level is not None:
                self._emit(f"<h{level}>")
                self._children(element, False)
                self._emit(f"</h{level}>")
                return
            if _is_caption(element):
                self._emit('<p class="epub-caption">')
                self._children(element, False)
                self._emit("</p>")
                return
        self._emit(f"<{tag}{self._attrs(element, tag, svg_here)}>")
        if tag not in _VOID_TAGS:
            self._children(element, svg_here)
            self._emit(f"</{tag}>")

    def _attrs(self, element, tag: str, in_svg: bool) -> str:
        chunks: list[str] = []
        if tag == "svg":
            namespace = epub._attr(element, "xmlns")
            if namespace:
                chunks.append(f' xmlns="{_escape_attr(namespace)}"')
        for key, raw in element.attrib.items():
            name = epub._local(key).lower()
            if not name or name.startswith("on"):
                continue
            if name in ("href", "src"):
                # 资源引用单独处理（img / image），其余一律不保留链接
                continue
            if in_svg and name in _SVG_ATTRS:
                if _attr_value_ok(name, raw):
                    chunks.append(f' {name}="{_escape_attr(raw)}"')
                continue
            if name in _ALLOWED_ATTRS and _attr_value_ok(name, raw):
                chunks.append(f' {name}="{_escape_attr(raw)}"')
        return "".join(chunks)

    def _image_tag(self, element) -> str:
        """图片：包内路径交给前端换资源地址，解析不到的给可读占位。"""
        source = epub._attr(element, "src") or epub._attr(element, "href")
        if self._image_renderer is not None:
            return self._image_renderer(source, element)
        path = self._resolve(source)
        if not path:
            return '<span data-epub-missing="1">［图片缺失］</span>'
        alt = epub._attr(element, "alt") or epub._attr(element, "title")
        chunks = [f'<img data-epub-path="{_escape_attr(path)}"']
        if alt:
            chunks.append(f' alt="{_escape_attr(alt)}"')
        for name in ("width", "height"):
            value = epub._attr(element, name)
            if _attr_value_ok(name, value):
                chunks.append(f' {name}="{_escape_attr(value)}"')
        chunks.append(">")
        return "".join(chunks)

    def _resolve(self, source: str) -> str:
        """相对章节所在目录解析成包内条目名；外链与缺失资源返回空串。"""
        if not source or "://" in source:
            return ""
        name = epub._resolve_href(self._base, source.strip())
        info = epub._lookup(self._index, name) if name else None
        if info is None:
            return ""
        return info.get("name") or name


# ---------------------------------------------------------------------------
# 书籍上下文：container.xml → OPF → spine（与结构层同一套解析）
# ---------------------------------------------------------------------------


class _Book:
    """一次请求内解析出的书籍信息（章节表 + 章节标题 + 声明体积）。"""

    def __init__(self, ctx: dict, index: dict[str, dict]):
        self.ctx = ctx
        self.index = index
        self.title = ""
        self.opf_dir = ""
        # 每项：{"name": 包内路径, "href": 原始 href, "info": 中央目录条目}
        self.chapters: list[dict] = []
        self.declared_bytes = 0
        self.titles: dict[str, str] = {}

    @property
    def chapter_count(self) -> int:
        return len(self.chapters)


@contextmanager
def _opened(path: Path) -> Iterator[tuple[bytes, int, dict]]:
    """只读映射文件并给出请求上下文；空文件/过短直接给可读原因。"""
    size = path.stat().st_size
    if size < 4:
        raise EpubBookError(_M("文件为空或过短，不是有效的 EPUB"))
    with bytes_view.mapped(path) as data:
        if bytes(data[0:4]) not in zip_tree.SIGNATURES:
            raise EpubBookError(_M("不是有效的 EPUB 文件（文件头签名不符）"))
        ctx = {"data": data, "size": size, "deadline": ProbeDeadline()}
        yield data, size, ctx


def _open_book(ctx: dict) -> _Book:
    """解析 container.xml 与 OPF，按 spine 顺序建立章节表。"""
    index = epub._entry_index(ctx)
    book = _Book(ctx, index)

    container_info = epub._lookup(index, epub.CONTAINER_PATH)
    if container_info is None:
        raise EpubBookError(_M("缺少 META-INF/container.xml，无法按书籍顺序预览"))
    text, error = zip_tree.entry_text(ctx, container_info, epub.MAX_XML_BYTES)
    if error:
        raise EpubBookError(_M("container.xml 无法读取：{}", error))
    container_root = epub._parse_xml(text)
    if container_root is None:
        raise EpubBookError(_M("container.xml 不是合法 XML，无法按书籍顺序预览"))

    rootfile = next(
        (el for el in container_root.iter() if epub._local(el.tag) == "rootfile"),
        None,
    )
    opf_path = epub._attr(rootfile, "full-path")
    if not opf_path:
        raise EpubBookError(_M("container.xml 未声明 OPF 路径"))
    opf_info = epub._lookup(index, opf_path)
    if opf_info is None:
        raise EpubBookError(_M("OPF 文件不在压缩包内：{}", opf_path))

    opf_text, error = zip_tree.entry_text(ctx, opf_info, epub.MAX_XML_BYTES)
    if error:
        raise EpubBookError(_M("OPF 无法读取：{}", error))
    package = epub._parse_xml(opf_text)
    if package is None:
        raise EpubBookError(_M("OPF 不是合法 XML，无法按书籍顺序预览"))

    book.title = epub._text(epub._first(package, "title"))
    book.opf_dir = opf_path.rsplit("/", 1)[0] if "/" in opf_path else ""

    manifest = epub._first(package, "manifest")
    hrefs: dict[str, str] = {}
    properties: dict[str, str] = {}
    if manifest is not None:
        for element in manifest:
            if epub._local(element.tag) != "item":
                continue
            item_id = epub._attr(element, "id")
            if not item_id:
                continue
            hrefs[item_id] = epub._attr(element, "href")
            properties[item_id] = epub._attr(element, "properties")

    spine = epub._first(package, "spine")
    if spine is None:
        raise EpubBookError(_M("OPF 缺少 spine，无法确定阅读顺序"))

    for element in spine:
        if epub._local(element.tag) != "itemref":
            continue
        if epub._attr(element, "linear").lower() == "no":
            continue
        href = hrefs.get(epub._attr(element, "idref"), "")
        name = epub._resolve_href(book.opf_dir, href)
        if not name:
            continue
        info = epub._lookup(index, name)
        if info is None:
            # 章节文件缺失：保留占位，翻到这里时给出可读说明
            book.chapters.append({"name": name, "href": href, "info": None})
        else:
            book.chapters.append(
                {"name": info.get("name") or name, "href": href, "info": info}
            )
            declared = info.get("uncomp")
            if isinstance(declared, int):
                book.declared_bytes += declared
        if len(book.chapters) >= MAX_PREVIEW_CHAPTERS:
            break

    if not book.chapters:
        raise EpubBookError(_M("阅读顺序里没有可预览的章节"))
    book.titles = _toc_titles(ctx, index, book.opf_dir, hrefs, properties)
    return book


def _toc_titles(
    ctx: dict,
    index: dict[str, dict],
    opf_dir: str,
    hrefs: dict[str, str],
    properties: dict[str, str],
) -> dict[str, str]:
    """导航文档（优先 toc.ncx，其次 nav.xhtml）→ 包内路径到章节标题的映射。

    复用结构层的目录解析：导航节点只用来取标题，层级对预览没有意义，因此展平
    成一层的「路径 → 标题」表，同一路径第一次出现的标题优先。
    """
    candidates: list[str] = [
        href for href in hrefs.values() if href.lower().endswith(".ncx")
    ]
    for item_id, props in properties.items():
        if "nav" in props.split() and hrefs.get(item_id):
            candidates.append(hrefs[item_id])

    titles: dict[str, str] = {}

    def walk(nodes: list[dict], base_dir: str) -> None:
        for node in nodes:
            label = (node.get("label") or "").strip()
            # 说明可能是双语消息，取中文再按「 · 」切出第一个字段（包内路径）
            source = (i18n.split(node.get("description"))[0]).split(" · ")[0]
            if label and source:
                name = epub._resolve_href(base_dir, source)
                if name:
                    titles.setdefault(name, label)
            child = node.get("child")
            if child and child[0] == "list":
                walk(child[1], base_dir)

    for href in candidates:
        info = epub._lookup(index, epub._resolve_href(opf_dir, href))
        if info is None:
            continue
        text, error = zip_tree.entry_text(ctx, info, epub.MAX_XML_BYTES)
        if error:
            continue
        root = epub._parse_xml(text)
        if root is None:
            continue
        base_dir = info["name"].rsplit("/", 1)[0] if "/" in info["name"] else ""
        if info["name"].lower().endswith(".ncx"):
            walk(epub._ncx_items(root, 0), base_dir)
        else:
            walk(epub._nav_xhtml_items(root), base_dir)
        if titles:
            break
    return titles


def _book_note(book: _Book) -> object:
    notes: list[object] = []
    if book.declared_bytes > MAX_BOOK_BYTES:
        notes.append(_M(
            "全书约 {:.1f} MB，超过整书预览上限（{} MB），按需读取当前章节",
            book.declared_bytes / (1024 * 1024),
            MAX_BOOK_BYTES // (1024 * 1024),
        ))
    if book.chapter_count >= MAX_PREVIEW_CHAPTERS:
        notes.append(_M(
            "阅读顺序超过 {} 项，仅预览前 {} 章",
            MAX_PREVIEW_CHAPTERS,
            MAX_PREVIEW_CHAPTERS,
        ))
    return i18n.join(" · ", *notes)


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def outline(path: Path) -> dict:
    """书籍目录：书名、按 spine 顺序的章节表与提示。"""
    with _opened(path) as (_data, _size, ctx):
        book = _open_book(ctx)
        note, note_en = i18n.split(_book_note(book))
        return {
            "title": book.title,
            "chapters": [
                {
                    "index": position,
                    "title": book.titles.get(item["name"], ""),
                    "href": item["href"],
                }
                for position, item in enumerate(book.chapters)
            ],
            "chapter_count": book.chapter_count,
            "declared_bytes": book.declared_bytes,
            "note": note,
            "note_en": note_en,
        }


def _with_note(result: dict, note: object) -> dict:
    """把提示拆成中英两份写入结果（前端按语言取）。"""
    result["note"], result["note_en"] = i18n.split(note)
    return result


def chapter(path: Path, index: int) -> dict:
    """读取第 index 章：返回净化后的 HTML 与标题，失败时给可读说明。"""
    with _opened(path) as (_data, _size, ctx):
        book = _open_book(ctx)
        if index < 0 or index >= book.chapter_count:
            raise EpubBookError(_M(
                "章节序号 {} 超出范围（共 {} 章）", index, book.chapter_count
            ))

        item = book.chapters[index]
        result = {
            "index": index,
            "title": book.titles.get(item["name"], ""),
            "html": "",
            "chapter_count": book.chapter_count,
            "truncated": False,
            "note": "",
            "note_en": "",
        }
        info = item["info"]
        if info is None:
            return _with_note(
                result, _M("章节文件不在压缩包内：{}", item["name"])
            )
        if info.get("encrypted"):
            return _with_note(result, _M("该章节已加密，无法预览"))

        declared = info.get("uncomp")
        if isinstance(declared, int) and declared > MAX_CHAPTER_BYTES:
            result["truncated"] = True
            return _with_note(result, _M(
                "该章节解压后 {:,} B，超过单章预览上限（{} KB），请用结构 Tab 查看",
                declared,
                MAX_CHAPTER_BYTES // 1024,
            ))

        text, error = zip_tree.entry_text(ctx, info, MAX_CHAPTER_BYTES)
        if error:
            return _with_note(result, _M("该章节无法解压：{}", error))

        markup, title, truncated = _render_chapter(
            book.index, item["name"], text, _book_class_sizes(ctx, book.index)
        )
        result["html"] = markup
        result["truncated"] = truncated
        if not result["title"]:
            # 标题缺失时留空，由前端按语言补「第 N 章」
            result["title"] = title
        if truncated:
            return _with_note(result, _M("该章节内容较长，已截断到预览上限"))
        if not markup:
            return _with_note(result, _M("该章节没有可显示的正文"))
        return result


def _render_markup(
    index: dict[str, dict],
    name: str,
    text: str,
    image_renderer=None,
    failure_note: str = "该章节 xhtml 解析失败，已按纯文本显示。",
    class_sizes: dict[str, float] | None = None,
) -> tuple[str, str, bool]:
    """xhtml → (安全 HTML, 文档标题, 是否截断)，书籍与节点框共用同一套净化。"""
    sizes = dict(class_sizes or {})
    for token, factor in _class_sizes(_inline_css(text)).items():
        sizes[token] = max(sizes.get(token, 0.0), factor)

    root = epub._parse_xml(_numeric_entities(text))
    if root is None:
        # 非法 xhtml：按纯文本展示，避免整段空白
        plain = _plain_text(text)
        if not plain:
            return "", "", False
        markup = f"<p>{failure_note}</p><pre>{_escape(plain)}</pre>"
        return markup, "", False

    title = epub._text(epub._first(root, "title"))
    sanitizer = _Sanitizer(
        index, name, image_renderer=image_renderer, class_sizes=sizes or None
    )
    return sanitizer.render(root), title, sanitizer.truncated


def _render_chapter(
    index: dict[str, dict],
    name: str,
    text: str,
    class_sizes: dict[str, float] | None = None,
) -> tuple[str, str, bool]:
    """章节 xhtml → (安全 HTML, 章节标题, 是否截断)。"""
    return _render_markup(index, name, text, class_sizes=class_sizes)


def _book_class_sizes(ctx: dict, index: dict[str, dict]) -> dict[str, float]:
    """包内样式表里的类字号：用来判断「哪一级才是标题」。

    只读 CSS 文本里的 ``font-size`` 声明，不执行样式；单个样式表与文件数都有上限，
    读不出来时返回空表，标题级别退回按类名推断。
    """
    texts: list[str] = []
    for info in index.values():
        name = (info.get("name") or "").lower()
        if not name.endswith(".css") or info.get("encrypted"):
            continue
        declared = info.get("uncomp")
        if isinstance(declared, int) and declared > MAX_CSS_BYTES:
            continue
        text, error = zip_tree.entry_text(ctx, info, MAX_CSS_BYTES)
        if error or not text:
            continue
        texts.append(text)
        if len(texts) >= MAX_CSS_FILES:
            break
    return _class_sizes(texts)


def _node_image_placeholder(text: str) -> str:
    """节点框预览里的图片占位：带可读原因，不留下浏览器默认断链图标。"""
    return f'<span data-node-missing="1">{_escape(text)}</span>'


def node_image_renderer(index: dict[str, dict], name: str):
    """节点框预览的图片渲染：包内图片换成资源接口路径，其余给可读占位。

    解析口径与书籍预览完全一致（同一 ``epub._resolve_href``）：相对条目自身
    目录解析、支持 ``./`` 与 ``..``、百分号解码、去锚点与查询串；外链与
    ``data:`` 一律不请求，缺失、超限、非图片类型都换成占位文本。
    """
    base_dir = name.rsplit("/", 1)[0] if "/" in name else ""

    def placeholder(message: str) -> str:
        return _node_image_placeholder(message)

    def render(source: str, element) -> str:
        raw = (source or "").strip()
        if not raw:
            return placeholder("图片缺少地址")
        if "://" in raw or raw.lower().startswith("data:"):
            return placeholder(f"外链图片不加载：{raw[:120]}")
        path = epub._resolve_href(base_dir, raw)
        info = epub._lookup(index, path) if path else None
        if info is None:
            return placeholder(f"资源不存在：{raw[:120]}")
        if info.get("encrypted"):
            return placeholder(f"资源已加密，无法预览：{raw[:120]}")
        if not _RESOURCE_MIMES.get(Path(path).suffix.lower()):
            return placeholder(f"不是可预览的图片：{raw[:120]}")
        declared = info.get("uncomp")
        if isinstance(declared, int) and declared > MAX_RESOURCE_BYTES:
            return placeholder(
                f"图片 {declared:,} B 超过预览上限"
                f"（{MAX_RESOURCE_BYTES // (1024 * 1024)} MB）：{raw[:120]}"
            )
        alt = epub._attr(element, "alt") or epub._attr(element, "title")
        chunks = [f'<img data-node-path="{_escape_attr(info.get("name") or path)}"']
        if alt:
            chunks.append(f' alt="{_escape_attr(alt)}"')
        for key in ("width", "height"):
            value = epub._attr(element, key)
            if _attr_value_ok(key, value):
                chunks.append(f' {key}="{_escape_attr(value)}"')
        chunks.append(">")
        return "".join(chunks)

    return render


def render_node_html(
    index: dict[str, dict], name: str, text: str
) -> tuple[str, bool]:
    """节点框 HTML 预览：净化后返回 (安全 HTML, 是否截断)。

    与书籍预览同一套白名单；图片输出 ``data-node-path`` 由前端换成
    ``/node/resource`` 直链，缺失/超限/外链已换成可读占位文本。
    """
    markup, _title, truncated = _render_markup(
        index,
        name,
        text,
        image_renderer=node_image_renderer(index, name),
        failure_note="该文档解析失败，已按纯文本显示。",
    )
    return markup, truncated


def resource(path: Path, resource_path: str) -> tuple[bytes, str]:
    """按包内路径取图片资源：只服务图片，超限或缺失给可读原因。"""
    name = (resource_path or "").lstrip("/")
    mime = _RESOURCE_MIMES.get(Path(name).suffix.lower(), "")
    if not mime:
        raise EpubBookError(_M("预览只取图片资源（{}）", name or "未知路径"))

    with _opened(path) as (data, size, ctx):
        info = epub._lookup(epub._entry_index(ctx), name)
        if info is None:
            raise EpubBookError(_M("资源不在压缩包内：{}", name))
        if info.get("encrypted"):
            raise EpubBookError(_M("该资源已加密，无法预览"))

        declared = info.get("uncomp")
        if isinstance(declared, int) and declared > MAX_RESOURCE_BYTES:
            raise EpubBookError(_M(
                "资源 {:,} B 超过预览上限（{} MB）",
                declared,
                MAX_RESOURCE_BYTES // (1024 * 1024),
            ))
        layout = zip_tree._local_layout(data, size, info)
        if not layout.get("ok"):
            raise EpubBookError(layout["note"] or _M("资源数据区无法定位"))
        start, end = layout["data_start"], layout["data_end"]
        if end <= start:
            raise EpubBookError(_M("资源数据为空"))
        if end - start > zip_tree.MAX_INFLATE_INPUT:
            raise EpubBookError(_M(
                "压缩数据 {:,} B 超过解压上限（{} MB）",
                end - start,
                zip_tree.MAX_INFLATE_INPUT // (1024 * 1024),
            ))
        raw, error = zip_tree._inflate(
            data, start, end, info["method"], MAX_RESOURCE_BYTES
        )
        if error:
            raise EpubBookError(error)
        if not raw:
            raise EpubBookError(_M("资源解压结果为空"))
    return raw, mime
