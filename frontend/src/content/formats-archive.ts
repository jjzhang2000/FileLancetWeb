/**
 * 格式介绍页正文：压缩包家族（ZIP、EPUB），中英各一套。
 *
 * 事实来源（不写解析器做不到的事）：
 * - `backend/app/structure/adapters/zip_tree.py`：本地文件头 30 字节定长前缀与
 *   名称/扩展字段、中央目录条目 46 字节前缀与所读字段、EOCD 22 字节与注释、
 *   回退查找窗口 66,000 字节、Zip64 定位记录/结束记录/0x0001 扩展字段、
 *   条目描述拼装顺序、扩展字段标签 0x5455 / 0x7875 / 0x7075 / 0x9901、
 *   解压输入 8 MB / 输出 256 KB / 文本值 20 万字符、存储条目 4 KB CRC 预算；
 * - `backend/app/structure/adapters/epub.py`：根层节点顺序与文案、mimetype 校验、
 *   container.xml → OPF → 元数据/清单/阅读顺序/指南/目录、索引 2 万条与 1.2 秒、
 *   单个 XML 512 KB、各项数量上限、路径解析与降级说明；
 * - `backend/app/structure/registry.py` 的 ZIP_FORMAT / EPUB_FORMAT（签名、MIME、
 *   `epub_book_preview`）与 `match_path` 的 EPUB 兜底；`file_service.py` 的内容检测；
 * - 前端节点框：`NodeViewPanel.tsx` 的 Hex / 预览 / 解压结构三个 Tab。
 *
 * 注意：本文件与其余 `formats-*.ts` 一样是纯数据，不 import 任何 React / 浏览器 API。
 */

import type { FormatFamilyContent } from "./formats-types.ts"

export const ARCHIVE_FORMATS: FormatFamilyContent = {
  zh: {
    zip: {
      heading: "ZIP 压缩包结构",
      lead: "ZIP 不是一个装了压缩数据的黑盒：每个成员都写成一条独立记录，文件末尾再放一张中央目录把这些记录索引起来，最后一条结束记录指向这张目录。三段各司其职，看懂它们的偏移关系，就能在不整包解压的前提下说清每个文件在哪里、被怎么压缩、校验值是多少。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "ZIP 把每个成员写成「本地文件头 + 数据区」，然后在整个文件末尾追加一张中央目录，逐条登记名称、压缩方式、大小、CRC 与本地头偏移，最后以一条中央目录结束记录收尾，指明目录的位置与大小。三段各有自己的签名：本地文件头以 `50 4B 03 04` 开头，中央目录条目以 `50 4B 01 02` 开头，结束记录以 `50 4B 05 06` 开头。空压缩包没有成员，只剩一条结束记录，所以 `50 4B 05 06` 同样算合法的文件头。",
            },
            {
              type: "p",
              text: "本站选中央目录作为条目来源，而不是顺着本地文件头逐条往前走：中央目录是压缩包的权威索引，一次顺序扫描就能拿到名称、CRC、压缩方式、压缩与原始大小、本地头偏移和修改时间，既不必解压，也不必猜数据区到哪里结束。反过来，本地文件头链在流式写入时长度字段常被写成 0（真实长度放进了数据描述符），无法可靠分页。代价是结束记录缺失时没有兜底：本工具不会退回本地头链扫描，而是给一个可读的截断节点，而不是编出一份半对半错的条目表。",
            },
            {
              type: "ul",
              items: [
                "结束记录从文件末尾向前查找，回退窗口取「文件大小」与「66,000 字节」中的较小值；这个窗口按「22 字节固定部分 + 最长 65,535 字节注释」向上取整到 66,000。",
                "名称解析为空时条目显示为「（无名条目）」；以 `/` 结尾的条目是目录。",
                "条目顺序就是中央目录里的顺序，不按名称重排。",
                "注释区只在结束记录里出现，最长 65,535 字节，不参与条目索引。",
              ],
            },
          ],
        },
        {
          id: "records",
          heading: "三段结构的字段",
          blocks: [
            {
              type: "p",
              text: "本地文件头是 30 字节定长前缀加两段变长数据。字段位置固定，所以结构树里的偏移可以直接和 Hex 视图对上。",
            },
            {
              type: "table",
              columns: ["字段", "偏移", "长度", "取值 / 含义"],
              rows: [
                ["签名", "0", "4 B", "`50 4B 03 04`"],
                [
                  "版本需求",
                  "4",
                  "2 B",
                  "解压所需的最低版本，显示为「20 (2.0)」这样的形式",
                ],
                [
                  "通用标志",
                  "6",
                  "2 B",
                  "按位读出加密（0x0001）、数据描述符（0x0008）、UTF-8 文件名（0x0800）；没有标志时只给十六进制",
                ],
                [
                  "压缩方法",
                  "8",
                  "2 B",
                  "0 存储、8 deflate、12 bzip2、14 LZMA、93 Zstandard、98 PPMd、99 AES 加密等，表外取值显示为「方法 N」",
                ],
                ["修改时间", "10", "2 B", "DOS 时间，拆成 时:分:秒"],
                ["修改日期", "12", "2 B", "DOS 日期，拆成 年-月-日"],
                ["CRC-32", "14", "4 B", "未压缩数据的校验值"],
                [
                  "压缩大小",
                  "18",
                  "4 B",
                  "数据区字节数；Zip64 条目此处常为全 1，展开的字段按原始 4 字节显示",
                ],
                [
                  "原始大小",
                  "22",
                  "4 B",
                  "解压后字节数；Zip64 条目同样可能是全 1",
                ],
                ["名称长度", "26", "2 B", "文件名字节数"],
                ["扩展长度", "28", "2 B", "扩展字段字节数"],
                ["文件名", "30", "变长", "按 UTF-8 解码，非法字节替换"],
                [
                  "扩展字段",
                  "30 + 名称长度",
                  "变长",
                  "见下文；没有字段时不出节点",
                ],
              ],
            },
            {
              type: "p",
              text: "中央目录条目的固定前缀是 46 字节，名称从第 46 字节开始，之后依次是扩展字段与条目注释。适配器读取的字段如下——未列出的字节只被跳过，不解释语义。",
            },
            {
              type: "table",
              columns: ["字段", "偏移", "长度", "说明"],
              rows: [
                [
                  "签名",
                  "0",
                  "4 B",
                  "`50 4B 01 02`；不符即判中央目录截断",
                ],
                ["通用标志", "8", "2 B", "最低位为 1 就标「加密」"],
                ["压缩方法", "10", "2 B", "与本地文件头同理"],
                [
                  "修改时间 / 修改日期",
                  "12 / 14",
                  "各 2 B",
                  "拼成 `YYYY-MM-DD HH:MM`；非法组合不显示时间",
                ],
                [
                  "CRC-32",
                  "16",
                  "4 B",
                  "显示成 8 位大写十六进制",
                ],
                [
                  "压缩大小",
                  "20",
                  "4 B",
                  "与原始大小一起显示为「压缩 B → 原始 B」",
                ],
                [
                  "原始大小",
                  "24",
                  "4 B",
                  "为 0xFFFFFFFF 时去 Zip64 扩展字段取真实值",
                ],
                [
                  "名称长度 / 扩展长度 / 注释长度",
                  "28 / 30 / 32",
                  "各 2 B",
                  "三个长度决定这一条记录到哪里结束",
                ],
                ["本地头偏移", "42", "4 B", "指向该成员的本地文件头"],
                ["文件名", "46", "变长", "条目节点使用的就是这个名称"],
              ],
            },
            {
              type: "p",
              text: "结束记录固定 22 字节，后面可以跟一段注释。它把目录的位置、长度与条目数写在文件末尾，是整包的入口。",
            },
            {
              type: "table",
              columns: ["字段", "偏移", "长度", "说明"],
              rows: [
                ["签名", "0", "4 B", "`50 4B 05 06`"],
                ["磁盘号", "4", "2 B", "分卷压缩包的当前盘号"],
                ["中央目录所在磁盘", "6", "2 B", "通常与上一个字段相同"],
                ["本盘条目数", "8", "2 B", "本盘上的条目数，原样显示"],
                [
                  "总条目数",
                  "10",
                  "2 B",
                  "中央目录里的条目总数；为 0xFFFF 时改读 Zip64 记录",
                ],
                [
                  "目录大小",
                  "12",
                  "4 B",
                  "为 0xFFFFFFFF 时真实值在 Zip64 记录里；展开的字段给原始 4 字节值",
                ],
                [
                  "目录偏移",
                  "16",
                  "4 B",
                  "指向中央目录起点；Zip64 时同样读 Zip64 记录",
                ],
                ["注释长度", "20", "2 B", "0 到 65,535 字节"],
                ["注释", "22", "变长", "有长度时按 UTF-8 解码展示"],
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
              text: "上传一份 ZIP，结构树根层只有三类节点，展开后每一层都对应一段真实字节：",
            },
            {
              type: "ul",
              items: [
                "`Signature`：前 4 字节的十六进制加一句含义——本地文件头签名、空压缩包的结束记录，或「非 ZIP 本地文件头签名」。",
                "`中央目录`：描述给出条目数、目录字节数与截断说明，并注明「条目取自中央目录（含名称/CRC/偏移，无需扫描数据区）」；目录偏移写在结束记录节点的描述里。展开后逐条列出，每页 100 条、单次上限 500 条。",
                "条目节点名就是条目路径，描述按「目录 / 压缩方法 / 压缩 → 原始大小 / CRC / 修改时间 / 加密 / Zip64」拼成一行，例如 `deflate · 3,981 B → 12,040 B · CRC 7A1B2C3D · 2024-05-06 12:34`。",
                "以 `/` 结尾的条目是目录节点，只有字节区间、不可展开；其余条目展开后先给 `本地文件头`（描述「30 B 头 + 名称 N B + 扩展 M B」），再给 `数据`，零字节条目没有 `数据` 节点。",
                "`本地文件头` 展开后按上一节那张字段表逐项给出（字段从「版本需求」开始，签名由节点自身的前 4 字节覆盖），外加 `扩展字段` 集合：0x5455 扩展时间戳（修改/访问/创建时间）、0x7875 Unix UID/GID、0x7075 Unicode 路径、0x9901 AES 加密头都会拆成字段，未知标签保留字节区间与 Hex。",
                "`数据` 在树里只给「压缩数据 N B」；点开节点框才按需读 Hex、预览或解压结构。预览类型只看条目名（`.html` / `.htm` / `.xhtml` / `.svg` 走 HTML，`.jpg` / `.jpeg` / `.jpe` / `.png` / `.gif` / `.bmp` / `.webp` 走图片，`.txt` / `.css` / `.csv` / `.js` / `.json` / `.md` / `.xml` / `.opf` / `.ncx` 走文本，其余扩展名没有预览 Tab），不解压后再嗅探内容。",
                "`中央目录结束记录` 展开给出磁盘号、本盘条目数与总条目数、目录大小与偏移、注释长度，有注释时连注释文本一起列出。",
                "条目是平铺的：工具不会把 `a/b/c.txt` 折叠成三层文件夹，只按中央目录顺序逐条给出，目录条目单列。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与相邻格式的差异",
          blocks: [
            {
              type: "p",
              text: "ZIP 与 EPUB 共用同一个文件头，这是本站最容易混淆的一处；与 PDF、AI 和图片格式之间则没有共享的签名，也没有可套用的层级。",
            },
            {
              type: "ul",
              items: [
                "ZIP 与 EPUB：签名都是 `50 4B 03 04`，光看文件头无法区分。分流依据是容器内容——包里有 `META-INF/container.xml`，或 `mimetype` 声明 `application/epub+zip`，就按电子书解析；两者都没有才留在压缩包。EPUB 的容器层就是这里这套 ZIP 结构，只是上面多叠了一层 OPF 语义。",
                "ZIP 与 PDF、AI：三者没有共同签名，也不共享层级。压缩包不解码像素、不渲染页面，它的职责是把成员按偏移交出来；要读页面描述或图像数据，得看条目里的内容本身。",
                "ZIP 与图片格式：条目里装的是原始字节，图片预览取决于条目名带的是哪个扩展名；压缩包自身没有画布、位深或颜色模式这类字段。",
                "空压缩包与截断文件：前者只剩一条结束记录，仍是合法 ZIP；后者找不到结束记录，工具给可读说明而不是一份错误的结构。",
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
                "单条目解压输入上限 8 MB、输出上限 256 KB，文本值再夹在 20 万字符；超过上限只给「超过解压上限」的说明，不会把整包读进内存。",
                "只解开你点开的那一个条目：主结构树不递归展开嵌套压缩包，要看里层结构得在节点框的「解压结构」Tab 里再手动展开一层。",
                "存储条目（压缩方法 0）在 4 KB 探测预算内做一次 CRC 校验，不符只写进描述、不拒绝解析；deflate 条目在解压预览时校验，损坏时给「压缩数据损坏，无法解压」。",
                "加密条目只列结构：名称、方法、大小、CRC 与偏移照常显示，数据区不解压、不给文本值。",
                "解压预览只支持存储与 deflate 两种方法；bzip2、LZMA、Zstandard、PPMd、AES 等只显示压缩方法并提示「不支持解压预览」。",
                "Zip64 按规范处理：结束记录的条目数为 0xFFFF、或目录大小/偏移为 0xFFFFFFFF 时读定位记录与 Zip64 结束记录，条目大小或偏移为 0xFFFFFFFF 时读 0x0001 扩展字段；扩展字段缺失就标「大小/偏移未知」，不猜数值。",
                "扩展名与内容不符时以内容为准：扩展名不是 `.zip` 但内容是 ZIP，仍按压缩包解析；扩展名是 `.zip` 而文件头不是 ZIP 签名，结构能力关闭，退回 Hex 与 MD5 / SHA256。",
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
                { page: "tool", label: "上传 ZIP，在结构树里展开中央目录与条目" },
                { page: "epub", label: "EPUB 文件结构：ZIP 容器上的 OCF / OPF 语义" },
                {
                  page: "text",
                  label: "结构化文本与纯文本：JSON / XML / HTML / CSS / Markdown / TXT",
                },
                { page: "signature", label: "文件头（魔数）对照表" },
              ],
            },
          ],
        },
      ],
    },
    epub: {
      heading: "EPUB 电子书结构",
      lead: "EPUB 不是一种新的容器，而是「ZIP 容器 + 一套图书语义」：容器根目录必须有一条写着 `application/epub+zip` 的 mimetype、一份 `META-INF/container.xml` 指明 OPF 包文档的位置，再由 OPF 描述元数据、资源清单、阅读顺序与目录。看 EPUB 因此要分两层：先看压缩包怎么组织，再看这本书是怎么被描述的。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "EPUB 的文件头就是 ZIP 的本地文件头 `50 4B 03 04`，没有任何专属魔数。把它和普通压缩包区分开的是容器里的三样东西：根路径的 `mimetype`、`META-INF/container.xml`，以及 container.xml 指向的 OPF 包文档。`mimetype` 的内容必须是 `application/epub+zip`，规范要求它是包内第一条条目并以存储方式写入；章节、样式、字体与图片都只是普通 ZIP 条目。",
            },
            {
              type: "p",
              text: "OPF 是这本书的说明书：`metadata` 给标题、语言、标识符与各类 meta；`manifest` 把每个资源的 id 映射到包内路径与媒体类型；`spine` 用 idref 排出阅读顺序；可选的 `guide` 标注封面、目录页这类入口；目录则来自 `toc.ncx`（EPUB 2 的 NCX）或带 `properties=\"nav\"` 的 XHTML（EPUB 3）。",
            },
            {
              type: "p",
              text: "值得拆开看的原因很具体：封面图对应哪个 manifest id、第 7 章在压缩包里落在哪个偏移、spine 里哪几项标了 linear=no——这些问题在阅读器界面上看不到，只能回到容器与 OPF 里找。工具把两层放在同一棵树里，正是为了让这些引用关系可以顺着点下去。",
            },
          ],
        },
        {
          id: "ocf",
          heading: "容器层：识别点与判定",
          blocks: [
            {
              type: "p",
              text: "容器层的字节布局与 ZIP 逐字节相同：本地文件头 30 字节加名称与扩展字段，中央目录条目 46 字节前缀加名称，结束记录 22 字节加注释。EPUB 页面把这一段完全交给 ZIP 适配器，只在根层多加两个节点。",
            },
            {
              type: "table",
              columns: ["识别点", "位置", "本站的判定方式"],
              rows: [
                [
                  "本地文件头签名",
                  "偏移 0，`50 4B 03 04`（空包为 `50 4B 05 06`）",
                  "文件头不是 ZIP 签名就直接报「不是有效的 EPUB 文件」，不做语义层",
                ],
                [
                  "`mimetype`",
                  "包内根路径的条目",
                  "读出内容（最多 256 字符）与 `application/epub+zip` 比对，一致写「媒体类型校验通过」，不一致写明实际值",
                ],
                [
                  "mimetype 的位置与压缩方式",
                  "首条目 / 存储",
                  "不是第一条、或被压缩时给出规范提示，但仍继续解析",
                ],
                [
                  "`META-INF/container.xml`",
                  "包内固定路径",
                  "缺失或不是合法 XML 时只留一句可读说明，容器层照常展开",
                ],
                [
                  "`rootfile`",
                  "container.xml 内部",
                  "读出 `full-path`、`media-type`、`version`；最多列 8 个引用，第一个用来定位 OPF",
                ],
                [
                  "OPF 包文档",
                  "rootfile 的 full-path",
                  "不在包内、不是合法 XML 时给说明；正常时读出 package 的 version 与 unique-identifier",
                ],
              ],
            },
          ],
        },
        {
          id: "opf",
          heading: "语义层：OPF 与目录",
          blocks: [
            {
              type: "p",
              text: "语义层的每个节点都指向 OPF 或导航文档里的某一项，字节区间则接到被引用条目的数据区，因此点开就能看到那段 XML 或那个资源。",
            },
            {
              type: "table",
              columns: ["节点", "取自", "显示内容"],
              rows: [
                [
                  "元数据",
                  "OPF 的 `metadata`",
                  "逐项列出：元素名（`title`、`language`、`identifier` 等——命名空间前缀被去掉），或 `meta` 的 `property` / `name`；值截到 200 字符",
                ],
                [
                  "清单",
                  "OPF `manifest` 的 `item`",
                  "节点名是 `id`，描述是 `href` 与 `media-type`，带 `properties` 时补 `properties=...`",
                ],
                [
                  "阅读顺序",
                  "OPF `spine` 的 `itemref`",
                  "节点名是 `idref`，描述标 `linear` 或 `linear=no`",
                ],
                [
                  "指南",
                  "OPF `guide` 的 `reference`",
                  "节点名是 `type`（cover、toc 等），描述是 `href` 与 `title`；包里没有 guide 就不出这个节点",
                ],
                [
                  "目录",
                  "`toc.ncx` 的 `navMap`，或 `nav.xhtml` 里 `type` 含 `toc` 的 `nav`",
                  "章节树：节点名取 `navLabel/text` 或链接文字，描述给目标路径与「N 个子章节」",
                ],
                [
                  "rootfile",
                  "`META-INF/container.xml`",
                  "`full-path` 作为节点名，描述给媒体类型与版本",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "目录优先取 spine 上 `toc` 指向的 NCX；没有就找 manifest 里 `properties` 含 `nav` 的 XHTML；两者都找不到时给一句「未找到导航文档（toc.ncx / nav.xhtml）」，而不是留一个空节点。",
                "包内路径统一解析：去掉 `#` 锚点与查询串、百分号解码、折叠 `./` 与 `..`，以 `/` 开头视为包根；解析结果永远落在包内，跳不出去。",
                "名称查找先精确匹配，找不到再不区分大小写匹配一次——有些工具写出的 href 大小写与真实条目名不一致。",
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
              text: "上传一份 EPUB 后，结构树根层是固定顺序的几个节点：",
            },
            {
              type: "ul",
              items: [
                "`Signature`：前 4 字节十六进制，含义写成「EPUB 文件头（ZIP 本地文件头）」，与普通 ZIP 页面的措辞区分开。",
                "`mimetype`：描述给内容的前 60 个字符加上校验结论——是否等于 `application/epub+zip`、是不是首条目、有没有被压缩；展开后就是这个条目的本地文件头与数据。",
                "`中央目录`：与 ZIP 页一致，条目平铺、每页 100 条。",
                "`书籍结构`：描述是「container.xml → OPF → 元数据 / 清单 / 阅读顺序 / 目录」加「按需展开」；条目索引被截断时额外写一句「索引截断，仅覆盖前部分条目」。展开后依次得到 `container.xml`、`元数据`、`清单`、`阅读顺序`（包里有 guide 时还有 `指南`），最后是 `目录`。",
                "章节、清单项与 rootfile 都能直接点开节点框：字节区间被接到被引用条目，预览 Tab 直接渲染内嵌 XHTML 或图片，解压结构 Tab 继续展开该资源的内部结构；带子章节的节点仍可点箭头就地展开。",
                "`中央目录结束记录`：目录偏移、大小与注释长度，与 ZIP 页同一套读法。",
                "页面上方的「预览」Tab 按 spine 的顺序逐章渲染，用的是同一份 OPF 结论，因此「目录里看到的章节名」和「阅读视图里翻到的章节」能对上。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与相邻格式的差异",
          blocks: [
            {
              type: "p",
              text: "EPUB 与 ZIP 是「同签名、不同语义」，与 PDF 则是「两种完全不同的书」——前者靠内容分流，后者靠版式定义。",
            },
            {
              type: "ul",
              items: [
                "ZIP：EPUB 的容器层就是标准 ZIP，两者都从 `50 4B 03 04` 开始。分流不靠签名而靠内容：内容检测给出 `application/epub+zip` 时直接按 EPUB；只认出 `application/zip` 时再看包里有没有 `META-INF/container.xml`，或 mimetype 是否声明 `application/epub+zip`，有就改判电子书，没有才留在压缩包。",
                "判定顺序也解释了另一种现象：一本电子书被改名成 `.zip`，仍可能以电子书打开，因为这次分流先看内容检测，扩展名不参与。",
                "PDF：固定版式的页面描述文件，页面尺寸写在页面对象里，工具按页渲染；EPUB 是可重排的 XHTML 与 CSS 资源加上一份 OPF 阅读顺序，工具按章渲染。两者的「页」不是同一件事，偏移也不能互相套用。",
                "普通 ZIP 改名成 `.epub`：内容检测只认出 `application/zip`，包里又没有 `META-INF/container.xml` 与 `mimetype` 声明时，它仍按压缩包解析，不会凭空生出书籍节点；「缺少 META-INF/container.xml」这句说明只在文件已被判为 EPUB（首条目就是 `mimetype`）却真的缺 container.xml 时出现。",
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
                "条目索引最多扫 2 万条、耗时受 1.2 秒预算约束，超出即停止并标注索引截断；语义层只在已索引的条目里查找，因此超大包里靠后的容器文件可能找不到。",
                "单个 XML 条目（container.xml、OPF、NCX、nav）解压上限 512 KB，超过就不给语义层，只提示超过读取上限，不整体解压也不解析。",
                "各项数量上限：元数据 120 项、清单 300 项、阅读顺序 500 项、指南 60 项、目录 300 项且嵌套不超过 4 层、rootfile 8 个；超出部分标注截断。",
                "container.xml 缺失或非法、OPF 不在包内或非法、导航文档缺失、语义层出现意外异常，都降级成可读说明节点，不抛原生异常，容器层继续可用。",
                "容器层沿用 ZIP 的边界：单条目解压输入上限 8 MB、输出上限 256 KB，加密条目只列结构、不解密。",
                "扩展名是 `.epub` 而文件头不是 ZIP 签名时，结构能力关闭，页面退回 Hex 与 MD5 / SHA256。",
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
                { page: "tool", label: "上传 EPUB，在结构树里展开 container.xml 与 OPF" },
                { page: "zip", label: "ZIP 压缩包结构：本地头、中央目录与结束记录" },
                { page: "pdf", label: "PDF 文件结构：固定版式的另一种「书」" },
                { page: "signature", label: "文件头（魔数）对照表" },
              ],
            },
          ],
        },
      ],
    },
  },
  en: {
    zip: {
      heading: "ZIP archive structure",
      lead: "A ZIP file is not a black box of compressed bytes: each member has its own record, a central directory near the end of the file indexes those records, and an end-of-central-directory record points at that directory. Once the offsets between the three parts make sense, you can say where every member lives, how it is compressed and what its checksum is without unpacking the archive.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "A ZIP writes each member as a local file header followed by its data, then appends a central directory that records the name, compression method, sizes, CRC and local header offset of every member, and closes the archive with an end-of-central-directory record stating where that directory is and how large it is. Each part has its own signature: local file headers start with `50 4B 03 04`, central directory entries with `50 4B 01 02`, and the end record with `50 4B 05 06`. An empty archive has no members at all and keeps only the end record, which is why `50 4B 05 06` also counts as a valid ZIP header.",
            },
            {
              type: "p",
              text: "This site takes its entries from the central directory instead of walking the local headers one by one. The central directory is the authoritative index: a single sequential scan yields names, CRCs, compression methods, compressed and uncompressed sizes, local header offsets and modification times, with no inflation and no guessing where a data area ends. A local-header chain, by contrast, often stores zero lengths while streaming (the real sizes sit in a data descriptor) and cannot be paged reliably. The trade-off is that a missing end record has no fallback: rather than scanning local headers and inventing a half-correct listing, the tool reports a readable truncated node.",
            },
            {
              type: "ul",
              items: [
                "The end record is searched backwards from the end of the file inside a window of the smaller of the file size and 66,000 bytes — a window rounded up from the 22-byte fixed part plus a maximum 65,535-byte comment.",
                "An entry whose name decodes to nothing is shown as an unnamed entry; entries ending in `/` are directories.",
                "Entry order is the order inside the central directory, not a sorted order.",
                "The comment lives only in the end record, can reach 65,535 bytes and is not part of the entry index.",
              ],
            },
          ],
        },
        {
          id: "records",
          heading: "Fields of the three parts",
          blocks: [
            {
              type: "p",
              text: "A local file header is a 30-byte fixed prefix followed by two variable-length runs. Field positions never move, so offsets in the structure tree line up directly with the hex view.",
            },
            {
              type: "table",
              columns: ["Field", "Offset", "Length", "Value / meaning"],
              rows: [
                ["Signature", "0", "4 B", "`50 4B 03 04`"],
                [
                  "Version needed",
                  "4",
                  "2 B",
                  "Minimum extraction version, shown as 20 (2.0)",
                ],
                [
                  "General purpose flags",
                  "6",
                  "2 B",
                  "Decoded bit by bit: encrypted (0x0001), data descriptor (0x0008), UTF-8 name (0x0800); hex only when no flag is set",
                ],
                [
                  "Compression method",
                  "8",
                  "2 B",
                  "0 stored, 8 deflate, 12 bzip2, 14 LZMA, 93 Zstandard, 98 PPMd, 99 AES and so on; unknown codes read as “method N”",
                ],
                ["Modified time", "10", "2 B", "DOS time, split into hour:minute:second"],
                ["Modified date", "12", "2 B", "DOS date, split into year-month-day"],
                ["CRC-32", "14", "4 B", "Checksum of the uncompressed data"],
                [
                  "Compressed size",
                  "18",
                  "4 B",
                  "Bytes in the data area; a Zip64 entry usually holds all ones here and the field list shows that raw 4-byte value",
                ],
                [
                  "Uncompressed size",
                  "22",
                  "4 B",
                  "Size after inflation; also all ones for a Zip64 entry",
                ],
                ["Name length", "26", "2 B", "Bytes of file name"],
                ["Extra length", "28", "2 B", "Bytes of extra fields"],
                ["File name", "30", "variable", "Decoded as UTF-8 with replacement"],
                [
                  "Extra fields",
                  "30 + name length",
                  "variable",
                  "See below; no node when there are none",
                ],
              ],
            },
            {
              type: "p",
              text: "A central directory entry has a 46-byte fixed prefix; the name starts at byte 46 and is followed by the extra field and the entry comment. These are the fields the adapter actually reads — anything not listed is skipped rather than interpreted.",
            },
            {
              type: "table",
              columns: ["Field", "Offset", "Length", "Notes"],
              rows: [
                [
                  "Signature",
                  "0",
                  "4 B",
                  "`50 4B 01 02`; a mismatch means the directory is truncated",
                ],
                ["General purpose flags", "8", "2 B", "Bit 0 set means encrypted"],
                ["Compression method", "10", "2 B", "Same codes as the local header"],
                [
                  "Modified time / date",
                  "12 / 14",
                  "2 B each",
                  "Rendered as `YYYY-MM-DD HH:MM`; invalid combinations are hidden",
                ],
                ["CRC-32", "16", "4 B", "Shown as eight uppercase hex digits"],
                [
                  "Compressed size",
                  "20",
                  "4 B",
                  "Together with the next field it reads “compressed B → original B”",
                ],
                [
                  "Uncompressed size",
                  "24",
                  "4 B",
                  "0xFFFFFFFF sends the reader to the Zip64 extra field",
                ],
                [
                  "Name / extra / comment lengths",
                  "28 / 30 / 32",
                  "2 B each",
                  "The three lengths decide where this record ends",
                ],
                ["Local header offset", "42", "4 B", "Points at the member's local file header"],
                ["File name", "46", "variable", "The name used as the entry node label"],
              ],
            },
            {
              type: "p",
              text: "The end record is 22 fixed bytes plus an optional comment. It stores the location, length and entry count of the directory at the very end of the file and is the entry point to the whole archive.",
            },
            {
              type: "table",
              columns: ["Field", "Offset", "Length", "Notes"],
              rows: [
                ["Signature", "0", "4 B", "`50 4B 05 06`"],
                ["Disk number", "4", "2 B", "Current disk of a spanned archive"],
                ["Directory start disk", "6", "2 B", "Usually identical to the previous field"],
                [
                  "Entries on this disk",
                  "8",
                  "2 B",
                  "Entry count on this disk, shown as stored",
                ],
                [
                  "Total entries",
                  "10",
                  "2 B",
                  "Total count in the central directory; 0xFFFF switches to the Zip64 record",
                ],
                [
                  "Directory size",
                  "12",
                  "4 B",
                  "0xFFFFFFFF means the real value sits in the Zip64 record; the field list shows the raw 4 bytes",
                ],
                [
                  "Directory offset",
                  "16",
                  "4 B",
                  "Start of the central directory; Zip64 also reads the Zip64 record",
                ],
                ["Comment length", "20", "2 B", "Anywhere from 0 to 65,535 bytes"],
                ["Comment", "22", "variable", "Decoded as UTF-8 when the length is non-zero"],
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
              text: "After uploading a ZIP, the root level holds only three kinds of node, and each level below it maps to real bytes:",
            },
            {
              type: "ul",
              items: [
                "`Signature`: the first four bytes in hex plus a verdict — local file header signature, end record of an empty archive, or “not a ZIP local file header signature”.",
                "`Central directory`: the description reports the entry count, the directory size and any truncation note, and states that entries come from the central directory (names, CRCs and offsets, no data scan); the directory offset appears in the end record's description. Expanding it lists entries 100 at a time, up to 500 per request.",
                "An entry node is labelled with its path and described as one line of directory marker, compression method, compressed → uncompressed size, CRC, modification time, encryption and Zip64, for example `deflate · 3,981 B → 12,040 B · CRC 7A1B2C3D · 2024-05-06 12:34`.",
                "Entries ending in `/` are directory nodes: they expose a byte range and refuse to expand. Every other entry expands into `Local file header` (described as “30 B header + N B name + M B extra”) and `Data`, and a zero-byte member has no `Data` node.",
                "`Local file header` expands into the field table above item by item, starting at “version needed” because the signature is covered by the node's own first four bytes, plus an `Extra fields` collection: 0x5455 extended timestamps (modified/accessed/created), 0x7875 Unix UID/GID, 0x7075 Unicode path and 0x9901 AES header are broken into fields, while unknown tags keep their byte range and hex.",
                "`Data` shows only “compressed data N B” in the tree; opening the node panel is what fetches the hex, the preview or the decompressed structure. The preview type comes from the entry name alone — `.html` / `.htm` / `.xhtml` / `.svg` as HTML, `.jpg` / `.jpeg` / `.jpe` / `.png` / `.gif` / `.bmp` / `.webp` as images, `.txt` / `.css` / `.csv` / `.js` / `.json` / `.md` / `.xml` / `.opf` / `.ncx` as text, and every other suffix gets no preview tab — inflated bytes are never sniffed again.",
                "`End of central directory record` expands into disk numbers, entries on this disk and in total, directory size and offset, comment length, and the comment text when present.",
                "Entries stay flat: `a/b/c.txt` is not folded into three folders, it is listed in central-directory order with directory entries called out separately.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How it differs from neighbouring formats",
          blocks: [
            {
              type: "p",
              text: "ZIP and EPUB share a header, which is the easiest confusion on this site; with PDF, AI and the image formats there is neither a shared signature nor a hierarchy to borrow.",
            },
            {
              type: "ul",
              items: [
                "ZIP versus EPUB: both start with `50 4B 03 04`, so the header alone decides nothing. The routing looks inside the container — a `META-INF/container.xml`, or a `mimetype` entry declaring `application/epub+zip`, makes it an ebook; only when both are absent does it stay an archive. EPUB's container layer is exactly this ZIP structure with an OPF layer stacked on top.",
                "ZIP versus PDF and AI: there is no common signature and no shared hierarchy. An archive neither decodes pixels nor renders pages; its job is to hand members out by offset, and reading pages or images means looking at the bytes inside a member.",
                "ZIP versus image formats: a member holds raw bytes, so an image preview depends on the suffix in the entry name; the archive itself has no canvas, bit depth or colour mode of its own.",
                "Empty versus truncated: an empty archive still keeps a valid end record, while a truncated one has none — and then the tool says so instead of inventing a structure.",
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
                "Inflation is capped at 8 MB of input and 256 KB of output per entry, with text values clamped to 200,000 characters; beyond that you get an “exceeds the inflate limit” note and the archive is never loaded whole.",
                "Only the entry you open is inflated: the main tree does not recurse into nested archives, and reaching an inner structure means expanding one more level by hand in the node panel's decompressed-structure tab.",
                "A stored entry (method 0) gets one CRC check inside a 4 KB probe budget, and a mismatch is only reported, never a reason to refuse parsing; deflate entries are verified during inflate preview and report corrupt data when they fail.",
                "Encrypted entries are listed structurally only: name, method, sizes, CRC and offset still show, but the data area is not inflated and no text value is offered.",
                "Inflate preview covers stored and deflate only; bzip2, LZMA, Zstandard, PPMd and AES report their method and state that preview is unsupported.",
                "Zip64 follows the specification: 0xFFFF entries or a 0xFFFFFFFF directory size/offset in the end record leads to the locator and the Zip64 end record, and 0xFFFFFFFF member sizes or offsets lead to the 0x0001 extra field. When that field is missing the sizes are marked unknown instead of guessed.",
                "Content wins over the extension: a ZIP body named `.txt` is still parsed as an archive, while a `.zip` that does not start with a ZIP signature loses structure support and falls back to hex plus MD5 / SHA256.",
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
                { page: "tool", label: "Upload a ZIP and walk the central directory" },
                { page: "epub", label: "EPUB structure: OCF / OPF semantics on top of ZIP" },
                {
                  page: "text",
                  label: "Structured and plain text: JSON / XML / HTML / CSS / Markdown / TXT",
                },
                { page: "signature", label: "File signature (magic number) reference" },
              ],
            },
          ],
        },
      ],
    },
    epub: {
      heading: "EPUB e-book structure",
      lead: "EPUB is not a new container but a ZIP container plus a layer of book semantics: the root holds a `mimetype` entry reading `application/epub+zip`, `META-INF/container.xml` names the OPF package document, and the OPF describes metadata, the resource manifest, the reading order and the table of contents. Reading an EPUB therefore means reading two layers — how the archive is organised, then how the book is described.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "The file header of an EPUB is an ordinary ZIP local file header, `50 4B 03 04`, with no magic number of its own. What separates it from a plain archive are three things inside: a root-level `mimetype` entry, `META-INF/container.xml`, and the OPF package document that container.xml points at. The mimetype must read `application/epub+zip`, and the specification requires it to be the first entry and stored uncompressed; chapters, stylesheets, fonts and images are just ordinary ZIP entries.",
            },
            {
              type: "p",
              text: "The OPF is the book's specification sheet: `metadata` carries title, language, identifiers and assorted meta entries; `manifest` maps each resource id to a path inside the container and a media type; `spine` orders the reading sequence through idrefs; an optional `guide` marks entry points such as the cover or the table of contents; and the navigation document is either `toc.ncx` (EPUB 2) or an XHTML file carrying `properties=\"nav\"` (EPUB 3).",
            },
            {
              type: "p",
              text: "The reasons to pull it apart are concrete: which manifest id is the cover image, which byte offset chapter seven starts at, which spine items are flagged linear=no. None of that is visible in a reader's UI — it only exists in the container and the OPF. Keeping both layers in one tree is what makes those references clickable.",
            },
          ],
        },
        {
          id: "ocf",
          heading: "Container layer: what identifies it",
          blocks: [
            {
              type: "p",
              text: "The container bytes are identical to ZIP: a 30-byte local header plus name and extra fields, a 46-byte central directory prefix plus name, and a 22-byte end record plus comment. The EPUB page hands that whole layer to the ZIP adapter and only adds two nodes at the root.",
            },
            {
              type: "table",
              columns: ["Identification point", "Location", "How this site decides"],
              rows: [
                [
                  "Local header signature",
                  "Offset 0, `50 4B 03 04` (`50 4B 05 06` for an empty archive)",
                  "A header that is not a ZIP signature fails immediately with “not a valid EPUB file”; no semantic layer is attempted",
                ],
                [
                  "`mimetype`",
                  "Root-level entry of the container",
                  "Its content (at most 256 characters) is compared with `application/epub+zip`; a match reports “media type verified”, a mismatch states the actual value",
                ],
                [
                  "mimetype position and compression",
                  "First entry / stored",
                  "Being late or compressed triggers a specification note but parsing continues",
                ],
                [
                  "`META-INF/container.xml`",
                  "Fixed path inside the container",
                  "Missing or invalid XML leaves a readable note while the container layer still expands",
                ],
                [
                  "`rootfile`",
                  "Inside container.xml",
                  "`full-path`, `media-type` and `version` are read; up to 8 references are listed and the first locates the OPF",
                ],
                [
                  "OPF package document",
                  "The rootfile's full-path",
                  "Absent from the container or invalid XML produces a note; otherwise the package version and unique-identifier are reported",
                ],
              ],
            },
          ],
        },
        {
          id: "opf",
          heading: "Semantic layer: OPF and navigation",
          blocks: [
            {
              type: "p",
              text: "Every semantic node points at an item in the OPF or the navigation document, and its byte range is bound to the data area of the referenced entry — which is why clicking one shows that XML or that resource straight away.",
            },
            {
              type: "table",
              columns: ["Node", "Source", "What it shows"],
              rows: [
                [
                  "Metadata",
                  "OPF `metadata`",
                  "One row per element: the element name with its namespace prefix stripped (`title`, `language`, `identifier` and so on) or, for `meta`, its `property` / `name`; values are clipped to 200 characters",
                ],
                [
                  "Manifest",
                  "`item` elements of OPF `manifest`",
                  "Label is the `id`; the description gives `href` and `media-type`, plus `properties=...` when present",
                ],
                [
                  "Reading order",
                  "`itemref` elements of OPF `spine`",
                  "Label is the `idref`; the description says `linear` or `linear=no`",
                ],
                [
                  "Guide",
                  "`reference` elements of OPF `guide`",
                  "Label is the `type` (cover, toc and so on) with `href` and `title`; the node is absent when the package has no guide",
                ],
                [
                  "Table of contents",
                  "`navMap` of `toc.ncx`, or the `nav` whose `type` contains `toc` in `nav.xhtml`",
                  "A chapter tree: the label comes from `navLabel/text` or the anchor text, the description gives the target path and “N sub-chapters”",
                ],
                [
                  "rootfile",
                  "`META-INF/container.xml`",
                  "`full-path` as the label, media type and version in the description",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "Navigation prefers the NCX referenced by spine's `toc`; otherwise the manifest item whose `properties` contain `nav` is used. When neither exists the node says “navigation document not found (toc.ncx / nav.xhtml)” instead of staying empty.",
                "Package paths are resolved uniformly: fragments and query strings are dropped, percent-escapes are decoded, `./` and `..` are folded, and a leading `/` means the container root. The result can never climb out of the archive.",
                "Name lookup is exact first and case-insensitive second, because some tools write hrefs whose case does not match the real entry names.",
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
              text: "After uploading an EPUB the root level appears in a fixed order:",
            },
            {
              type: "ul",
              items: [
                "`Signature`: the first four bytes in hex, labelled “EPUB header (ZIP local file header)” so the wording differs from the plain ZIP page.",
                "`mimetype`: the first 60 characters of its content plus the verification verdict — whether it equals `application/epub+zip`, whether it is the first entry, and whether it was compressed. Expanding it reveals that entry's local header and data.",
                "`Central directory`: identical to the ZIP page, entries 100 per page.",
                "`Book structure`: described as “container.xml → OPF → metadata / manifest / spine / toc” plus “expand on demand”, with an extra “index truncated” note once the entry index is cut off. Expanding it yields `container.xml`, `Metadata`, `Manifest`, `Reading order` (plus `Guide` when the package has one) and finally the table of contents.",
                "Chapters, manifest items and rootfiles open their node panel directly: the byte range is bound to the referenced entry, the preview tab renders the embedded XHTML or image, and the decompressed-structure tab expands that resource further. Nodes with sub-chapters still expand in place from the arrow.",
                "`End of central directory record`: directory offset, size and comment length, read exactly as on the ZIP page.",
                "The preview tab at the top of the page renders chapter by chapter in spine order from the same OPF result, so the names in the contents tree and the chapters you page through agree.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How it differs from neighbouring formats",
          blocks: [
            {
              type: "p",
              text: "EPUB and ZIP share a signature but not a meaning; EPUB and PDF are two entirely different kinds of book, one routed by container content and the other defined by fixed layout.",
            },
            {
              type: "ul",
              items: [
                "ZIP: the container layer is a standard archive and both files start with `50 4B 03 04`. Routing is content-based: a detected `application/epub+zip` goes straight to EPUB; when detection only says `application/zip`, the tool looks for `META-INF/container.xml` or a mimetype entry declaring `application/epub+zip` and reclassifies the file, leaving only the rest as archives.",
                "That order explains a related oddity: an ebook renamed to `.zip` may still open as a book, because detection runs before the extension and the extension takes no part in this decision.",
                "PDF: a fixed-layout page description format whose page sizes live in page objects and which the tool renders page by page; EPUB is reflowable XHTML and CSS plus an OPF reading order, rendered chapter by chapter. Their “pages” are not the same concept and their offsets are not interchangeable.",
                "A plain ZIP renamed to `.epub`: when detection only sees `application/zip` and the container holds neither `META-INF/container.xml` nor a `mimetype` declaration, it is still parsed as an archive with no book nodes invented; the “missing META-INF/container.xml” note only appears for a file already routed to EPUB (its first entry is `mimetype`) that really lacks container.xml.",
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
                "The entry index scans at most 20,000 entries within a 1.2-second budget and stops with a truncation flag; the semantic layer only searches what was indexed, so container files late in a very large archive can be missed.",
                "A single XML entry (container.xml, OPF, NCX, nav) is inflated up to 512 KB; beyond that the semantic layer is skipped with an “exceeds the read limit” note instead of inflating or parsing the whole file.",
                "Item limits: 120 metadata entries, 300 manifest items, 500 spine items, 60 guide references, 300 navigation items nested at most 4 levels deep, and 8 rootfiles; anything beyond is marked truncated.",
                "A missing or invalid container.xml, an OPF outside the container or invalid, a missing navigation document and any unexpected semantic failure all degrade into readable notes without throwing, and the container layer keeps working.",
                "The container layer inherits the ZIP limits: 8 MB of input and 256 KB of output per entry, with encrypted entries listed structurally and never decrypted.",
                "When the extension says `.epub` but the header is not a ZIP signature, structure support is switched off and the page falls back to hex plus MD5 / SHA256.",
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
                { page: "tool", label: "Upload an EPUB and walk container.xml and the OPF" },
                { page: "zip", label: "ZIP structure: local headers, central directory, end record" },
                { page: "pdf", label: "PDF structure: the other kind of book, fixed layout" },
                { page: "signature", label: "File signature (magic number) reference" },
              ],
            },
          ],
        },
      ],
    },
  },
}
