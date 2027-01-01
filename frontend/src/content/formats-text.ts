/**
 * 「结构化文本与纯文本」家族页正文：JSON / XML / HTML / CSS / Markdown / TXT 合并成一页
 * （页面标识 `text`）。这些格式没有魔数，判定靠编码与结构特征，合并讲比拆成六页更清楚。
 *
 * 事实来源（不写解析器做不到的事）：
 * - `backend/app/structure/adapters/json_tree.py`：JSON Pointer 路径与 `~0` / `~1` 转义、
 *   一层子项分页（默认 100、上限 500）、值预览 200 字符、完整值 200000 字符 / 800000 字节、
 *   删除 BOM 与空白后定位根值、单子项 0.08 秒与单请求 1.2 秒探测预算、容器无内联值；
 * - `markup_tree.py`：文档层子项种类（元素 / 文本 / 注释 / doctype / 处理指令 / CDATA）、
 *   属性在前内容在后、`bom` 单独节点、HTML 空元素 / 原始文本 / 可选闭合标签 / 块级元素
 *   隐式闭合 `p` / 标签名不区分大小写 / EOF 未闭合延伸、两套容错模式；
 * - `css_tree.py`：规则块、at-rule 与声明三层、前导空白压缩成单空格、跳过注释与
 *   `url(...)` 内部分隔符、未闭合块延伸到本层末尾、`bom` 单独节点；
 * - `registry.py`：MARKDOWN 只有 `markdown_preview`（无 `paged_builder`）、TEXT 的
 *   `text/` 前缀匹配、各文本格式的扩展名与 MIME、匹配顺序（JSON → XML → HTML → CSS → TEXT）；
 * - `services/file_service.py`：`SNIFF_BYTES` 8 KB 窗口、BOM 与 UTF-16 LE / BE 解码、
 *   无 BOM UTF-16 的零字节占比 0.2 / 配对占比 0.8、控制字符占比 0.02、
 *   首字符 `{` / `[` / `<` 的 JSON / XML 嗅探；
 * - `services/text_service.py`：4096 字节编码探测、200 行分页、单行 4096 字符上限、
 *   行号列号从 1 起、搜索 5000 条上限、统计行数 / 字符数 / 词数。
 *
 * 与 `site.ts` 一样必须保持「纯数据 + 类型」，`vite.config.ts` 会在 Node 侧直接 import。
 */

import type { FormatFamilyContent } from "./formats-types.ts"

export const TEXT_FORMATS: FormatFamilyContent = {
  zh: {
    text: {
      heading: "结构化文本与纯文本的结构",
      lead: "JSON、XML、HTML、CSS、Markdown 与 TXT 都没有魔数：开头几个字节不构成签名，多敲一个空格也还是同样的格式。判断它们靠的是编码与结构特征——能不能按 UTF-8 解码、零字节怎么分布、第一个非空白字符是什么；但内容检测对文本只会给出 `text/plain`、`application/json`、`application/xml` 三种结论，HTML 与 CSS、Markdown 与 TXT 之间靠扩展名与 MIME 分流。而结构树能给到几层，取决于每种语法里哪些东西是真的有边界。",
      sections: [
        {
          id: "what",
          heading: "为什么这类格式没有魔数",
          blocks: [
            {
              type: "p",
              text: "魔数是「某个偏移上是确定的几个字节」：PNG 一定是 `89 50 4E 47`，ZIP 一定是 `50 4B`。文本格式给不出这种承诺——一份 JSON 可以从 `{` 开始，可以是 BOM 加 `{`，也可以是 UTF-16 里占两字节的 `{`；换行、缩进、尾随空白怎么变，它还是 JSON。签名表的每一行都必须能被字节比对，所以这些格式根本进不了那张表。",
            },
            {
              type: "p",
              text: "但「没有签名」不等于「无法判断」。文本有自己的判定依据，而且比单个魔数更严格：它要求窗口内的字节解得开（文件不超过 8 KB 时就是整篇）、结构也成立。本站的做法是先排掉二进制，再从三样线索里认出文本——编码标记、零字节分布、首个非空白字符。",
            },
            {
              type: "ul",
              items: [
                "二进制签名优先：先跑已知二进制签名的识别（PNG、ZIP、PDF 等），命中就直接按那个内容类型返回，文本嗅探根本不启动。因此一个改名成 `.txt` 的 PNG 不会得到一份乱码文本。",
                "编码标记优先于内容：`EF BB BF` 按 UTF-8，`FF FE` 与 `FE FF` 分别按 UTF-16 小端与大端，去掉 BOM 之后再解码。",
                "没有 BOM 时看零字节：以 ASCII 为主的 UTF-16 文本里大约一半字节是 `0x00`，而二进制数据的零字节占比通常远低于此，这条分布规律就是无 BOM UTF-16 的判据。",
                "以上都解不出来，再看控制字符：出现 `0x00` 直接判二进制；没有 `0x00` 且控制字节很少，就仍按纯文本处理——GBK 这类编码的字节解不成 UTF-8，但控制字符占比很低。",
              ],
            },
          ],
        },
        {
          id: "rules",
          heading: "判定规则：BOM、零字节、首字符与控制字符",
          blocks: [
            {
              type: "p",
              text: "内容检测只读文件开头 8 KB（`SNIFF_BYTES`）。文件不超过 8 KB 时窗口就是全文，判定可以「实解」；更大的文件只看到前段，结论是「像不像」而不是「是不是」。同一份规则也写在文件头（魔数）对照表里，这里给出完整顺序。",
            },
            {
              type: "table",
              columns: ["特征", "检测窗口", "判定结果"],
              rows: [
                [
                  "编码标记 `EF BB BF`",
                  "偏移 0",
                  "UTF-8 BOM：去掉 3 字节后按 UTF-8 解码",
                ],
                [
                  "编码标记 `FF FE` / `FE FF`",
                  "偏移 0",
                  "UTF-16 小端 / 大端：去掉 BOM 后按对应字节序解码",
                ],
                [
                  "零字节分布（无 BOM）",
                  "前 8 KB",
                  "零字节占比不低于 20% 时才分配对统计（以 2 字节为一个配对）：奇数位为零的配对不少于 80%、偶数位为零的不超过 20% → UTF-16 小端；反过来的分布 → UTF-16 大端；两种都不成立就不猜，交给 UTF-8 解码",
                ],
                [
                  "零字节与解码失败",
                  "前 8 KB",
                  "既无 BOM、也猜不出 UTF-16、又解不成 UTF-8：只要出现 `0x00` 即判为二进制",
                ],
                [
                  "控制字符占比",
                  "前 8 KB",
                  "没有 `0x00`，且除 `09` `0A` `0C` `0D` 之外的控制字节（`7F` 也算一个）低于 2% → 仍按纯文本（GBK 等其它编码）；达到或超过 2% → 二进制",
                ],
                [
                  "首个非空白字符是 `{` 或 `[`",
                  "前 8 KB",
                  "JSON：文件不超过窗口长度时用完整解析校验；更大的文件只要求前段出现 `\":` 或 `\",\"`",
                ],
                [
                  "首个非空白字符是 `<`",
                  "前 8 KB",
                  "XML：完整文件交 XML 解析器试解析；更大的文件看是否以 `<?xml` 开头或 `<` 后紧跟字母、下划线",
                ],
                ["其余可解码文本", "前 8 KB", "`text/plain`"],
              ],
            },
            {
              type: "p",
              text: "解码与嗅探是两步，表里的前五行都属于解码：先按 BOM 去掉编码标记，没有 BOM 就按零字节分布猜 UTF-16，再试 UTF-8；全都失败时才用控制字符占比判定二进制。只有解码成功之后，才轮到表里后三行的结构嗅探——因此一份 UTF-16 的 JSON 同样会被认成 `application/json`，编码不影响结构判定。嗅探前会去掉 BOM 与前导空白，`{`、`[`、`<` 指的都是「第一个非空白字符」。结构嗅探只区分 JSON、XML 与「其余文本」三种结果：它不会报 `text/html` 或 `text/css`，HTML、CSS、Markdown、TXT 在这一层都只是 `text/plain`（除非文件正好落进上面的 JSON / XML 规则）。",
            },
          ],
        },
        {
          id: "json",
          heading: "JSON：键值层级",
          blocks: [
            {
              type: "p",
              text: "JSON 的边界是语法自己给的：对象与数组有明确的起止，标量有明确的结尾。适配器不在请求里整篇解析，而是在只读映射上做字节扫描，每次只定位目标节点并解析它的一层直接子项。",
            },
            {
              type: "ul",
              items: [
                "根节点固定叫 `JSON`，根层的每个子项就是一对键值（对象）或一个元素（数组）。节点标题是键名或数组下标，类型列是值类型：`object`、`array`、`string`、`number`、`boolean`、`null`。",
                "对象与数组的取值列只给 `{ … }` 或 `[ … ]` 这样的占位（空容器直接是 `{}` / `[]`），不内联内容；字符串给带引号的前 200 字符并标截断；数字、`true`、`false`、`null` 原样给字节原文。",
                "展开任意容器只取一层：默认 100 项一页、最多 500 项，取满即停，剩下的交给「加载更多」，不会为了翻完一页去扫后面的几十 MB。",
                "路径就是 JSON Pointer，例如 `/0/2` 表示根数组第 0 项的第 2 个子项；键里的 `~` 与 `/` 按 RFC 6901 转义成 `~0` 与 `~1`。",
                "标量节点可以单独取值：字符串上限 200000 字符（原始区间 800000 字节），超出即截断并标记；对象与数组没有内联值，取值会明确说明这一点。",
                "首屏有预算：跳过单个子项最多 0.08 秒，一次请求合计 1.2 秒；预算用尽的子项只返回节点本身，长度记 0 并标截断，继续翻页时再算。",
                "报错是可读的：字符串未闭合、意外结束、缺少键值分隔符、结构不匹配、路径不存在，各给一句原因，而不是抛一个行号。",
              ],
            },
            {
              type: "p",
              text: "文件开头的 `EF BB BF` 在定位根值时被跳过，但不单独成为节点——在这份树里 BOM 只是偏移起点的一部分，根节点的偏移直接指向第一个 `{` 或 `[`。",
            },
          ],
        },
        {
          id: "markup",
          heading: "XML 与 HTML：元素树与属性",
          blocks: [
            {
              type: "p",
              text: "这两种格式共用一个标签扫描器，产物也是同一套：文档层是元素、文本、注释、doctype、处理指令与 CDATA；元素层则是「属性在前、内容在后」。",
            },
            {
              type: "ul",
              items: [
                "元素节点的标题是标签名，描述是起始标签的原文预览（最多 200 字符）；展开后先列出这个元素的全部属性（标题是属性名、描述是取值预览），再列内容里的文本与子元素。",
                "文本节点的标题统一是 `(text)`，描述是去掉首尾空白后的前 200 字符；文档层的纯空白文本不单独成行。",
                "注释、doctype、处理指令与 CDATA 各自成节点：doctype 的名称转成小写（如 `html`），处理指令以目标名作标题（如 `xml`），CDATA 的内容不并进相邻文本。",
                "元素能否展开取决于「有没有属性、内容里有没有东西」；没有属性也没有内容的元素就是叶子。",
                "路径是子项序号，例如 `/1/3` 表示文档第 1 个子项的第 3 个子项；文本、属性这类叶子可以单独取完整文本，上限同样是 200000 字符。",
              ],
            },
            {
              type: "p",
              text: "两个模式的差别只在容错，不在层级。XML 模式只认显式闭合标签：`<a>` 必须等到 `</a>`，找不到就把区间拉到文件末尾。HTML 模式按浏览器的习惯放宽，规则是固定的几张表：",
            },
            {
              type: "ul",
              items: [
                "空元素不参与嵌套：`area`、`base`、`br`、`col`、`embed`、`hr`、`img`、`input`、`link`、`meta`、`param`、`source`、`track`、`wbr`。",
                "`script`、`style`、`textarea`、`title` 的内部按原始文本处理，不再找标签，整段作为一个文本节点。",
                "可选闭合标签遇到同名兄弟即隐式闭合：`p`、`li`、`td`、`th`、`tr`、`dt`、`dd`、`option`、`optgroup`、`thead`、`tbody`、`tfoot`、`colgroup`。",
                "块级元素的起始标签会顺手闭合还没结束的 `p`：`div`、`address`、`article`、`aside`、`blockquote`、`dl`、`fieldset`、`footer`、`form`、`h1`–`h6`、`header`、`hr`、`main`、`nav`、`ol`、`pre`、`section`、`table`、`ul`。",
                "多余的闭合标签直接跳过，标签名比较不区分大小写；到文件末尾仍未闭合的元素，内容延伸到末尾——所以极不严格的 HTML 也只会多出或少掉子项，不会因为缺标签而报错。",
              ],
            },
            {
              type: "p",
              text: "走哪套模式由格式判定决定，不由内容决定：`.html`、`.htm`、`.xhtml` 默认是 HTML 模式，`.xml`、`.xsl`、`.xsd`、`.svg`、`.plist`、`.rss`、`.atom` 等走 XML 模式。这里有个真实的分叉：8 KB 以内的 `.html` 只要能整篇通过 XML 解析、更大的文件只要以 `<?xml` 开头或 `<` 后紧跟字母、下划线，内容检测就会报 `application/xml`，而 XML 在匹配顺序里排在 HTML 之前，于是这份文件按严格 XML 建树，容错就消失了——层级仍然一样，能否容忍未闭合标签却变了。以 `<!` 开头（如 `<!DOCTYPE html>`）的文档不在这条前缀规则里，仍按 HTML 模式处理。",
            },
          ],
        },
        {
          id: "css",
          heading: "CSS：选择器与声明",
          blocks: [
            {
              type: "p",
              text: "CSS 的层级比前两者浅：整份样式表是一串规则，规则里是声明，声明是「属性 + 值」。结构树就按这三层展开，块内同时有声明与嵌套规则时按出现顺序混排。",
            },
            {
              type: "ul",
              items: [
                "顶层子项有三类：规则块（标题是选择器）、以 `@` 开头的 at-rule（标题是 `@media …` 这样的一行前导）、以及不带花括号的语句型条目。节点的类型列相应是 `rule`、`at-rule` 或 `declaration`。",
                "规则与 at-rule 的标题会把内部换行与连续空白压成一个空格，便于单行展示；超过 200 字符即截断。",
                "展开一个规则块，得到它内部的声明与嵌套规则；声明节点的标题是属性名，描述是值的预览，同样 200 字符上限。",
                "声明可以单独取值，完整值上限 200000 字符；规则块这类没有值的节点在取值时给出一句「该节点没有可展开的值」，而不是返回空串。",
                "扫描会跳过注释与字符串，并跟踪括号配对（`url(...)` 这类函数内部的 `;`、`{`、`}` 不算分隔）；字符串里的反斜杠会连下一个字节一起跳过。",
                "块没有闭合时，区间直接延到本层末尾，不抛错也不标截断——也就是说紧随其后的内容都被算进这个块，要展开它才看得到。只有探测超出预算（单子项 0.08 秒）才会中断扫描并把节点标为未解析，此时后续兄弟要再翻一页才定位得到。",
                "文件开头的 `EF BB BF` 单独成一个 `bom` 节点（偏移 0、长度 3），不计入第一个选择器——这一点和 XML / HTML 一致，和 JSON 不同。",
              ],
            },
          ],
        },
        {
          id: "lines",
          heading: "Markdown 与 TXT：渲染、源文与 Hex",
          blocks: [
            {
              type: "p",
              text: "这两类没有结构适配器，工具能给的就是渲染、源文与 Hex。写清楚这一点比含糊地说「支持 Markdown」有用：Markdown 在格式注册表里只有整体渲染预览，没有按节点展开的构建函数，所以它的标签页里没有结构树。",
            },
            {
              type: "ul",
              items: [
                "Markdown 的预览是整篇渲染：标题、段落、列表、代码块、引用与分隔线按渲染结果排出来。渲染器只装了 CommonMark、没有 GFM 扩展，管道表格这类扩展语法会按普通段落显示。它不产生任何结构节点，因此没有标题大纲，也不能从某个标题跳到树里的位置。",
                "文件超过 2 MB 时预览标签只给一句提示、不再加载全文，正文只能按源文分页看，避免一次性把小半本书的正文传给浏览器。",
                "源文视图对 Markdown、TXT 以及 JSON / XML / HTML / CSS 都可用：编码自动检测只读开头 4096 字节，置信度低于 0.7 且该编码不是 UTF-8 / ASCII 时再试一次 UTF-8（前 4096 字节确实是合法 UTF-8 才切换）；也可以在工具栏手动切换，切换后按新编码重新分页。",
                "源文一次取 200 行，行号是文件里的真实行号；单行超过 4096 字符会截断并标记，压缩成一行的 JSON 因此不会把排版拖死。",
                "统计给出行数、字符数（含行尾换行）与不含空白的词数，属性区展示前两项；搜索支持普通文本与正则，返回行号与从 1 开始的列号，命中超过 5000 条即截断，零长度匹配会被跳过（否则高亮无法定位）。",
                "TXT 除此之外只有 Hex。没有专门适配器、而扩展名或内容检测落在 `text/` 一类的文件（`.csv`、`.js`、`.log` 等）同样落到这一档：能读、能搜、能看字节，但不建树。",
                "Markdown 与 TXT 都没有「按格式字段」可看的东西，判断内容类型这时只能靠解码结果与首字符——一段没有 `{` 也没有 `<` 的散文，内容检测给出的就是 `text/plain`。",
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
              text: "签名表列不到这些格式，是因为它们不满足「固定偏移上的确定字节」这个前提，而不是因为它们无法识别。反过来，识别文本的代价是判定更依赖上下文：同一个字节序列在不同编码下是不同的字符，所以必须先确定编码，再谈结构。",
            },
            {
              type: "ul",
              items: [
                "文本与二进制的分界由内容检测划：内容被判为二进制、而扩展名属于文本族时，不给文本标签页，直接回落到字节兜底——免得把二进制当 HTML 解出一棵假结构。",
                "反过来内容优先：`.txt` 里装的是 ZIP，就按压缩包解析；装的是能认出来的 JSON，就按 JSON 给结构树，而不是照着扩展名当纯文本。",
                "文本族内部不算类型不符：`text/plain` 与 `application/json`、`application/xml` 属于同一族，扩展名与内容检测不一致不会触发类型告警。",
                "HTML 与 XML 的区别不在字符集，而在容错：XML 要求每个标签显式闭合，HTML 允许空元素与可选闭合标签，`script` / `style` 内部不当标签解析。同一个扫描器加两套容错策略，所以两者看到的层级是同构的。",
                "与 PDF、EPUB 这类容器也不同：PDF 的文本藏在流里，要先按过滤器解码；EPUB 的章节本身是 XHTML，但工具不为它建标签树——章节条目按 `.xhtml` 后缀走净化后的 HTML 预览，字节来自压缩包条目。",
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
                "不做 JSON Schema 校验，不做 XSD / DTD 校验，不展开外部实体，也不解析命名空间前缀：`ns:tag` 会原样成为节点标题。",
                "结构适配器一律把字节区间按 UTF-8 解码：`&amp;` 这类实体不还原成字符，看到的仍是源码里的写法；文件实际是 UTF-16 或 GBK 时，树里的文本会是乱码——工具栏的编码选择只作用于源文视图。",
                "结构是惰性的：每次只给一层，探测有预算（单子项 0.08 秒、单请求 1.2 秒）；超大子项的长度按 0 记并标截断，这不代表文件损坏。",
                "内容检测只读开头 8 KB：超过 8 KB 的 JSON 数组如果前 8 KB 里没有键值对特征，内容类型会被报成 `text/plain`；扩展名仍会让它按 JSON 解析，但属性区显示的就是这个结论。",
                "解码时坏字节被替换成替换字符而不报错；整篇看着像乱码时，先在源文工具栏换编码，再判断文件是否损坏。",
                "Markdown 的渲染阈值是 2 MB，超过只看源文；渲染与结构树互不补全，树里没有的东西不会因为预览能画出来就出现在树里。",
                "XML 模式只按显式闭合标签算区间，不做配对校验；多出来的闭合标签会被跳过，而不是被当成错误报出来。",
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
                { page: "tool", label: "上传文本，在结构树与源文之间对照" },
                { page: "signature", label: "文件头（魔数）对照表" },
                { page: "zip", label: "ZIP 压缩包结构：条目解压后还能接着解析" },
                { page: "epub", label: "EPUB 电子书结构：章节就是 XHTML" },
              ],
            },
          ],
        },
      ],
    },
  },
  en: {
    text: {
      heading: "How structured and plain text is laid out",
      lead: "JSON, XML, HTML, CSS, Markdown and TXT have no magic number: the first few bytes carry no signature, and one more space does not change what the file is. They are identified by encoding and structure instead — whether the bytes decode as UTF-8, how the zero bytes are distributed, what the first non-space character is — but for text, content detection only reaches three answers: `text/plain`, `application/json` and `application/xml`; telling HTML from CSS, or Markdown from TXT, is left to the extension and MIME type. How deep the structure tree can go depends on which parts of each grammar have real boundaries.",
      sections: [
        {
          id: "what",
          heading: "Why these formats have no magic number",
          blocks: [
            {
              type: "p",
              text: "A magic number promises specific bytes at a specific offset: PNG is always `89 50 4E 47`, ZIP always starts with `50 4B`. Text cannot make that promise. A JSON file may start with `{`, with a BOM followed by `{`, or with the two bytes that encode `{` in UTF-16; change the line endings, re-indent it, add trailing whitespace, and it is still JSON. Every row of a signature table has to be checkable byte for byte, so these formats never get a row.",
            },
            {
              type: "p",
              text: "Having no signature is not the same as being undecidable, though. Text has its own evidence, and it is stricter than a magic number in one respect: it asks the bytes in the window to decode (the whole file when it is 8 KB or less) and the structure to hold. The order used here rules out binary first, then recognises text from three clues — an encoding mark, the zero-byte distribution, and the first non-space character.",
            },
            {
              type: "ul",
              items: [
                "Binary signatures come first: known signatures (PNG, ZIP, PDF and so on) are checked up front, and a hit returns that content type immediately, so text sniffing never starts. A PNG renamed to `.txt` therefore never becomes a page of mojibake.",
                "An encoding mark outranks content: `EF BB BF` means UTF-8, `FF FE` and `FE FF` mean UTF-16 little and big endian, and the BOM is stripped before decoding.",
                "Without a BOM the zero bytes decide: ASCII-dominant UTF-16 text is roughly half `0x00` bytes, while binary data sits far below that, and this distribution is exactly what identifies BOM-less UTF-16.",
                "When nothing decodes, control characters have the last word: a single `0x00` means binary, while text with no `0x00` and very few control bytes is still plain text — GBK and similar encodings do not decode as UTF-8 but stay well under that ratio.",
              ],
            },
          ],
        },
        {
          id: "rules",
          heading: "The rules: BOM, zero bytes, first character, control ratio",
          blocks: [
            {
              type: "p",
              text: "Content detection reads at most the first 8 KB (`SNIFF_BYTES`). When the file is no larger than 8 KB the window is the whole file and the verdict can be a real parse; above that only the front is seen, so the answer is \"looks like\" rather than \"is\". The same rules appear on the file signature page; here is the full order.",
            },
            {
              type: "table",
              columns: ["Feature", "Window", "Verdict"],
              rows: [
                [
                  "Encoding mark `EF BB BF`",
                  "offset 0",
                  "UTF-8 BOM: strip three bytes, decode as UTF-8",
                ],
                [
                  "Encoding mark `FF FE` / `FE FF`",
                  "offset 0",
                  "UTF-16 little / big endian: strip the BOM, decode with that byte order",
                ],
                [
                  "Zero-byte distribution (no BOM)",
                  "first 8 KB",
                  "Only once NUL bytes reach 20% is pairing counted (one pair per two bytes): 80% or more of the pairs are zero at the odd position and 20% or less at the even one → UTF-16 little endian; the mirror pattern → big endian; when neither holds no guess is made and UTF-8 gets its turn",
                ],
                [
                  "Zero bytes plus decode failure",
                  "first 8 KB",
                  "No BOM, no UTF-16 guess, no valid UTF-8: any `0x00` means binary",
                ],
                [
                  "Control-character ratio",
                  "first 8 KB",
                  "No `0x00`, and control bytes other than `09` `0A` `0C` `0D` — `7F` counts as one — stay below 2% → still plain text (GBK and friends); 2% or more → binary",
                ],
                [
                  "First non-space character is `{` or `[`",
                  "first 8 KB",
                  "JSON: a file within the window is parsed for real; a larger one only has to show `\":` or `\",\"` early on",
                ],
                [
                  "First non-space character is `<`",
                  "first 8 KB",
                  "XML: a complete file goes through an XML parser; a larger one must start with `<?xml` or `<` followed by a letter or underscore",
                ],
                ["Any other decodable text", "first 8 KB", "`text/plain`"],
              ],
            },
            {
              type: "p",
              text: "Decoding and sniffing are two steps, and the first five rows above are all decoding: strip the mark when a BOM is there, guess UTF-16 from the zero-byte distribution when it is not, then try UTF-8; only when every attempt fails do control characters decide binary. Structural sniffing — the last three rows — runs only after a successful decode, which is why a UTF-16 JSON file is still reported as `application/json`; the encoding never changes the structural verdict. The BOM and leading whitespace are dropped before sniffing, so `{`, `[` and `<` always mean the first non-space character. That sniffing yields exactly three outcomes — JSON, XML, or everything else: it never reports `text/html` or `text/css`, so HTML, CSS, Markdown and TXT all come back as `text/plain` at this stage unless the file happens to match the JSON or XML rules above.",
            },
          ],
        },
        {
          id: "json",
          heading: "JSON: the key/value hierarchy",
          blocks: [
            {
              type: "p",
              text: "JSON's boundaries come from its grammar: objects and arrays have explicit starts and ends, scalars have explicit ends. The adapter never parses the whole document per request; it scans bytes over a read-only mapping, locating one target node and parsing only that node's direct children.",
            },
            {
              type: "ul",
              items: [
                "The root node is always called `JSON`, and each root-level child is one key/value pair (object) or one element (array). The node label is the key or array index, and the type column is the value type: `object`, `array`, `string`, `number`, `boolean`, `null`.",
                "Objects and arrays show `{ … }` or `[ … ]` in the value column (empty ones are simply `{}` / `[]`) without inlining content; strings show the first 200 quoted characters and are marked truncated; numbers, `true`, `false` and `null` show their raw bytes.",
                "Expanding any container returns exactly one level: 100 items per page by default, 500 at most. A full page stops right there and the rest goes to \"load more\", so the request never scans the tens of megabytes behind it.",
                "The path is a JSON Pointer such as `/0/2` — item 0 of the root array, then its child 2 — with `~` and `/` inside keys escaped as `~0` and `~1` per RFC 6901.",
                "A scalar node can be opened for its full value: strings cap at 200000 characters (800000 raw bytes) and are marked when cut. Objects and arrays have no inline value and say so.",
                "The first screen runs on a budget: 0.08 seconds to skip one child, 1.2 seconds per request. A child that runs out of budget comes back as a node with length 0 and a truncated flag; paging forward picks it up again.",
                "Errors are readable: unterminated string, unexpected end, missing key/value separator, structure mismatch, path not found — each gives one reason instead of a line number.",
              ],
            },
            {
              type: "p",
              text: "A leading `EF BB BF` is skipped when the root value is located but never becomes a node: in this tree the BOM is simply part of where the root starts, and the root offset points straight at the first `{` or `[`.",
            },
          ],
        },
        {
          id: "markup",
          heading: "XML and HTML: element trees and attributes",
          blocks: [
            {
              type: "p",
              text: "Both use one tag scanner and produce the same shape: the document level holds elements, text, comments, doctype, processing instructions and CDATA; an element level holds attributes first and content second.",
            },
            {
              type: "ul",
              items: [
                "An element node is labelled with its tag name and described by a preview of the start tag (200 characters at most). Expanding it lists every attribute first (label is the attribute name, description is a preview of its value), then the text and child elements inside.",
                "Text nodes are always labelled `(text)` and described by the first 200 characters after trimming; whitespace-only text at the document level never becomes a row.",
                "Comments, doctype, processing instructions and CDATA each get their own node: a doctype is lower-cased (such as `html`), a processing instruction is labelled with its target (such as `xml`), and CDATA content is not merged into the neighbouring text.",
                "Whether an element can be expanded depends on having attributes or content; an element with neither is a leaf.",
                "The path is a child index, so `/1/3` means child 3 of document child 1. Text and attribute leaves can be opened for their full text, again capped at 200000 characters.",
              ],
            },
            {
              type: "p",
              text: "The two modes differ only in error tolerance, not in hierarchy. XML mode accepts explicit closing tags only: `<a>` lasts until `</a>`, and without one the range stretches to the end of the file. HTML mode relaxes this the way browsers do, using a few fixed tables.",
            },
            {
              type: "ul",
              items: [
                "Void elements never nest: `area`, `base`, `br`, `col`, `embed`, `hr`, `img`, `input`, `link`, `meta`, `param`, `source`, `track`, `wbr`.",
                "Inside `script`, `style`, `textarea` and `title` everything is raw text — no tag scanning, one text node for the whole body.",
                "Optional closing tags end implicitly at a sibling of the same name: `p`, `li`, `td`, `th`, `tr`, `dt`, `dd`, `option`, `optgroup`, `thead`, `tbody`, `tfoot`, `colgroup`.",
                "A block-level start tag closes an open `p`: `div`, `address`, `article`, `aside`, `blockquote`, `dl`, `fieldset`, `footer`, `form`, `h1`–`h6`, `header`, `hr`, `main`, `nav`, `ol`, `pre`, `section`, `table`, `ul`.",
                "Stray closing tags are skipped, tag names compare case-insensitively, and an element still open at end of file runs to the end — so even very sloppy HTML only gains or loses children instead of raising an error.",
              ],
            },
            {
              type: "p",
              text: "Which mode a file gets is decided by format detection, not by the markup inside it: `.html`, `.htm` and `.xhtml` default to HTML mode, while `.xml`, `.xsl`, `.xsd`, `.svg`, `.plist`, `.rss`, `.atom` and friends go through XML mode. There is a real fork here: an `.html` file of 8 KB or less that an XML parser accepts as a whole, or a larger one that starts with `<?xml` or with `<` followed by a letter or underscore, is detected as `application/xml`, and XML is matched before HTML, so that file is built in strict XML mode and the tolerance disappears — same hierarchy, different tolerance for unclosed tags. A document that opens with `<!` (such as `<!DOCTYPE html>`) does not match that prefix rule and stays in HTML mode.",
            },
          ],
        },
        {
          id: "css",
          heading: "CSS: selectors and declarations",
          blocks: [
            {
              type: "p",
              text: "CSS is shallower than the two markup formats: a stylesheet is a list of rules, a rule contains declarations, and a declaration is a property plus a value. The tree unfolds in exactly those three levels, and when a block mixes declarations with nested rules they are listed in source order.",
            },
            {
              type: "ul",
              items: [
                "Top-level children fall into three kinds: rule blocks (labelled with the selector), at-rules starting with `@` (labelled with the prelude, such as `@media …`) and statement entries without a block. The type column reads `rule`, `at-rule` or `declaration`.",
                "Rule and at-rule labels collapse internal newlines and runs of whitespace into single spaces so they fit one line; anything past 200 characters is truncated.",
                "Expanding a rule block yields its declarations and nested rules; a declaration is labelled with the property and described by a preview of its value, again capped at 200 characters.",
                "Declarations can be opened for their full value, capped at 200000 characters; a node with no value, such as a rule block, answers with \"this node has no expandable value\" instead of returning an empty string.",
                "The scanner skips comments and strings and tracks parenthesis depth, so a `;`, `{` or `}` inside a function such as `url(...)` never counts as a separator; inside a string a backslash takes the next byte with it.",
                "An unclosed block simply runs to the end of its own level, raising no error and setting no truncated flag — which means whatever follows is counted as part of that block and only shows up when you expand it. Only a probe over budget (0.08 seconds per child) aborts the scan and marks the node unresolved; later siblings then need another page to locate.",
                "A leading `EF BB BF` becomes its own `bom` node (offset 0, length 3) and does not count as the first selector — the same as XML and HTML, unlike JSON.",
              ],
            },
          ],
        },
        {
          id: "lines",
          heading: "Markdown and TXT: rendering, source and hex",
          blocks: [
            {
              type: "p",
              text: "These two have no structure adapter, so what the tool can offer is rendering, source text and hex. Saying that plainly beats claiming broad \"Markdown support\": in the format registry Markdown has only a rendering preview and no node builder, which is why its tab set has no structure tree.",
            },
            {
              type: "ul",
              items: [
                "Markdown is previewed as a whole document: headings, paragraphs, lists, code blocks, quotes and rules rendered out. The renderer ships CommonMark only, with no GFM extensions, so pipe tables and the like come out as ordinary paragraphs. It produces no structural nodes, so there is no outline and no jumping from a heading to a place in the tree.",
                "Above 2 MB the preview tab only shows a notice and never loads the whole text; the document can be read through paged source text instead, so half a book is never shipped to the browser in one go.",
                "The source view works for Markdown and TXT as well as JSON, XML, HTML and CSS: encoding is detected from the first 4096 bytes and retried as UTF-8 when confidence is below 0.7 and the guess was not UTF-8 or ASCII (the switch only happens if those 4096 bytes really do decode as UTF-8); it can also be switched by hand in the toolbar, after which the text is re-paged.",
                "Source text arrives 200 lines at a time and line numbers are the real ones in the file; a line past 4096 characters is truncated and flagged, which keeps a minified JSON from destroying the layout.",
                "Statistics report line count, character count (line breaks included) and a word count that excludes whitespace, with the properties panel showing the first two; search handles plain text and regular expressions, returns line numbers and 1-based columns, truncates at 5000 matches and skips zero-length matches because they cannot be highlighted.",
                "Beyond that TXT only has hex. Files with no dedicated adapter whose extension or detected content lands in `text/` (`.csv`, `.js`, `.log`) fall into the same bucket: readable, searchable, byte-inspectable, but no tree.",
                "Neither Markdown nor plain text has format fields to show, so content typing rests entirely on decoding and the first character — prose with no `{` and no `<` is reported as `text/plain`.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How these differ from neighbouring formats",
          blocks: [
            {
              type: "p",
              text: "The signature table cannot list these formats because they fail its one premise, fixed bytes at a fixed offset — not because they cannot be identified. The price of identifying text is that the verdict leans on context: the same bytes are different characters under different encodings, so the encoding has to be settled before structure means anything.",
            },
            {
              type: "ul",
              items: [
                "The text/binary line is drawn by content detection: when the content is judged binary while the extension belongs to the text family, no text tabs appear and the file falls back to bytes — better than parsing binary as HTML and inventing a tree.",
                "Content wins in the other direction too: a `.txt` that holds a ZIP is parsed as an archive, and one that holds recognisable JSON gets a JSON tree instead of being treated as plain text because of its name.",
                "Disagreement inside the text family is not a mismatch: `text/plain`, `application/json` and `application/xml` all count as text, so an extension that disagrees with the detected type raises no warning.",
                "HTML versus XML is about tolerance, not character sets: XML wants every tag closed explicitly, while HTML allows void elements and optional closing tags and treats the inside of `script` and `style` as raw text. One scanner with two policies is why both produce the same hierarchy.",
                "Containers are a different matter: PDF hides its text inside streams that must be decoded through filters first, while an EPUB chapter is XHTML that gets no tag tree here — a `.xhtml` entry is rendered as a sanitized HTML preview, with its bytes coming out of an archive entry.",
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
                "No JSON Schema validation, no XSD or DTD validation, no external entity expansion and no namespace resolution: `ns:tag` becomes a node label exactly as written.",
                "Every structure adapter decodes its byte ranges as UTF-8: entities such as `&amp;` are not turned back into characters, so you see what the source file says; a file that really is UTF-16 or GBK shows mojibake in the tree, because the encoding choice in the toolbar only applies to the source view.",
                "The tree is lazy: one level per request, with budgets of 0.08 seconds per child and 1.2 seconds per request. A child that exceeds them reports length 0 and a truncated flag; that does not mean the file is broken.",
                "Content detection reads only the first 8 KB: a JSON array larger than that whose first 8 KB shows no key/value feature is reported as `text/plain`. The extension still routes it to JSON parsing, but the properties panel shows that verdict.",
                "Bad bytes are replaced during decoding instead of raising an error; when everything looks like mojibake, switch the encoding in the source toolbar before blaming the file.",
                "Markdown renders below 2 MB and shows source only above it; rendering and the tree never fill in for each other, so nothing appears in the tree just because the preview could draw it.",
                "XML mode computes ranges from explicit closing tags and does not validate pairing; extra closing tags are skipped rather than reported as errors.",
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
                { page: "tool", label: "Upload text and compare the tree with the source" },
                { page: "signature", label: "File signature (magic number) reference" },
                { page: "zip", label: "ZIP structure: entries that can be parsed after inflation" },
                { page: "epub", label: "EPUB structure: chapters are just XHTML" },
              ],
            },
          ],
        },
      ],
    },
  },
}
