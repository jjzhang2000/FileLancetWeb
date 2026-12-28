/**
 * 中文文案（默认语言，也是 en.ts 的类型来源）。
 *
 * 约定：值里的 `{0}` `{1}` 由 `t(key, ...params)` 按序替换；
 * 新增文案必须同时补 `en.ts`，漏译/多键都会在编译期报错。
 */
export const zh = {
  // 站点骨架
  "app.title": "File Lancet - 文件分析与预览",
  "app.subtitle": "深入解析文件结构，查阅预览文件内容",
  "main.counterPrefix": "累计分析",
  "main.counterSuffix": "个文件",
  "main.markdownTooLarge":
    "文件较大，已关闭 Markdown 整体预览，请切换到「源文」分页查看。",
  "main.loading": "正在加载...",
  "main.textLoadFailed": "文本加载失败",
  "main.markdownLoadFailed": "Markdown 预览加载失败",
  "main.searchNoMatch": "未找到匹配项",
  "main.searchTruncated": "匹配项过多，仅显示前 {0} 条",
  "main.searchFailed": "搜索失败",
  "main.fallbackFormatLabel": "二进制文件",
  "main.policeBadgeAlt": "公安备案",

  // 预览标签页
  "tab.source": "源文",
  "tab.markdown": "预览",
  "tab.epub": "预览",
  "tab.pdf": "预览",
  "tab.image": "预览",
  "tab.structure": "结构",
  "tab.bytes": "Hex",

  // 结构树
  "tree.colName": "名称 / 索引",
  "tree.colType": "类型",
  "tree.colOffset": "偏移",
  "tree.colSize": "大小",
  "tree.colValue": "值",
  "tree.loading": "加载中...",
  "tree.loadMore": "加载更多…",
  "tree.valueFailed": "（无法读取完整值）",
  "tree.valueTruncated": "\n…（已截断，仅显示前 200000 个字符）",
  "tree.expand": "展开子项",
  "tree.collapse": "收起子项",

  // 结构树：节点类型展示名
  "tree.type.element": "元素",
  "tree.type.attribute": "属性",
  "tree.type.text": "文本",
  "tree.type.comment": "注释",
  "tree.type.doctype": "文档类型",
  "tree.type.processing-instruction": "处理指令",
  "tree.type.cdata": "CDATA",
  "tree.type.bom": "BOM",
  "tree.type.rule": "规则",
  "tree.type.at-rule": "@规则",
  "tree.type.declaration": "声明",
  "tree.type.stylesheet": "样式表",
  "tree.type.segment": "段",
  "tree.type.table": "表",
  "tree.type.header": "头部",
  "tree.type.tiff": "TIFF",
  "tree.type.cr2": "CR2",
  "tree.type.crw": "CRW",
  "tree.type.ifd": "IFD",
  "tree.type.entry": "条目",
  "tree.type.data": "数据",
  "tree.type.strip": "条带",
  "tree.type.tile": "瓦片",
  "tree.type.signature": "签名",
  "tree.type.chunk": "块",
  "tree.type.field": "字段",
  "tree.type.color": "颜色",
  "tree.type.crc": "CRC",
  "tree.type.screen": "逻辑屏幕",
  "tree.type.palette": "调色板",
  "tree.type.image": "图像",
  "tree.type.image-data": "图像数据",
  "tree.type.bmp": "BMP",
  "tree.type.dib": "DIB 头",
  "tree.type.bit-masks": "位掩码",
  "tree.type.pixel-data": "像素数据",
  "tree.type.trailing": "尾部数据",
  "tree.type.psd": "PSD",
  "tree.type.psb": "PSB",
  "tree.type.color-mode-data": "颜色模式数据",
  "tree.type.image-resources": "图像资源",
  "tree.type.resource": "资源",
  "tree.type.layer-mask": "图层与蒙版",
  "tree.type.layer-info": "图层信息",
  "tree.type.layer": "图层",
  "tree.type.channel": "通道",
  "tree.type.global-mask": "全局蒙版",
  "tree.type.additional-info": "附加信息",
  "tree.type.subblock": "子块",
  "tree.type.extension": "扩展",
  "tree.type.application": "应用扩展",
  "tree.type.trailer": "结束符",
  "tree.type.zip": "ZIP",
  "tree.type.central-directory": "中央目录",
  "tree.type.record": "记录",
  "tree.type.folder": "目录",
  "tree.type.local-header": "本地文件头",
  "tree.type.extra": "扩展字段",
  "tree.type.epub": "EPUB",
  "tree.type.container": "容器",
  "tree.type.rootfile": "OPF 引用",
  "tree.type.metadata": "元数据",
  "tree.type.manifest": "清单",
  "tree.type.spine": "阅读顺序",
  "tree.type.guide": "指南",
  "tree.type.toc": "目录",
  "tree.type.chapter": "章节",
  "tree.type.item": "资源",
  "tree.type.itemref": "顺序项",
  "tree.type.reference": "指南项",
  "tree.type.pdf": "PDF",
  "tree.type.xref": "交叉引用",
  "tree.type.xref-row": "表项",
  "tree.type.object": "对象",
  "tree.type.objstm": "对象流",
  "tree.type.pages": "页面树",
  "tree.type.page": "页面",
  "tree.type.encryption": "加密",
  "tree.type.eof": "文件尾",
  "tree.type.ai": "AI",
  "tree.type.ai-private": "AI 私有数据",
  "tree.type.dsc": "DSC",
  "tree.type.dsc-comment": "DSC 注释",
  "tree.type.ps-pages": "页面",
  "tree.type.cdr": "CDR",

  // 属性区
  "props.filename": "文件名",
  "props.size": "大小",
  "props.mime": "MIME",
  "props.detected": "内容检测",
  "props.unknown": "无法识别",
  "props.mismatchLabel": "类型告警",
  "props.mismatchValue": "扩展名与内容不符",
  "props.md5": "MD5",
  "props.sha256": "SHA256",
  "props.lines": "行数",
  "props.chars": "字符数",
  "props.categoryBase": "基础属性",
  "props.categoryImage": "图片属性",
  "props.categoryExif": "EXIF",
  "props.categoryOther": "{0} 属性",
  "props.copy": "复制",
  "props.expand": "展开",
  "props.collapse": "收起",
  "props.analyze": "解析",
  "props.expandDetail": "展开解析",
  "props.collapseDetail": "收起解析",

  // 节点框
  "node.tab.hex": "Hex",
  "node.tab.preview": "预览",
  "node.tab.structure": "解压结构",
  "node.range": "节点内 {0} — {1} / {2}",
  "node.fileOffset": "　文件偏移 {0}",
  "node.loadingSuffix": "（加载中...）",
  "node.hexFailed": "无法读取节点字节",
  "node.previewLoading": "正在加载预览...",
  "node.previewFailed": "预览加载失败",
  "node.previewAlt": "节点预览",
  "node.htmlTitle": "节点 HTML 预览",
  "node.structureLoading": "正在解压并解析结构...",
  "node.structureFailed": "解压结构加载失败",
  "node.dataLoading": "正在读取节点数据...",
  "node.dataFailed": "无法读取节点数据",
  "node.close": "收起节点框",

  // 源文
  "text.empty": "暂无文本内容",
  "text.loading": "正在加载...",
  "text.range": "第 {0}–{1} 行",
  "text.total": " / 共 {0} 行",
  "text.loadingSuffix": "（加载中...）",
  "text.truncatedLine": "…（此行过长，仅显示前 4096 字符）",
  "text.truncatedLines": "本页有 {0} 行内容过长，已截断展示",
  "text.prev": "上一页",
  "text.next": "下一页",

  // EPUB
  "epub.chapterFailed": "章节加载失败",
  "epub.outlineFailed": "目录加载失败",
  "epub.noChapters": "这本电子书没有可预览的章节",
  "epub.chapterLoading": "正在加载章节...",
  "epub.emptyChapter": "该章节没有可显示的内容",
  "epub.loading": "加载中...",
  "epub.chapter": "第 {0} 章",
  "epub.position": "第 {0} / {1} 页 · 第 {2} / {3} 章",

  // PDF
  "pdf.noPages": "该 PDF 没有可显示的页面",
  "pdf.outlineFailed": "页信息加载失败",
  "pdf.readingOutline": "读取页信息...",
  "pdf.readingPages": "正在读取 PDF 页信息...",
  "pdf.measuring": "正在测量内容框...",
  "pdf.pageFailed": "第 {0} 页渲染失败",
  "pdf.rendering": "正在渲染第 {0} 页...",
  "pdf.pageAlt": "第 {0} 页",
  "pdf.position": "第 {0} / {1} 页",

  // 搜索
  "search.placeholder": "搜索(支持正则)...",
  "search.matches": "个匹配",
  "search.regex": "正则",
  "search.searching": "搜索中...",

  // 翻页
  "pager.first": "首页",
  "pager.prev": "上一页",
  "pager.next": "下一页",
  "pager.last": "末页",

  // 上传
  "upload.drag": "拖拽文件到此处",
  "upload.release": "释放以导入文件",
  "upload.choose": "选择文件",
  "upload.processing": "正在处理...",
  "upload.failed": "上传失败",
  "upload.tooLarge": "文件大小超过上限（最大 {0}MB）",

  // 站点简介
  "about.supportTitle": "支持的文件格式",
  "about.disclaimerTitle": "免责声明",
  "about.bugReport":
    "## 问题反馈\n\n如果发现任何问题，请发送邮件至 [artozi@outlook.com](mailto:artozi@outlook.com) 提交错误，尽量详细地描述发现的问题，如果可能的话附上对应的文件。",

  // 结构框
  "structure.failed": "无法解析文件结构",
  "structure.loading": "正在解析结构...",
  "structure.references": "规范定义：",

  // 编码
  "encoding.label": "编码:",
  "encoding.detected": " (检测)",
  "encoding.current": "当前编码: {0}",

  // Hex
  "hex.range": "地址: {0} — {1} / {2}",
  "hex.loadingSuffix": "（加载中...）",

  // 图片
  "image.alt": "图片预览",
  "image.failed": "无法加载图片",

  // Markdown
  "markdown.empty": "暂无内容",

  // 接口兜底
  "api.requestFailed": "请求失败（HTTP {0}）",

  // 语言切换
  "locale.zh": "中",
  "locale.en": "EN",
  "locale.switch": "切换语言",
}

export type MessageKey = keyof typeof zh
export type Messages = Record<MessageKey, string>
