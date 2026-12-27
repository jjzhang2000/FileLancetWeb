"""EPUB 结构适配器：在 ZIP 之上叠加书籍语义，每次只返回一层子项。

EPUB 是「ZIP 容器 + OCF/OPF 语义」的两层结构，因此容器层直接复用
``zip_tree``：同样的 mmap 只读映射、EOCD/中央目录解析、条目分页、条目数据
字节节点、按需解压与 1K 截断口径，以及同一套容错（Zip64/加密/越界/CRC/
损坏中央目录）。本模块只新增语义层：

层级：

- 根 → Signature + mimetype（校验 application/epub+zip）+ 中央目录 +
  书籍结构 + 中央目录结束记录；
- 中央目录 → 逐条条目（名称、压缩方法、大小、CRC、偏移、时间），按 limit 分页；
- mimetype → 本地文件头 / 数据（复用 ZIP 条目子项，文本内容统一走节点框）；
- 书籍结构 → container.xml（OPF 引用）+ 元数据（metadata）+ 清单（manifest）+
  阅读顺序（spine）+ 指南（guide）+ 目录（toc.ncx 或 nav.xhtml 的章节层级）。

体积与容错：

- 条目索引最多扫 2 万条、耗时受独立预算约束，超出即停止并标注「仅索引前 N 条」；
- 每个 XML（container.xml / OPF / NCX / nav）解压上限 512 KB，超过则不给语义层，
  只提示「超过读取上限」，不整体解压、不解析；
- 元数据 ≤ 120 项、清单 ≤ 300 项、阅读顺序 ≤ 500 项、指南 ≤ 60 项、
  目录 ≤ 300 项且嵌套 ≤ 4 层，超出部分标注截断；
- container.xml 缺失/非法、OPF 不在包内/非法、导航文档缺失都降级为可读说明节点，
  不抛原生异常；文件本身不是 ZIP 时抛 ``EpubStructureError``，由路由转成 400。
"""

from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from app import i18n
from app.services import bytes_view
from app.structure.adapters import lazy_common, zip_tree
from app.structure.adapters.lazy_common import (
    DEFAULT_PAGE_SIZE,
    LazyStructureError,
    ProbeDeadline,
    join_text as _join,
    leaf as _leaf,
    section as _section,
)
from app.structure.model import StructureReference, StructureResult

# 本适配器的文案表（中文模板 → 英文模板）
_M = i18n.Catalog({
    "缺少 mimetype 条目（不是有效的 EPUB）": (
        "mimetype entry is missing (not a valid EPUB)"
    ),
    "媒体类型校验通过": "Media type verified",
    "媒体类型不是 {}": "Media type is not {}",
    "mimetype 不是首个条目（规范要求第一个且存储）": (
        "mimetype is not the first entry (the spec requires it first and stored)"
    ),
    "mimetype 被压缩（规范要求存储）": "mimetype is compressed (the spec requires stored)",
    "EPUB 文件头（ZIP 本地文件头）": "EPUB header (ZIP local file header)",
    "书籍结构": "Book structure",
    "container.xml → OPF → 元数据 / 清单 / 阅读顺序 / 目录": (
        "container.xml → OPF → metadata / manifest / spine / toc"
    ),
    "按需展开": "Expand on demand",
    "索引截断，仅覆盖前部分条目": (
        "Index truncated; only the leading entries are covered"
    ),
    "（空）": "(empty)",
    "（无 id）": "(no id)",
    "（无 idref）": "(no idref)",
    "（无标题）": "(untitled)",
    "{} 个子章节": "{} sub-chapters",
    "目录": "Table of contents",
    "未找到导航文档（toc.ncx / nav.xhtml）": (
        "Navigation document not found (toc.ncx / nav.xhtml)"
    ),
    "{} 不是合法 XML": "{} is not valid XML",
    "{} 里没有可展开的章节": "{} has no expandable chapters",
    "{} 个章节": "{} chapters",
    "仅显示前 {} 项": "Only the first {} items are shown",
    "仅显示前 {} 个": "Only the first {} are shown",
    "缺少 META-INF/container.xml（不是有效的 EPUB）": (
        "META-INF/container.xml is missing (not a valid EPUB)"
    ),
    "container.xml 不是合法 XML": "container.xml is not valid XML",
    "（无 full-path）": "(no full-path)",
    "{} 个 OPF 引用": "{} OPF references",
    "container.xml 未声明 rootfile": "container.xml declares no rootfile",
    "OPF 文件不在压缩包内（已损坏）": (
        "OPF file is not inside the archive (damaged)"
    ),
    "OPF 不是合法 XML": "OPF is not valid XML",
    "元数据": "Metadata",
    "{} 项": "{} items",
    "清单": "Manifest",
    "{} 个资源": "{} resources",
    "阅读顺序": "Reading order",
    "指南": "Guide",
    "语义层解析失败，仅保留压缩包结构": (
        "Semantic layer failed to parse; only the archive structure is kept"
    ),
    "不是有效的 EPUB 文件（文件头签名不符）": (
        "Not a valid EPUB file (header signature mismatch)"
    ),
    "文件为空，无法解析 EPUB 结构": "File is empty; EPUB structure cannot be parsed",
})

EPUB_REFERENCES = (
    StructureReference(
        label="EPUB 3.3 规范 (W3C)",
        label_en="EPUB 3.3 specification (W3C)",
        url="https://www.w3.org/TR/epub-33/",
    ),
    StructureReference(
        label="ZIP 规范 (PKWARE APPNOTE)",
        label_en="ZIP specification (PKWARE APPNOTE)",
        url="https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT",
    ),
)

# EPUB 的 OCF 媒体类型：mimetype 条目必须存储这一行
MEDIA_TYPE = "application/epub+zip"
CONTAINER_PATH = "META-INF/container.xml"

# 条目索引扫描上限（条目数超多时不建全量索引）
MAX_INDEX_ENTRIES = 20_000
MAX_INDEX_SECONDS = 1.2
# 单个 XML 条目解压上限
MAX_XML_BYTES = 512 * 1024
# 语义层各项数量上限
MAX_METADATA_ITEMS = 120
MAX_MANIFEST_ITEMS = 300
MAX_SPINE_ITEMS = 500
MAX_GUIDE_ITEMS = 60
MAX_NAV_ITEMS = 300
MAX_NAV_DEPTH = 4
MAX_ROOTFILES = 8


class EpubStructureError(LazyStructureError):
    """EPUB 结构无法解析（不是 ZIP、格式错误或路径不存在）。"""


def _local(tag) -> str:
    """去掉命名空间前缀的元素名。"""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _attr(element, name: str) -> str:
    """按本地名取属性（OPF/NCX/XHTML 都可能带命名空间）。"""
    if element is None:
        return ""
    for key, value in element.attrib.items():
        if _local(key) == name:
            return value
    return ""


def _direct(element, name: str):
    if element is None:
        return None
    for child in element:
        if _local(child.tag) == name:
            return child
    return None


def _first(root, name: str):
    for element in root.iter():
        if _local(element.tag) == name:
            return element
    return None


def _text(element) -> str:
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def _parse_xml(text: str):
    try:
        return ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return None


def _source_range(ctx: dict, info: dict) -> tuple[int, int]:
    """语义节点的字节区间取条目数据区，便于与 Hex 视图对齐。"""
    layout = zip_tree._local_layout(ctx["data"], ctx["size"], info)
    if layout.get("ok"):
        return layout["data_start"], layout["data_end"]
    local = info.get("local")
    if isinstance(local, int) and 0 <= local < ctx["size"]:
        return local, min(local + 46, ctx["size"])
    return info["cd_pos"], min(info["cd_pos"] + 46, ctx["size"])


def _resource_attach(ctx: dict, index: dict[str, dict]):
    """让引用包内资源的语义节点（章节 / 清单 / 阅读顺序 / 指南 / OPF 引用）可直接打开节点框。

    语义节点本来只有 OPF/NCX 里的文字位置，点开没有任何内容；这里把它们接到被引用
    条目的数据区（与「中央目录 → 条目 → 数据」是同一份数据），前端据此按数据节点
    处理：点击打开节点框，预览 Tab 直接渲染内嵌 xhtml / 图片，解压结构 Tab 展开
    解压后的结构树。带子章节的节点仍保留子项：点行开节点框，点箭头就地展开。
    """

    def attach(desc: dict, href: str, base_dir: str) -> dict:
        if not href:
            return desc
        name = _resolve_href(base_dir, href)
        return _bind_entry(ctx, desc, _lookup(index, name) if name else None)

    return attach


def _bind_entry(ctx: dict, desc: dict, info: dict | None) -> dict:
    """把节点接到某个条目的数据区：补上字节区间与解压参数（tree_data）。"""
    if info is None:
        return desc
    layout = zip_tree._local_layout(ctx["data"], ctx["size"], info)
    if not layout.get("ok"):
        return desc
    start, end = layout["data_start"], layout["data_end"]
    if end <= start:
        return desc
    desc["start"], desc["end"] = start, end
    desc["data"] = zip_tree.data_meta(info, start, end)
    return desc


def _note(node_type: str, label: str, message: str, start: int = 0, end: int = 0) -> dict:
    return _leaf(node_type, label, message, start, end)


# ---------------------------------------------------------------------------
# 条目索引
# ---------------------------------------------------------------------------


def _entry_index(ctx: dict) -> dict[str, dict]:
    """中央目录 → 名称索引（按预算与条目上限截断），用于定位 OCF/OPF/导航。"""
    if "index" in ctx:
        return ctx["index"]
    index: dict[str, dict] = {}
    ctx["index"] = index
    cd = zip_tree._eocd(ctx)
    if cd is None:
        return index

    deadline = time.perf_counter() + MAX_INDEX_SECONDS
    scanned = 0
    for info in zip_tree.iter_entry_infos(ctx, cd):
        if "first_name" not in ctx:
            ctx["first_name"] = info["name"]
        index.setdefault(info["name"], info)
        scanned += 1
        if scanned >= MAX_INDEX_ENTRIES or time.perf_counter() > deadline:
            ctx["index_truncated"] = True
            break
    return index


def _lookup(index: dict[str, dict], name: str) -> dict | None:
    if not name:
        return None
    found = index.get(name)
    if found is not None:
        return found
    # 部分工具写出的名称大小写不一致，退回不区分大小写查找
    lowered = name.lower()
    for key, info in index.items():
        if key.lower() == lowered:
            return info
    return None


def _resolve_href(base_dir: str, href: str) -> str:
    """把相对 href 解析成压缩包内路径（去掉锚点与查询串，再按 ``..`` 折叠）。

    书籍预览（OPF/NCX/nav 与章节内嵌图片）和节点框预览共用这一套口径：
    百分号解码、``./`` 与 ``..`` 折叠、``/`` 开头视为包根，任何解析结果都
    落在压缩包内，无法跳出包外。
    """
    href = unquote(href.split("#", 1)[0].split("?", 1)[0])
    if not href:
        return ""
    if href.startswith("/"):
        return href.lstrip("/")
    parts = [part for part in base_dir.split("/") if part]
    for segment in href.split("/"):
        if segment == "..":
            if parts:
                parts.pop()
        elif segment and segment != ".":
            parts.append(segment)
    return "/".join(parts)


# ---------------------------------------------------------------------------
# 根节点
# ---------------------------------------------------------------------------


def _mimetype_descriptor(ctx: dict, info: dict | None) -> dict:
    if info is None:
        return {
            "type": "entry",
            "label": "mimetype",
            "start": 0,
            "end": 0,
            "description": _M("缺少 mimetype 条目（不是有效的 EPUB）"),
        }

    text, error = zip_tree.entry_text(ctx, info, 256)
    if error:
        value = ""
        notes = [error]
    else:
        value = text.strip()
        notes = [
            _M("媒体类型校验通过")
            if value == MEDIA_TYPE
            else _M("媒体类型不是 {}", MEDIA_TYPE)
        ]
    if ctx.get("first_name") != "mimetype":
        notes.append(_M("mimetype 不是首个条目（规范要求第一个且存储）"))
    if info["method"] != 0:
        notes.append(_M("mimetype 被压缩（规范要求存储）"))

    start, end = _source_range(ctx, info)
    return {
        "type": "entry",
        "label": "mimetype",
        "start": start,
        "end": end,
        "description": _join(value[:60], *notes),
        "container": True,
        "has_children": True,
        "truncated": bool(error),
        "child": ("entry", info),
    }


def _iter_root(ctx: dict):
    data, size = ctx["data"], ctx["size"]
    yield zip_tree.signature_descriptor(
        data, size, _M("EPUB 文件头（ZIP 本地文件头）")
    )

    cd = zip_tree._eocd(ctx)
    index = _entry_index(ctx) if cd is not None else {}
    yield _mimetype_descriptor(ctx, index.get("mimetype"))

    if cd is None:
        yield zip_tree.missing_eocd_descriptor(size)
        return

    yield zip_tree.central_directory_descriptor(cd)
    yield {
        "type": "epub",
        "label": _M("书籍结构"),
        "start": 0,
        "end": size,
        "description": _join(
            _M("container.xml → OPF → 元数据 / 清单 / 阅读顺序 / 目录"),
            _M("按需展开"),
            _M("索引截断，仅覆盖前部分条目") if ctx.get("index_truncated") else "",
        ),
        "container": True,
        "has_children": True,
        "child": ("epub",),
    }
    yield zip_tree.eocd_descriptor(cd, size)


# ---------------------------------------------------------------------------
# 书籍语义层
# ---------------------------------------------------------------------------


def _metadata_items(metadata, start: int, end: int) -> list[dict]:
    items: list[dict] = []
    for element in metadata:
        name = _local(element.tag)
        if not name:
            continue
        if name == "meta":
            label = _attr(element, "property") or _attr(element, "name") or "meta"
        else:
            label = name
        items.append(
            _leaf("field", label, _text(element)[:200] or _M("（空）"), start, end)
        )
        if len(items) >= MAX_METADATA_ITEMS:
            break
    return items


def _manifest_items(
    manifest, start: int, end: int, opf_dir: str = "", attach=None
) -> tuple[list[dict], dict[str, str], dict[str, str]]:
    """返回 (节点, id→href, id→properties)。"""
    items: list[dict] = []
    hrefs: dict[str, str] = {}
    properties: dict[str, str] = {}
    for element in manifest:
        if _local(element.tag) != "item":
            continue
        item_id = _attr(element, "id")
        href = _attr(element, "href")
        media = _attr(element, "media-type")
        props = _attr(element, "properties")
        if item_id:
            hrefs[item_id] = href
            properties[item_id] = props
        node = _leaf(
            "item",
            item_id or _M("（无 id）"),
            _join(href, media, f"properties={props}" if props else ""),
            start,
            end,
        )
        items.append(attach(node, href, opf_dir) if attach else node)
        if len(items) >= MAX_MANIFEST_ITEMS:
            break
    return items, hrefs, properties


def _spine_items(
    spine,
    start: int,
    end: int,
    hrefs: dict[str, str] | None = None,
    opf_dir: str = "",
    attach=None,
) -> list[dict]:
    items: list[dict] = []
    for element in spine:
        if _local(element.tag) != "itemref":
            continue
        linear = _attr(element, "linear")
        idref = _attr(element, "idref")
        node = _leaf(
            "itemref",
            idref or _M("（无 idref）"),
            "linear=no" if linear and linear.lower() == "no" else "linear",
            start,
            end,
        )
        if attach:
            node = attach(node, (hrefs or {}).get(idref, ""), opf_dir)
        items.append(node)
        if len(items) >= MAX_SPINE_ITEMS:
            break
    return items


def _guide_items(
    guide, start: int, end: int, opf_dir: str = "", attach=None
) -> list[dict]:
    items: list[dict] = []
    for element in guide:
        if _local(element.tag) != "reference":
            continue
        href = _attr(element, "href")
        node = _leaf(
            "reference",
            _attr(element, "type") or "reference",
            _join(href, _attr(element, "title")),
            start,
            end,
        )
        items.append(attach(node, href, opf_dir) if attach else node)
        if len(items) >= MAX_GUIDE_ITEMS:
            break
    return items


def _ncx_items(ncx_root, depth: int = 0, base_dir: str = "", attach=None) -> list[dict]:
    """toc.ncx 的 navMap → 嵌套 navPoint 章节树。"""
    nav_map = _first(ncx_root, "navMap")
    if nav_map is None:
        return []
    return _nav_points(nav_map, depth, base_dir, attach)


def _nav_points(parent, depth: int, base_dir: str = "", attach=None) -> list[dict]:
    items: list[dict] = []
    for element in parent:
        if _local(element.tag) != "navPoint":
            continue
        label_element = _direct(_direct(element, "navLabel"), "text")
        content = _direct(element, "content")
        children = (
            _nav_points(element, depth + 1, base_dir, attach)
            if depth + 1 < MAX_NAV_DEPTH
            else []
        )
        node = {
            "type": "chapter",
            "label": _text(label_element) or _M("（无标题）"),
            "start": 0,
            "end": 0,
            "description": _join(
                _attr(content, "src"),
                _M("{} 个子章节", len(children)) if children else "",
            ),
            "container": bool(children),
            "has_children": bool(children),
            "child": ("list", children) if children else None,
        }
        items.append(attach(node, _attr(content, "src"), base_dir) if attach else node)
        if len(items) >= MAX_NAV_ITEMS:
            break
    return items


def _nav_list_items(
    ordered_list, depth: int, base_dir: str = "", attach=None
) -> list[dict]:
    """nav.xhtml 的 <ol><li> 嵌套 → 章节树。"""
    items: list[dict] = []
    for element in ordered_list:
        if _local(element.tag) != "li":
            continue
        anchor = _direct(element, "a")
        if anchor is None:
            anchor = _direct(element, "span")
        children = []
        nested = _direct(element, "ol")
        if nested is not None and depth + 1 < MAX_NAV_DEPTH:
            children = _nav_list_items(nested, depth + 1, base_dir, attach)
        node = {
            "type": "chapter",
            "label": _text(anchor) or _M("（无标题）"),
            "start": 0,
            "end": 0,
            "description": _join(
                _attr(anchor, "href"),
                _M("{} 个子章节", len(children)) if children else "",
            ),
            "container": bool(children),
            "has_children": bool(children),
            "child": ("list", children) if children else None,
        }
        items.append(attach(node, _attr(anchor, "href"), base_dir) if attach else node)
        if len(items) >= MAX_NAV_ITEMS:
            break
    return items


def _nav_xhtml_items(root, base_dir: str = "", attach=None) -> list[dict]:
    nav = None
    for element in root.iter():
        if _local(element.tag) == "nav" and "toc" in (_attr(element, "type") or ""):
            nav = element
            break
    if nav is None:
        nav = _first(root, "nav")
    if nav is None:
        return []
    ordered_list = _direct(nav, "ol")
    if ordered_list is None:
        return []
    return _nav_list_items(ordered_list, 0, base_dir, attach)


def _toc_section(
    ctx: dict,
    index: dict[str, dict],
    opf_dir: str,
    toc_id: str,
    hrefs: dict[str, str],
    properties: dict[str, str],
    attach=None,
) -> dict:
    """导航文档：优先 spine 的 toc（NCX），其次 manifest 里 properties=nav 的 XHTML。"""
    candidates: list[tuple[str, dict]] = []
    if toc_id and hrefs.get(toc_id):
        path = _resolve_href(opf_dir, hrefs[toc_id])
        info = _lookup(index, path)
        if info is not None:
            candidates.append(("toc.ncx", info))
    for item_id, props in properties.items():
        if "nav" in props.split():
            path = _resolve_href(opf_dir, hrefs.get(item_id, ""))
            info = _lookup(index, path)
            if info is not None:
                candidates.append(("nav.xhtml", info))
                break

    if not candidates:
        return _note(
            "toc", _M("目录"), _M("未找到导航文档（toc.ncx / nav.xhtml）")
        )

    kind, info = candidates[0]
    text, error = zip_tree.entry_text(ctx, info, MAX_XML_BYTES)
    start, end = _source_range(ctx, info)
    if error:
        return _note("toc", kind, error, start, end)

    root = _parse_xml(text)
    if root is None:
        return _note("toc", kind, _M("{} 不是合法 XML", kind), start, end)

    nav_dir = info["name"].rsplit("/", 1)[0] if "/" in info["name"] else ""
    items = (
        _ncx_items(root, 0, nav_dir, attach)
        if kind == "toc.ncx"
        else _nav_xhtml_items(root, nav_dir, attach)
    )
    if not items:
        return _note(
            "toc", kind, _M("{} 里没有可展开的章节", kind), start, end
        )
    truncated = len(items) >= MAX_NAV_ITEMS
    return _bind_entry(
        ctx,
        _section(
            "toc",
            _M("目录"),
            items,
            _join(
                kind,
                info["name"],
                _M("{} 个章节", len(items)),
                _M("仅显示前 {} 项", MAX_NAV_ITEMS) if truncated else "",
            ),
            start,
            end,
        ),
        info,
    )


def _build_semantic(ctx: dict, nodes: list[dict]) -> None:
    index = _entry_index(ctx)
    attach = _resource_attach(ctx, index)
    container_info = _lookup(index, CONTAINER_PATH)
    if container_info is None:
        nodes.append(
            _note(
                "container",
                "container.xml",
                _M("缺少 META-INF/container.xml（不是有效的 EPUB）"),
            )
        )
        return

    text, error = zip_tree.entry_text(ctx, container_info, MAX_XML_BYTES)
    start, end = _source_range(ctx, container_info)
    if error:
        nodes.append(_note("container", "container.xml", error))
        return
    container_root = _parse_xml(text)
    if container_root is None:
        nodes.append(
            _note("container", "container.xml", _M("container.xml 不是合法 XML"))
        )
        return

    rootfiles = [el for el in container_root.iter() if _local(el.tag) == "rootfile"]
    refs = []
    for el in rootfiles[:MAX_ROOTFILES]:
        node = _leaf(
            "rootfile",
            _attr(el, "full-path") or _M("（无 full-path）"),
            _join(_attr(el, "media-type"), _attr(el, "version")),
            start,
            end,
        )
        # rootfile 的 full-path 是包内绝对路径，可直接接到 OPF 条目数据
        refs.append(attach(node, _attr(el, "full-path"), ""))
    nodes.append(
        _bind_entry(
            ctx,
            _section(
                "container",
                "container.xml",
                refs,
                _join(
                    _M("{} 个 OPF 引用", len(rootfiles)),
                    _M("仅显示前 {} 项", MAX_ROOTFILES)
                    if len(rootfiles) > MAX_ROOTFILES
                    else "",
                ),
                start,
                end,
            ),
            container_info,
        )
    )
    if not refs:
        nodes.append(
            _note("opf", "OPF", _M("container.xml 未声明 rootfile"))
        )
        return

    opf_path = _attr(rootfiles[0], "full-path")
    opf_info = _lookup(index, opf_path)
    if opf_info is None:
        nodes.append(
            _note(
                "opf",
                opf_path or "OPF",
                _M("OPF 文件不在压缩包内（已损坏）"),
            )
        )
        return

    opf_text, error = zip_tree.entry_text(ctx, opf_info, MAX_XML_BYTES)
    opf_start, opf_end = _source_range(ctx, opf_info)
    if error:
        nodes.append(_note("opf", opf_path, error))
        return
    package = _parse_xml(opf_text)
    if package is None:
        nodes.append(_note("opf", opf_path, _M("OPF 不是合法 XML")))
        return

    version = _attr(package, "version")
    unique_id = _attr(package, "unique-identifier")
    opf_dir = opf_path.rsplit("/", 1)[0] if "/" in opf_path else ""
    opf_note = _join(opf_path, f"EPUB {version}" if version else "", f"unique-identifier={unique_id}" if unique_id else "")

    metadata = _first(package, "metadata")
    metadata_items = (
        _metadata_items(metadata, opf_start, opf_end) if metadata is not None else []
    )
    nodes.append(
        _section(
            "metadata",
            _M("元数据"),
            metadata_items,
            _join(
                opf_note,
                _M("{} 项", len(metadata_items)),
                _M("仅显示前 {} 项", MAX_METADATA_ITEMS)
                if len(metadata_items) >= MAX_METADATA_ITEMS
                else "",
            ),
            opf_start,
            opf_end,
        )
    )

    manifest = _first(package, "manifest")
    manifest_items, hrefs, properties = (
        _manifest_items(manifest, opf_start, opf_end, opf_dir, attach)
        if manifest is not None
        else ([], {}, {})
    )
    nodes.append(
        _section(
            "manifest",
            _M("清单"),
            manifest_items,
            _join(
                opf_note,
                _M("{} 个资源", len(manifest_items)),
                _M("仅显示前 {} 个", MAX_MANIFEST_ITEMS)
                if len(manifest_items) >= MAX_MANIFEST_ITEMS
                else "",
            ),
            opf_start,
            opf_end,
        )
    )

    spine = _first(package, "spine")
    spine_items = (
        _spine_items(spine, opf_start, opf_end, hrefs, opf_dir, attach)
        if spine is not None
        else []
    )
    toc_id = _attr(spine, "toc")
    nodes.append(
        _section(
            "spine",
            _M("阅读顺序"),
            spine_items,
            _join(
                _M("{} 项", len(spine_items)),
                f"toc={toc_id}" if toc_id else "",
                _M("仅显示前 {} 项", MAX_SPINE_ITEMS)
                if len(spine_items) >= MAX_SPINE_ITEMS
                else "",
            ),
            opf_start,
            opf_end,
        )
    )

    guide = _first(package, "guide")
    if guide is not None:
        guide_items = _guide_items(guide, opf_start, opf_end, opf_dir, attach)
        nodes.append(
            _section(
                "guide",
                _M("指南"),
                guide_items,
                _join(
                    _M("{} 项", len(guide_items)),
                    _M("仅显示前 {} 项", MAX_GUIDE_ITEMS)
                    if len(guide_items) >= MAX_GUIDE_ITEMS
                    else "",
                ),
                opf_start,
                opf_end,
            )
        )

    nodes.append(
        _toc_section(ctx, index, opf_dir, toc_id, hrefs, properties, attach)
    )


def _semantic_nodes(ctx: dict) -> list[dict]:
    if "semantic" in ctx:
        return ctx["semantic"]
    nodes: list[dict] = []
    ctx["semantic"] = nodes
    try:
        _build_semantic(ctx, nodes)
    except Exception:  # noqa: BLE001 - 任何异常都降级为可读说明，不影响容器层
        nodes.append(
            _note(
                "epub",
                _M("书籍结构"),
                _M("语义层解析失败，仅保留压缩包结构"),
            )
        )
    return nodes


# ---------------------------------------------------------------------------
# 子项分发与对外入口
# ---------------------------------------------------------------------------


def _children(ctx: dict, desc: dict | None):
    if desc is None:
        return _iter_root(ctx)
    child = desc.get("child")
    if not child:
        return iter(())
    kind = child[0]
    if kind == "entries":
        return zip_tree._iter_entries(ctx, child[1])
    if kind == "entry":
        return zip_tree._entry_children(ctx, child[1])
    if kind == "list":
        return iter(child[1])
    if kind == "epub":
        return iter(_semantic_nodes(ctx))
    return iter(())


def _context(data, size: int, deadline: ProbeDeadline) -> dict:
    if size < 4 or bytes(data[0:4]) not in zip_tree.SIGNATURES:
        raise EpubStructureError(_M("不是有效的 EPUB 文件（文件头签名不符）"))
    return {"data": data, "size": size, "deadline": deadline}


def build_result(
    path: Path,
    pointer: str = "",
    offset: int = 0,
    limit: int = DEFAULT_PAGE_SIZE,
    want_value: bool = False,
) -> StructureResult:
    """构建（或按路径展开）EPUB 结构：每次只返回目标节点的一层子项。"""
    return lazy_common.build_tree_result(
        path=path,
        pointer=pointer,
        offset=offset,
        limit=limit,
        want_value=want_value,
        error_cls=EpubStructureError,
        format="epub",
        references=EPUB_REFERENCES,
        empty_message=_M("文件为空，无法解析 EPUB 结构"),
        ctx_factory=_context,
        children=_children,
    )


def looks_like_epub(path: Path) -> bool:
    """内容检测只认出 ZIP 时补一道 EPUB 判定。

    真实电子书常把 ``mimetype`` 条目排在 ``META-INF/container.xml`` 之后、甚至压缩
    存储，按文件头只能认出「这是个 ZIP」。这里直接看 ZIP 里有没有 OCF 容器
    （container.xml）或规范的 mimetype 声明，避免把电子书误判成普通压缩包——那样
    既不会出现书籍预览，也看不到 OPF 语义结构。任何异常一律按「不是 EPUB」处理。
    """
    try:
        with bytes_view.mapped(path) as data:
            if bytes(data[0:4]) not in zip_tree.SIGNATURES:
                return False
            ctx = {
                "data": data,
                "size": path.stat().st_size,
                "deadline": lazy_common.ProbeDeadline(),
            }
            index = _entry_index(ctx)
            if _lookup(index, CONTAINER_PATH) is not None:
                return True
            mimetype = _lookup(index, "mimetype")
            if mimetype is None:
                return False
            text, error = zip_tree.entry_text(ctx, mimetype, 128)
            return not error and text.strip().startswith("application/epub+zip")
    except Exception:
        return False
