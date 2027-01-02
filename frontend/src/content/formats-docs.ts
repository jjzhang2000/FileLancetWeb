/**
 * 格式介绍页正文（文档 / 矢量文档家族）：PDF、AI、CDR，中英各一套。
 *
 * 事实来源（只写解析器真正实现的层级、字段名、偏移与长度）：
 * - `backend/app/structure/adapters/pdf.py`：根层八个固定节点、`%PDF` 1024 字节签名窗口、
 *   文件尾 4096 字节内的 `startxref`、经典 xref 表与 xref 流（`/W` / `/Index`）、trailer
 *   字段、对象与对象流、页面树与 MediaBox、加密节点、各项上限；
 * - `ai.py`：PDF 兼容（`%PDF`，私有数据 `/AIPrivateData`）与 PostScript（`%!`）两种形态、
 *   DSC 头注释与 `%%Page` / `%%EOF` 扫描窗口、DSC 值拆字段规则；
 * - `cdr.py`：RIFF 头（签名 / 声明长度 / 表单类型）、`vrsn` 与 `fver` 版本块、记录块与
 *   LIST 嵌套、`ppdt` / `font` / `cmpr` 三种带字段的记录、记录与解压上限；
 * - `registry.py` 的 `signatures` 与 `file_service.py` 的内容检测（filetype + 文本嗅探，
 *   只读开头 8 KB，`SNIFF_BYTES = 8192`）。
 *
 * 与其它 `formats-*.ts` 一样是「纯数据」：不 import 任何 React / 浏览器 API。
 */

// `vite.config.ts` 所在的 tsconfig.node 用 nodenext 解析，相对导入必须带扩展名。
import type { FormatFamilyContent } from "./formats-types.ts"

export const DOC_FORMATS: FormatFamilyContent = {
  zh: {
    pdf: {
      heading: "PDF 文件结构：对象、交叉引用表与 trailer",
      lead: "PDF 不是一页页图画的堆叠，而是一份带索引的对象数据库：文件头之后是若干间接对象，文件尾的 `startxref` 指向交叉引用表，表里逐条写明每个对象在文件中的偏移。把这三层读出来，页面树、图片、字体与元数据的位置就都能定位。",
      sections: [
        {
          id: "pdf-what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "开头是版本行 `%PDF-1.x`（规范允许它出现在前 1024 字节内，前面可以有少量前导字节），其后是按 `N G obj … endobj` 排列的间接对象：对象编号加世代号，内容可以是字典、数组、名字、数字、字符串，也可以是「字典加一段流」。文件末尾附近有 `startxref`，它给出一张交叉引用表的偏移；表由若干子节组成，每个子节先写「起始对象号 + 条数」，随后每条一行「偏移、世代、状态」，规范规定每行固定 20 字节，本站按空白切出这三个字段来读，所以宽度有偏差的畸形表也能读；状态 `n` 表示使用中，`f` 表示空闲。",
            },
            {
              type: "p",
              text: "增量更新与对象流让这套索引变成多层结构：被修改过的 PDF 会保留旧表，用 trailer 的 `/Prev` 指向上一个表；PDF 1.5 起对象还可以不打在文件里，而是压缩进 `/Type /ObjStm` 的对象流，交叉引用表里记为「压缩对象」，只留对象流编号与序号。本站沿 `/Prev` 逐张展开交叉引用表（最多 32 层，遇到环就停），压缩对象则在展开时按对象流取出。",
            },
            {
              type: "ul",
              items: [
                "对象是自描述的：`12 0 obj` 之后第一个字节就能定类型——`/` 是名字，`[` 是数组，`<<` 是字典，`(` 是字面字符串，`<` 是十六进制字符串。",
                "交叉引用表只存偏移与世代，不存对象内容；表项偏移越界时这行仍然可读，只是那一个对象展开会失败并给出说明。",
                "流对象的边界先看 `/Length`：只有声明长度之后 16 字节内确实出现 `endstream` 才采信，否则从流起点向后搜索 `endstream` 并去掉尾部换行，再找不到就截到文件尾。",
              ],
            },
          ],
        },
        {
          id: "pdf-header",
          heading: "文件头、`startxref` 与 trailer 字段",
          blocks: [
            {
              type: "p",
              text: "下面这些位置是本站真正读取的。`startxref` 只在文件最后 4096 字节里搜索，因为规范要求它紧跟 `%%EOF`；找不到就说明这份文件的结构索引不完整，解析器会改走兜底路径。",
            },
            {
              type: "table",
              columns: ["结构", "位置 / 长度", "本站怎么读"],
              rows: [
                [
                  "文件头 `%PDF-`",
                  "签名在前 1024 字节内匹配；节点文本取前 16 字节",
                  "前 16 字节不以 `%PDF-` 开头时标「文件头签名不完整」（文件头前有前导字节即属此列）",
                ],
                [
                  "`startxref`",
                  "文件尾最后 4096 字节",
                  "取后面的整数作为第一张交叉引用表的偏移；越界或缺失时按对象签名扫描",
                ],
                [
                  "经典 xref 表",
                  "`xref` + 子节头 + 每条一行表项",
                  "每条读「偏移 / 世代 / `n` 或 `f`」，`f` 记为空闲对象",
                ],
                [
                  "xref 流",
                  "`startxref` 指向处不是 `xref` 关键字时按流解析（规范里是 `/Type /XRef` 的流对象）",
                  "按 `/W` 的三段宽度切记录，`/Index` 给子节范围；类型 0 是空闲、类型 1 是偏移、类型 2 是对象流编号与序号",
                ],
                [
                  "`/Size`",
                  "trailer 字段",
                  "对象总数；xref 流缺 `/Index` 时也用它算条目数，缺失或非正数时按 2 万条上限试读",
                ],
                [
                  "`/Root`",
                  "trailer 字段",
                  "文档目录对象，页面树从它的 `/Pages` 开始",
                ],
                [
                  "`/Info`",
                  "trailer 字段",
                  "文档信息字典：标题、作者、主题、关键词、创建程序、生成程序、创建时间、修改时间",
                ],
                [
                  "`/Prev`",
                  "trailer 字段",
                  "上一张交叉引用表的偏移，沿链回溯增量更新",
                ],
                [
                  "`/Encrypt`",
                  "trailer 字段",
                  "存在即视为加密，流数据一律不解码",
                ],
              ],
            },
            {
              type: "p",
              text: "一张表里的条目只有三种形态，结构树里按行列出、行标签就是对象号本身：「使用中 · 偏移 … · 世代 …」、「空闲对象 · 世代 …」与「压缩对象 · 位于对象流 … · 序号 …」。也就是说，先看表就知道某个对象是直接躺在文件里还是塞在对象流里，不必逐个对象去试。",
            },
          ],
        },
        {
          id: "pdf-in-tool",
          heading: "在工具里能看到什么",
          blocks: [
            {
              type: "p",
              text: "根节点 `PDF` 只有一层，下面是八个固定位置的节点（有增量更新时交叉引用表会多于一张），顺序由解析流程决定，与文件的物理布局无关：",
            },
            {
              type: "ul",
              items: [
                "Signature：前 16 字节文本加一句「文件头 %PDF」。",
                "交叉引用表 #1（有多张时依次 #2、#3）：描述形如「经典 xref 表 · 偏移 9,048 · 320 条 · 3 个子节」，xref 流则是「xref 流 · 偏移 … · N 条」；第二张起补一句「/Prev 追溯」。",
                "Trailer：描述给 `/Size`、`/Root`、`/Encrypt` 与字段个数；展开后每个字段一个节点，`/Info` 会换成「文档信息 · N 个字段」，再往里是中文字段名（标题、作者、创建时间……），日期串 `D:20240102030405+08'00'` 会折成可读时间。",
                "对象：描述形如「1,204 个间接对象 · 按对象号排序 · 按需展开」；这个计数是交叉引用表里「使用中」的条目数，不是 trailer 的 `/Size`；索引来自签名扫描时补一句「（来自签名扫描）」。",
                "对象节点：标签就是 `12 0 obj`，描述先给值类型（字典 / 数组 / 名字 / 布尔 / 字符串 / 整数 / 浮点数 / 流对象），再给 `/Type`、`/Subtype`；展开后每个键一个节点，值是间接引用时还能继续往里点。",
                "流数据：流对象展开后多出的最后一个子项，标签会写成「流数据 · FlateDecode」「流数据 · 未压缩」「流数据 · image/jpeg」（图片流按 MIME 直出）或「流数据 · 过滤器 … 暂不支持解码」；它只带偏移与长度，内容在节点框里按需预览或看 Hex。",
                "对象流：描述「N 个对象流 · 按需解压列出内部对象」；单个对象流给「N 个内部对象」，已加密、过滤器不支持或超过解码上限时改为一句可读说明。",
                "页面树：描述「共 N 页 · /Root → /Pages → /Kids · 595 × 842 pt · 页面尺寸按 pt 计」；页数取 `/Pages` 的 `Count`，缺失时遍历页面树点数，上限 5000 页。中间层是 Pages（给子项数与 `Count`），叶子是 Page（给 MediaBox、旋转角度、旋转后的尺寸，有 `/Contents` 时补一个引用预览）。",
                "加密与文件尾：没有 `/Encrypt` 时写「未加密（trailer 没有 /Encrypt）」，否则写「已加密（流数据不解码，仅显示原始字节）」并列出加密字典字段；文件尾给出 `%%EOF` 偏移与 `startxref` 值。",
              ],
            },
            {
              type: "p",
              text: "图像 XObject 的字段会补上单位与含义：`/Width` 与 `/Height` 后面加 px，`/BitsPerComponent` 后面加「位」，`/ColorSpace` 折成「RGB 三通道」「灰度」「CMYK 四通道」「索引色」，`/Decode` 全为 1 → 0 时标「反相」，`/Interpolate` 为真时标「启用插值」。",
            },
          ],
        },
        {
          id: "pdf-neighbors",
          heading: "PDF 与 AI、ZIP 的分界",
          blocks: [
            {
              type: "p",
              text: "同一个 `%PDF` 文件头会出现在两种文件上：普通 PDF，以及 Illustrator 9 起默认勾选「创建 PDF 兼容文件」的 `.ai`。本站靠「扩展名 + 内容检测」分流：扩展名是 `.ai` 且内容检测为 PDF 时走 AI 适配器，它在 PDF 公共结构之外多给一个 AI 私有数据节点与一句「是否由 Illustrator 生成」的判断；`.pdf` 仍走 PDF 适配器。把普通 PDF 改名成 `.ai`，只会多出一个写着「未找到 /AIPrivateData 标记」的私有数据节点和一个文档信息节点，PDF 部分照旧可读。",
            },
            {
              type: "p",
              text: "PDF 与 ZIP 只有一层关系：流常用 Flate（zlib / deflate）压缩，对象流也是「压缩后的字节块」，但 PDF 没有 ZIP 的中央目录与条目表，本站不会把 PDF 当压缩包列出条目，也不会把 ZIP 里的文件当 PDF 对象。要看压缩容器本身的结构，请去 ZIP 页。",
            },
          ],
        },
        {
          id: "pdf-limits",
          heading: "本站解析的边界",
          blocks: [
            {
              type: "ul",
              items: [
                "流只解 Flate；`DCTDecode` / `JPXDecode` 的图片流不解码像素，按原始字节直出并标成 JPEG / JP2；其它过滤器只给一句可读说明。",
                "加密文件只展示对象、交叉引用表与加密字典，流一律标为「已加密」，只显示原始字节、不做解码。",
                "上限：对象与交叉引用表项各 2 万条、`/Prev` 链 32 层、对象流解压 2 MB 且内部对象 5000 项、单次流解码 8 MB、页面 5000 页且每层子项 2000、字典字段 200 / 数组项 500 / trailer 字段 40、对象嵌套 32 层。",
                "交叉引用表不可用时按 `N G obj` 正则扫描兜底（最多 2 万个对象 / 1.2 秒），结构树会标「（来自签名扫描）」；对象列表仍按对象号排序，扫描顺序只决定同一对象号取哪个定义（后出现的生效）。",
                "不解释内容流：不还原绘制指令、不抽文字、不建字体表、不做色彩管理。页面预览由渲染组件负责，结构树只给区间与解码参数。",
              ],
            },
          ],
        },
        {
          id: "pdf-related",
          heading: "相关页面",
          blocks: [
            {
              type: "links",
              items: [
                { page: "ai", label: "AI 文件结构：PDF 兼容容器与 Illustrator 私有数据" },
                { page: "zip", label: "ZIP 压缩包结构：中央目录与条目" },
                { page: "signature", label: "文件头（魔数）对照表" },
                { page: "tool", label: "上传 PDF，在结构树里展开对象与页面树" },
              ],
            },
          ],
        },
      ],
    },
    ai: {
      heading: "AI 文件结构：PDF 兼容容器与 Illustrator 私有数据",
      lead: "Illustrator 9 起，`.ai` 默认带「创建 PDF 兼容文件」，文件本身就是一份完整 PDF，Illustrator 的私有数据以 `/AIPrivateData` 嵌在 PDF 对象里；更早的版本（或关掉该选项时）则是 PostScript 文本。同一个扩展名下藏着两种容器，本站按文件头把它们分开读。",
      sections: [
        {
          id: "ai-what",
          heading: "一个扩展名，两种容器",
          blocks: [
            {
              type: "p",
              text: "AI 的容器形态不是猜出来的，而是看文件头：前 1024 字节内出现 `%PDF` 就按 PDF 兼容形态处理，文件前两个字节是 `%!` 就按 PostScript 形态处理，两者都不是则直接报「不是有效的 Illustrator 文件」。空文件单独报「文件为空，无法解析 AI 结构」，不会给出半截结构。",
            },
            {
              type: "p",
              text: "PDF 兼容形态里，真正的 AI 数据（Illustrator 内部的 PGF 结构，图层、画板、渐变网格都在里面）以 `/AIPrivateData` 标记流的形式存在；PDF 那一半负责让没有 Illustrator 的软件也能打开、能打印。所以这类文件既是 PDF 又是 AI，两种读法都对，只是站的位置不同。",
            },
            {
              type: "p",
              text: "PostScript 形态则是一份带 DSC 注释的 PostScript 程序：开头的连续注释行描述创建程序、画布范围与页数，`%%Page:` 标记分隔页面，之后是真正的绘图指令。它没有 PDF 的对象与交叉引用表，结构要按文本块的顺序读。",
            },
          ],
        },
        {
          id: "ai-header",
          heading: "文件头与容器判定",
          blocks: [
            {
              type: "table",
              columns: ["判定条件", "位置", "结果"],
              rows: [
                ["`%PDF` 出现在文件开头", "前 1024 字节窗口内", "PDF 兼容形态：根节点描述「PDF 兼容 · 文件头 · 共 N 页」"],
                ["首两字节为 `%!`", "偏移 0", "PostScript 形态，通常以 `%!PS-Adobe-` 起头"],
                ["两者都不是", "`%PDF` 不在前 1024 字节内，且首两字节不是 `%!`", "报「不是有效的 Illustrator 文件（文件头既不是 %PDF 也不是 PostScript）」"],
              ],
            },
            {
              type: "p",
              text: "两种形态的根节点标签都是 `AI`，但描述完全不同：PDF 兼容版是「PDF 兼容 · %PDF-1.5 · 共 3 页 · AI 私有数据与 PDF 结构按需展开」，PostScript 版是「PostScript 版 · 创建程序 · 2 页 · DSC 注释与 PostScript 数据按需展开」。看这一句就能知道手上是哪种文件，不必先去 Hex 里翻。",
            },
          ],
        },
        {
          id: "ai-private",
          heading: "PDF 兼容形态：私有数据与文档信息",
          blocks: [
            {
              type: "p",
              text: "AI 私有数据只做定位与说明，不做解码：PGF 是未公开的私有结构，硬解只会给出错的层级。解析器在文件前 4 MB 内检索 `/AIPrivateData` 与 `Adobe Illustrator` 两种标记，最多记 50 处。",
            },
            {
              type: "table",
              columns: ["字段 / 标记", "范围", "在结构树里的表现"],
              rows: [
                [
                  "`/AIPrivateData`",
                  "文件前 4 MB，最多 50 处",
                  "「已定位 N 处 /AIPrivateData 标记（首个偏移 …）」；达到上限时写「已定位至少 N 处」；只扫了前 4 MB 时补一句检索范围",
                ],
                [
                  "无标记",
                  "同上",
                  "「未找到 /AIPrivateData 标记 · 可能是未勾选「创建 PDF 兼容文件」的旧版本，或由其他程序转出的 PDF」",
                ],
                [
                  "`/Creator`、`/Producer`",
                  "trailer 的 `/Info`",
                  "原样给出两个字符串；含 Illustrator 时补「确认由 Illustrator 生成」，否则补「未在 /Creator 与 /Producer 里发现 Illustrator」",
                ],
                [
                  "PDF 公共结构",
                  "整份文件",
                  "交叉引用表、Trailer、对象、对象流、页面树、加密、文件尾，全部复用 PDF 适配器；PDF 自己的 Signature 节点被跳过，避免重复",
                ],
              ],
            },
            {
              type: "p",
              text: "签名节点取文件头第一行就停，因为 PDF 的第二行常是二进制标记，整段解码会带出不可读字符。文档信息节点的子项与 PDF 页的 `/Info` 完全一致：标题、作者、主题、关键词、创建程序、生成程序、创建与修改时间。",
            },
          ],
        },
        {
          id: "ai-dsc",
          heading: "PostScript 形态：DSC 注释与页面标记",
          blocks: [
            {
              type: "p",
              text: "DSC 注释是从文件开头连续以 `%` 起始的行，遇到 `%%EndComments` 或第一条非注释行就停；每条注释是一个节点，标签取冒号前的关键字（最长 40 字符，首行 `%!` 记为「文件头」），描述是该行文本（连续空白折成一个空格，超过 200 字符截断）。值能拆的会拆成字段，拆不出来的只给一个「值」字段，不做猜测。",
            },
            {
              type: "table",
              columns: ["注释关键字", "拆出来的字段", "附加说明"],
              rows: [
                [
                  "`%%BoundingBox`、`%%HiResBoundingBox`、`%%PageBoundingBox`、`%%EPSBoundingBox` 等",
                  "左、下、右、上四个数值字段",
                  "补一句「宽 × 高 pt」，由第 3、4 个值减第 1、2 个值得出",
                ],
                [
                  "`%%CreationDate`",
                  "创建日期",
                  "按 DSC 日期格式折成时间戳；不是标准写法时只留原串",
                ],
                [
                  "`%%DocumentFonts`、`%%DocumentNeededFonts`、`%%DocumentSuppliedFonts` 等",
                  "字体 1 … 字体 N",
                  "按逗号或空白切分，末尾补「N 项」",
                ],
                ["`%%DocumentProcSets`", "ProcSet 1 … ProcSet N", "成对切分（名称 + 版本）；项数为奇数时按单项处理"],
                ["其它关键字", "值", "只有一段文本，不额外解释；没有冒号、值为空或写成 `(atend)` / `(null)` 时不给字段"],
              ],
            },
            {
              type: "p",
              text: "三个扫描窗口都有上限：DSC 头注释只读前 256 KB、最多 200 条；`%%Page:` 标记只在前 4 MB 内找、最多 500 个；`%%EOF` 只看文件尾 2048 字节。任一处触顶都会在描述里标出来（「超过 200 条，已截断」「仅扫描文件前 4 MB，可能有遗漏」「未找到 %%EOF（文件可能被截断）」），而不是静默截短。",
            },
          ],
        },
        {
          id: "ai-in-tool",
          heading: "在工具里能看到什么",
          blocks: [
            {
              type: "ul",
              items: [
                "PDF 兼容形态的根下一层是：Signature → AI 私有数据 → 文档信息 → 交叉引用表 #1 → Trailer → 对象 → 对象流 → 页面树 → 加密 → 文件尾。前三个是 AI 专属，后面是 PDF 的公共节点。",
                "PostScript 形态的根下一层是：Signature → DSC 注释 → 页面标记 → PostScript 数据 → 文件尾。",
                "Signature 只给前 16 字节与一句形态说明；PostScript 版的数据节点名为「PostScript 数据」，描述「PostScript 指令（按需预览 / Hex）」，可以直接当文本预览，也可以看 Hex。",
                "页面标记节点描述「N 个 %%Page 标记 · 按文档顺序排列」，展开后有 Page 1、Page 2……，描述是该行的 `%%Page:` 原文。",
                "文档信息节点展开后是中文命名的 `/Info` 字段；AI 私有数据是单个叶子节点，只给偏移与一句「内容不公开，暂不解码」。",
              ],
            },
          ],
        },
        {
          id: "ai-neighbors",
          heading: "AI、PDF 与 EPS 的差别",
          blocks: [
            {
              type: "table",
              columns: ["格式", "容器", "本站怎么分流"],
              rows: [
                [
                  "AI（PDF 兼容）",
                  "完整 PDF 加私有标记流",
                  "扩展名 `.ai` 且内容检测为 PDF：AI 适配器接管，多给私有数据与文档信息节点",
                ],
                [
                  "AI（PostScript）",
                  "带 DSC 注释的 PostScript",
                  "扩展名 `.ai` 且文件头为 `%!`：同一适配器的 PostScript 分支",
                ],
                [
                  { text: "PDF", page: "pdf" },
                  "PDF 对象数据库",
                  "扩展名 `.pdf` 或内容检测为 PDF：PDF 适配器，没有 AI 私有数据节点",
                ],
                [
                  "EPS",
                  "带 DSC 注释的 PostScript",
                  "`.eps` 不在 AI 适配器的扩展名里，拿不到 DSC 注释层级：内容检测为文本时按纯文本逐行读，否则只给字节区间",
                ],
              ],
            },
            {
              type: "p",
              text: "换句话说，AI 与 PDF 的关系是「同一个容器里各放一半」：结构树能读的那一半是 PDF，读不了的那一半（PGF）只给位置。而 AI 与 EPS 的关系是「同一种文本容器、不同的扩展名」——文件名决定用哪套流程，所以同一个 PostScript 文件换个扩展名，看到的层级会完全不同。",
            },
          ],
        },
        {
          id: "ai-limits",
          heading: "本站解析的边界",
          blocks: [
            {
              type: "ul",
              items: [
                "PGF 私有数据只定位、不解码，也不尝试推断图层、画板或渐变网格。",
                "标记检索只在前 4 MB 内进行，最多记 50 处；超出范围或触顶时描述里会写明。",
                "DSC 注释 200 条 / 256 KB、`%%Page:` 标记 500 个 / 4 MB、`%%EOF` 2048 字节，全是扫描上限而非规范上限。",
                "不解释 PostScript 绘图算子，不做字体替换与页面还原；PostScript 数据只有文本预览与 Hex 两种看法。",
                "AI 的按页预览只在 PDF 兼容形态下提供；PostScript 版没有渲染组件，只给结构与字节。",
              ],
            },
          ],
        },
        {
          id: "ai-related",
          heading: "相关页面",
          blocks: [
            {
              type: "links",
              items: [
                { page: "pdf", label: "PDF 文件结构：对象、交叉引用表与 trailer" },
                { page: "cdr", label: "CDR 文件结构：RIFF 容器与记录块" },
                { page: "signature", label: "文件头（魔数）对照表" },
                { page: "tool", label: "上传 AI，在结构树里分开看私有数据与 PDF 结构" },
              ],
            },
          ],
        },
      ],
    },
    cdr: {
      heading: "CDR 文件结构：RIFF 容器、表单类型与记录块",
      lead: "CorelDRAW 3.0 到 X5 的 `.cdr` 是一个 RIFF 容器：`RIFF` 之后是 4 字节小端长度与 4 字节表单类型，偏移 12 起才是记录块。每个记录块自带 4 字节标识与 4 字节长度，`LIST` 记录还能再套一层子记录——整份文档就是这样一层层套起来的。",
      sections: [
        {
          id: "cdr-what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "RIFF 的规则非常简单：先 4 字节签名 `RIFF`，再 4 字节小端数据长度，然后 4 字节表单类型；从偏移 12 开始，文件就是一串记录块，每块「4 字节标识 + 4 字节小端长度 + 数据」。`LIST` 与 `RIFF` 类型的数据开头还要多 4 字节列表类型，后面才是子记录。于是 `LIST` 里套 `LIST page`、`LIST layr`、`LIST obj ` 甚至 `LIST grp `，层级由列表类型本身表达。",
            },
            {
              type: "p",
              text: "版本号有两种写法：CorelDRAW 15 及更早用 `vrsn`，内容 2 字节，值是「主版本 × 100 + 次版本」；16 起换成 16 字节的 `fver`，倒数第 2 字节是主版本、倒数第 3 字节是次版本。X6 及以后的 `.cdr` 改成了 ZIP 容器（内嵌 content/root.dat），内容检测会先认成压缩包，因此不走这条 RIFF 路径。",
            },
          ],
        },
        {
          id: "cdr-header",
          heading: "文件头与版本块",
          blocks: [
            {
              type: "table",
              columns: ["字段", "偏移", "长度", "含义"],
              rows: [
                ["Signature", "0", "4 B", "`RIFF`，不符即报「缺少 RIFF 文件头」"],
                [
                  "Declared length",
                  "4",
                  "4 B（小端）",
                  "声明的数据长度，含头共加 8；与文件实际大小不一致时，描述里补一句「文件实际 N B」",
                ],
                [
                  "Form type",
                  "8",
                  "4 B",
                  "必须以 `CDR` / `cdr` / `CDT` 开头，否则报「RIFF 表单类型 … 不是 CDR」",
                ],
                ["Version block tag", "12", "4 B", "`vrsn` 或 `fver`，两者都没有时退回表单类型推算版本"],
                ["`vrsn` 值", "20", "2 B（小端）", "主版本 × 100 + 次版本"],
                [
                  "`fver` 值",
                  "20",
                  "16 B",
                  "倒数第 3 字节次版本、倒数第 2 字节主版本",
                ],
              ],
            },
            {
              type: "p",
              text: "表单类型第四字节是版本字符，换算规则与 libcdr 一致：空格按 3.0 处理，`1`–`9` 直接乘 100（`CDR9` 即 9.0），`A` 起按 10 递增（`CDRA` 是 10.0、`CDRE` 是 14.0 即 X4）。另有几个特例单独认：`CDR ` 是 3.0（用空格占位），`cdr8` 是 8.0 的双向文本版本，`CDT ` 是 4.4 模板。表单类型必须以 `CDR` / `cdr` / `CDT` 开头才会进入后续解析，所以 `CDST` / `DESC`（通用模板与 12.5 模板）在容器判定这一步就被拒绝。13 起按 X 系列与年份命名，版本号仍是「主版本 × 100 + 次版本」。",
            },
          ],
        },
        {
          id: "cdr-records",
          heading: "记录块与列表类型",
          blocks: [
            {
              type: "p",
              text: "记录块的四字符标识决定含义。记录长度只按块头的 4 字节小端值算，不额外套用 RIFF 的偶数对齐；两个记录之间若出现 0 字节，扫描时统一跳过（最多 4096 字节）。本站按 libcdr 的标识表给出中文说明，未列出的标识按原样显示，不做推断：",
            },
            {
              type: "table",
              columns: ["标识", "本站给出的含义"],
              rows: [
                ["`vrsn` / `fver`", "版本 / 版本（16 字节）"],
                ["`doc ` / `page` / `layr`", "文档 / 页面 / 图层"],
                ["`obj ` / `grp ` / `lnkg` / `vect` / `clpt`", "对象 / 图层组 / 链接组 / 矢量图形 / 裁剪路径"],
                ["`stlt` / `styd` / `txsm` / `udta`", "文本样式 / 样式定义 / 文本内容 / 用户数据"],
                ["`font` / `fill` / `fild` / `outl` / `arrw`", "字体 / 填充 / 填充定义 / 轮廓 / 箭头"],
                ["`bmp ` `bmpt` `bmpx` / `bmpf` / `ftil` / `iccd` `iccp`", "位图 / 位图字段 / 填充平铺 / ICC 色彩配置"],
                ["`bbox` / `flgs` / `mcfg` / `uidr` / `vpat` / `sytr` / `summ`", "边界框 / 标志 / 配置 / 唯一标识 / 矢量图案 / 符号定义 / 摘要"],
                ["`ppdt` / `cmpr` / `ole2` `olel`", "封套点 / 压缩列表 / 嵌入对象（OLE）"],
              ],
            },
            {
              type: "p",
              text: "`LIST` 记录的标签会拼成「LIST + 列表类型」，例如 `LIST page`（罕见的 `RIFF` 记录走同一条路径，标签形如 `RIFF …`）；描述给三项：列表类型原文、对应的中文含义、字节数，长度越界时再加一句「长度越界（已截断）」。列表类型是 `cmpr` 时改走解压路径，嵌套超过 24 层时不再展开并标截断。",
            },
          ],
        },
        {
          id: "cdr-payloads",
          heading: "三种带字段的记录：`ppdt`、`font`、`cmpr`",
          blocks: [
            {
              type: "p",
              text: "绝大多数记录只给偏移与长度，内容由节点框按需读 Hex；只有三种记录会被拆成字段。`ppdt` 是封套点（不是页面尺寸）：开头 2 字节点数，随后 4 字节跳过，接着每个点两个有符号坐标，最后是一串 u32 结点。坐标按英寸存，16 位精度除以 1000、32 位精度除以 254000；版本 6.0 起坐标用 4 字节。",
            },
            {
              type: "table",
              columns: ["记录", "字段", "说明"],
              rows: [
                ["`ppdt`", "点 0 X / 点 0 Y … 点 N X / 点 N Y", "最多展开 8 个点，超出写「仅显示前 8 个」"],
                ["`ppdt`", "结点 0 … 结点 N", "u32，最多 8 个"],
                ["`font`", "字体 ID", "u16"],
                ["`font`", "字符集编码", "u16，CorelDRAW 5 起才有，显示成 `0x…`"],
                [
                  "`font`",
                  "名称",
                  "CorelDRAW 12 起是 UTF-16LE，之前是单字节编码，遇 0 结束；编码字段后会跳 14 字节固定间隔",
                ],
              ],
            },
            {
              type: "p",
              text: "`cmpr` 是压缩列表，按 libcdr 的 `CDRParser` 处理：列表内容开头 28 字节依次是 `cmpr` 列表类型、4 字节压缩长度、12 字节保留、`CPng`、版本 1（u16）与类型 4（u16）；紧跟第一条 zlib 流，解压得到压缩后的记录块。列表剩余字节是第二条 zlib 流，解压后是一张 u32 块长度表。压缩记录里的长度字段其实是这张表的下标，实际长度取表项，下标越界时退回原值并夹到剩余字节。",
            },
            {
              type: "ul",
              items: [
                "解压在节点框里按需进行，结构树只保留压缩后的字节区间与一个标记，解压后另起一棵「CDR 压缩列表」树。",
                "解压后的记录偏移沿用「节点数据起点 + 解压内容相对偏移」的参照地址，它不是真实文件位置。",
                "输入上限 8 MB、记录流输出 4 MB、块长度表 1 MB、一次请求总量 4 MB、表项上限 10 万；任一越界都降级为可读说明。",
              ],
            },
          ],
        },
        {
          id: "cdr-in-tool",
          heading: "在工具里能看到什么",
          blocks: [
            {
              type: "ul",
              items: [
                "根节点标签 `CDR`，描述形如「CorelDRAW X4（14.0）· 148 个顶层记录块 · 按需展开」；扫描没走完时补「（未扫描完）」。",
                "第一个子节点是 `File Header`，展开是 Signature、声明长度、表单类型三个字段；表单类型的值形如「CDR9 · CorelDRAW 9.0」。",
                "顶层记录按文件顺序排列，标签就是标识本身（`doc `、`page`、`bmp `、`fill`……），描述是「中文含义 · 字节数」，例如「页面 · 1,204 B」；长度越界时改写「声明 N B，已截断」。",
                "`vrsn` / `fver` 节点的描述给版本名与算式，例如「vrsn · 主版本 12 × 100 + 次版本 0 = 1200」。",
                "`font` 展开是「字体 ID / 字符集编码 / 名称」，描述形如「字体 · ID 12 · 「Arial」 · 0x0000」。",
                "`cmpr` 是数据节点，描述「压缩列表 · zlib（CPng）· 压缩 82,000 B · 节点框可解压查看记录」；头不符或长度越界时改成对应的可读说明并标截断。",
                "遇到不可读标识、长度越界、条数或时间超限时，末尾补一个「剩余记录」节点，描述「记录无法继续解析或超过扫描上限（已截断）」。",
              ],
            },
          ],
        },
        {
          id: "cdr-neighbors",
          heading: "与其它 RIFF 子类型、以及 ZIP 版 CDR 的差别",
          blocks: [
            {
              type: "p",
              text: "`RIFF` 只是外框，真正认领 CDR 的是偏移 8 那 4 个字节。所以同一个 RIFF 家族里的音频与视频容器不会误入：表单类型对不上就报「RIFF 表单类型 … 不是 CDR，仅支持 RIFF 容器的 CorelDRAW 文件」，结构树不会给出来。",
            },
            {
              type: "table",
              columns: ["情况", "本站的处理"],
              rows: [
                ["`RIFF` + `CDR9` / `CDRA` / `CDRE` 等", "按记录块惰性展开，文件头先给表单类型与版本"],
                ["`RIFF` + 其它表单类型", "报明确错误，结构树为空"],
                ["ZIP 容器（X6 及以后）", "内容检测为 ZIP，按压缩包列出条目，不解析 content/root.dat"],
                ["扩展名 `.cdr` 而内容是 PDF、PNG 等", "内容检测优先，按真实格式解析，不按 CDR 硬解"],
              ],
            },
            {
              type: "p",
              text: "这也解释了为什么同一份「CorelDRAW 文件」在不同版本上结构完全不同：RIFF 版能一层层点开记录，ZIP 版只能看到条目列表。判断依据是文件头，不是扩展名。",
            },
          ],
        },
        {
          id: "cdr-limits",
          heading: "本站解析的边界",
          blocks: [
            {
              type: "ul",
              items: [
                "不解码矢量绘图指令：曲线、填充规则、专色与分色都不还原，记录只给偏移、长度与 Hex。",
                "不解码位图记录里的像素，`bmp ` / `bmpt` / `bmpx` 都是数据节点。",
                "`txsm` 文本帧随版本变化（libcdr 分 5 / 6 / 16 三套解析），本站保留 Hex，不做猜测。",
                "记录扫描上限：单层 2000 条、嵌套 24 层、记录间的 0 填充最多跳过 4096 字节；触顶即标截断并给出「剩余记录」节点。",
                "`cmpr` 解压失败、长度越界或超过上限时降级为说明节点，不抛异常，也不会越界读取。",
              ],
            },
          ],
        },
        {
          id: "cdr-related",
          heading: "相关页面",
          blocks: [
            {
              type: "links",
              items: [
                { page: "tool", label: "上传 CDR，在结构树里展开记录块与压缩列表" },
                { page: "ai", label: "AI 文件结构：PDF 兼容容器与 Illustrator 私有数据" },
                { page: "signature", label: "文件头（魔数）对照表" },
                { page: "faq", label: "常见问题与使用说明" },
              ],
            },
          ],
        },
      ],
    },
  },
  en: {
    pdf: {
      heading: "PDF file structure: objects, cross-reference table and trailer",
      lead: "A PDF is not a stack of page images but an object database with an index: indirect objects follow the header, and a cross-reference table near the end of the file, pointed to by `startxref`, records the offset of every object. Read those three layers and the page tree, images, fonts and metadata all become locatable.",
      sections: [
        {
          id: "pdf-what",
          heading: "What this format is",
          blocks: [
            {
              type: "p",
              text: "The file opens with a version line, `%PDF-1.x` (the specification allows it anywhere in the first 1024 bytes, so a few leading bytes may precede it). After that come indirect objects written as `N G obj … endobj`: an object number plus a generation number, whose body may be a dictionary, an array, a name, a number, a string, or a dictionary followed by a stream. Near the end sits `startxref`, which gives the offset of a cross-reference table. The table is split into subsections, each starting with a first object number and a count, followed by one line per object: offset, generation, and a state character where `n` means in use and `f` means free. Each entry is 20 bytes wide in the specification, but this site reads the three fields as whitespace-separated tokens, so malformed tables with the wrong width still parse.",
            },
            {
              type: "p",
              text: "Incremental updates and object streams turn that index into several layers. A modified PDF keeps its older tables and links them with the trailer key `/Prev`; from PDF 1.5 on, objects may also live compressed inside an `/Type /ObjStm` object stream, in which case the cross-reference entry records the object stream number and an index instead of a file offset. This site walks every table along the `/Prev` chain (32 sections at most, stopping on a cycle) and pulls compressed objects out of their object stream when they are expanded.",
            },
            {
              type: "ul",
              items: [
                "Objects describe themselves: after `12 0 obj` the first byte gives the type — `/` a name, `[` an array, `<<` a dictionary, `(` a literal string, `<` a hexadecimal string.",
                "The cross-reference table stores offsets and generations only, never object bodies; an out-of-range row is still readable, but expanding that one object fails with a note.",
                "A stream's extent starts from `/Length`: the declared length is trusted only when `endstream` really appears within the 16 bytes after it; otherwise the parser searches forward from the stream start for `endstream`, trims trailing line breaks, and falls back to the end of the file.",
              ],
            },
          ],
        },
        {
          id: "pdf-header",
          heading: "Header, `startxref` and trailer fields",
          blocks: [
            {
              type: "p",
              text: "These are the positions the parser actually reads. `startxref` is searched only in the last 4096 bytes of the file, because the specification puts it right before `%%EOF`; when it is missing, the structure index is incomplete and the parser switches to its fallback path.",
            },
            {
              type: "table",
              columns: ["Structure", "Position / length", "How this site reads it"],
              rows: [
                [
                  "Header `%PDF-`",
                  "Signature matched within the first 1024 bytes; the node text is the first 16 bytes",
                  "Without a leading `%PDF-` in those first 16 bytes it is marked \"incomplete header signature\" (leading junk before the header lands here)",
                ],
                [
                  "`startxref`",
                  "Last 4096 bytes of the file",
                  "The integer after it is the offset of the first cross-reference table; out of range or absent means an object signature scan",
                ],
                [
                  "Classic xref table",
                  "`xref` + subsection headers + one line per entry",
                  "Each row gives offset, generation and `n` or `f`; `f` becomes a free object",
                ],
                [
                  "xref stream",
                  "A stream object parsed whenever the `startxref` target is not the `xref` keyword (per the specification, a stream with `/Type /XRef`)",
                  "Records are sliced by the three `/W` widths, `/Index` gives the subsections; type 0 is free, type 1 an offset, type 2 an object stream number and index",
                ],
                [
                  "`/Size`",
                  "Trailer field",
                  "Total object count; also used as the entry count when an xref stream has no `/Index`, and when `/Size` is missing or not positive the reader tries up to the 20,000-entry cap",
                ],
                [
                  "`/Root`",
                  "Trailer field",
                  "The document catalog; the page tree starts at its `/Pages`",
                ],
                [
                  "`/Info`",
                  "Trailer field",
                  "Document information dictionary: title, author, subject, keywords, creator, producer, creation and modification dates",
                ],
                [
                  "`/Prev`",
                  "Trailer field",
                  "Offset of the previous cross-reference table, used to trace incremental updates",
                ],
                [
                  "`/Encrypt`",
                  "Trailer field",
                  "Its presence marks the file as encrypted; stream data is then never decoded",
                ],
              ],
            },
            {
              type: "p",
              text: "Entries come in exactly three shapes, listed one row per object under the table node, with the object number as the row label: \"in use · offset … · generation …\", \"free object · generation …\", and \"compressed object · in object stream … · index …\". So the table alone tells you whether an object sits directly in the file or inside an object stream, without probing objects one by one.",
            },
          ],
        },
        {
          id: "pdf-in-tool",
          heading: "What you see in the tool",
          blocks: [
            {
              type: "p",
              text: "The `PDF` root has a single level with eight fixed slots for children (a file with incremental updates has more than one cross-reference table), ordered by parsing sequence rather than by physical layout:",
            },
            {
              type: "ul",
              items: [
                "Signature: the first 16 bytes plus \"header %PDF\".",
                "Cross-reference table #1 (then #2, #3 with incremental updates): something like \"classic xref table · offset 9,048 · 320 entries · 3 subsections\", or \"xref stream · offset … · N entries\"; later tables add a \"/Prev trace\" note.",
                "Trailer: shows `/Size`, `/Root`, `/Encrypt` and the field count. Expanding it yields one node per field; `/Info` becomes \"document information · N fields\" and expands into localised names (title, author, creation date …), with date strings such as `D:20240102030405+08'00'` rendered as readable timestamps.",
                "Objects: \"1,204 indirect objects · sorted by object number · expand on demand\"; that count is the number of in-use cross-reference entries, not the trailer's `/Size`. \"(from signature scan)\" is appended when the index came from the fallback scanner.",
                "Object nodes: the label is `12 0 obj` and the description gives the value kind (dictionary, array, name, boolean, string, integer, real, stream object) plus `/Type` and `/Subtype`; children are one node per key, and indirect references can be expanded further.",
                "Stream data: the extra last child of a stream object, labelled \"stream data · FlateDecode\", \"stream data · uncompressed\", \"stream data · image/jpeg\" (image streams are passed through under their MIME type) or \"stream data · filter … cannot be decoded yet\". It carries an offset and a length only; the bytes are previewed or hex-dumped from the node panel on demand.",
                "Object streams: \"N object streams · decompress on demand to list inner objects\"; a single object stream shows \"N inner objects\", or a readable note when it is encrypted, uses an unsupported filter, or exceeds the decode limit.",
                "Page tree: \"N pages in total · /Root → /Pages → /Kids · 595 × 842 pt · page size is measured in pt\". The page count comes from `Count` in `/Pages`, or from walking the page tree when that key is missing, capped at 5,000 pages. Intermediate nodes are Pages (child count and `Count`), leaves are Page (MediaBox, rotation, the rotated size, and a reference preview when `/Contents` exists).",
                "Encryption and end of file: without `/Encrypt` the node says \"not encrypted (trailer has no /Encrypt)\"; otherwise it says \"encrypted (stream data is not decoded; raw bytes are shown)\" and lists the encryption dictionary fields. The end-of-file node gives the `%%EOF` offset and the `startxref` value.",
              ],
            },
            {
              type: "p",
              text: "Fields of image XObjects get units and meanings appended: px after `/Width` and `/Height`, \"bit\" after `/BitsPerComponent`, `/ColorSpace` resolved to RGB three channels, grayscale, CMYK four channels or indexed colour, `/Decode` mapped 1 → 0 flagged as inverted, and `/Interpolate` true flagged as interpolation enabled.",
            },
          ],
        },
        {
          id: "pdf-neighbors",
          heading: "Where PDF ends and AI or ZIP begins",
          blocks: [
            {
              type: "p",
              text: "The same `%PDF` header appears on two kinds of file: ordinary PDFs, and `.ai` files saved by Illustrator 9 or later with \"Create PDF Compatible File\" enabled. Routing uses extension plus content detection: when the extension is `.ai` and the detected type is PDF, the AI adapter takes over and adds an AI private-data node plus a yes/no statement about whether Illustrator produced the file; `.pdf` keeps going to the PDF adapter. Renaming an ordinary PDF to `.ai` merely adds a private-data node saying \"no /AIPrivateData marker found\" plus a document info node — the PDF half still reads normally.",
            },
            {
              type: "p",
              text: "PDF and ZIP share exactly one thing: streams are usually compressed with Flate (zlib / deflate), and object streams are compressed byte blocks as well. But a PDF has no central directory and no entry table, so this site never lists a PDF as an archive, and never treats files inside a ZIP as PDF objects. To look at the archive structure itself, see the ZIP page.",
            },
          ],
        },
        {
          id: "pdf-limits",
          heading: "Limits of what this site parses",
          blocks: [
            {
              type: "ul",
              items: [
                "Only Flate is decoded. `DCTDecode` and `JPXDecode` image streams are passed through as raw bytes tagged JPEG or JP2; every other filter yields a readable note.",
                "Encrypted files expose objects, the cross-reference table and the encryption dictionary only; streams are marked encrypted and show raw bytes without any decoding.",
                "Caps: 20,000 objects and 20,000 cross-reference rows, 32 `/Prev` sections, 2 MB object-stream decode with 5,000 inner objects, 8 MB per stream decode, 5,000 pages with 2,000 kids per node, 200 dictionary fields / 500 array items / 40 trailer fields, and 32 levels of object nesting.",
                "When no cross-reference table is usable, a `N G obj` regular-expression scan takes over (at most 20,000 objects in 1.2 s). The tree then says \"(from signature scan)\", but the object list is still sorted by object number: scan order only decides which definition wins for a repeated object number (the later one).",
                "Content streams are not interpreted: no drawing operators are replayed, no text is extracted, no font tables or colour management are built. Page preview belongs to the rendering component; the structure tree only reports extents and decode parameters.",
              ],
            },
          ],
        },
        {
          id: "pdf-related",
          heading: "Related pages",
          blocks: [
            {
              type: "links",
              items: [
                { page: "ai", label: "AI structure: PDF-compatible container and Illustrator private data" },
                { page: "zip", label: "ZIP structure: central directory and entries" },
                { page: "signature", label: "File header (magic number) reference" },
                { page: "tool", label: "Upload a PDF and expand objects and the page tree" },
              ],
            },
          ],
        },
      ],
    },
    ai: {
      heading: "AI file structure: PDF-compatible container and Illustrator private data",
      lead: "Since Illustrator 9, `.ai` files are saved with \"Create PDF Compatible File\" enabled, which makes the file a complete PDF with Illustrator's private data embedded in PDF objects behind an `/AIPrivateData` marker. Older files, or files saved with that option off, are PostScript text. One extension hides two containers, and this site separates them by the file header.",
      sections: [
        {
          id: "ai-what",
          heading: "Two containers under one extension",
          blocks: [
            {
              type: "p",
              text: "The container is not guessed, it is read from the header. A `%PDF` marker within the first 1024 bytes means the PDF-compatible form; `%!` in the first two bytes means the PostScript form; anything else raises \"not a valid Illustrator file\". Empty files get their own message, \"file is empty; AI structure cannot be parsed\", instead of a half-built tree.",
            },
            {
              type: "p",
              text: "In the PDF-compatible form, the actual Illustrator data — the internal PGF structure that holds layers, artboards and gradient meshes — lives in streams marked `/AIPrivateData`, while the PDF half is what lets other software open and print the file. Such a file is therefore both a PDF and an AI document, and both readings are correct; they just examine different parts.",
            },
            {
              type: "p",
              text: "The PostScript form is a PostScript program with DSC comments: a run of comment lines at the top describes creator, bounding box and page count, `%%Page:` markers separate pages, and the drawing operators follow. There are no objects and no cross-reference table, so the structure has to be read as an ordered sequence of text blocks.",
            },
          ],
        },
        {
          id: "ai-header",
          heading: "Header and container detection",
          blocks: [
            {
              type: "table",
              columns: ["Condition", "Position", "Result"],
              rows: [
                ["`%PDF` present", "Within the first 1024 bytes", "PDF-compatible form: root reads \"PDF-compatible · header · N pages in total\""],
                ["First two bytes are `%!`", "Offset 0", "PostScript form, usually starting with `%!PS-Adobe-`"],
                ["Neither", "`%PDF` absent from the first 1024 bytes and the first two bytes not `%!`", "\"Not a valid Illustrator file (header is neither %PDF nor PostScript)\""],
              ],
            },
            {
              type: "p",
              text: "Both forms label their root node `AI`, but the descriptions differ completely: the PDF-compatible one reads \"PDF-compatible · %PDF-1.5 · 3 pages in total · AI private data and PDF structure expand on demand\", the PostScript one reads \"PostScript version · creator · 2 pages · DSC comments and PostScript data expand on demand\". That single line tells you which kind of file you are holding, without opening the hex view.",
            },
          ],
        },
        {
          id: "ai-private",
          heading: "PDF-compatible form: private data and document info",
          blocks: [
            {
              type: "p",
              text: "AI private data is located and described, never decoded: PGF is an undocumented private structure, and guessing at it would produce a wrong hierarchy. The parser searches the first 4 MB for the `/AIPrivateData` and `Adobe Illustrator` markers and records at most 50 hits.",
            },
            {
              type: "table",
              columns: ["Field / marker", "Scope", "Appearance in the tree"],
              rows: [
                [
                  "`/AIPrivateData`",
                  "First 4 MB, at most 50 hits",
                  "\"N /AIPrivateData markers, first at offset …\", or \"At least N …\" once the cap is reached; a note states the search scope when only the first 4 MB was scanned",
                ],
                [
                  "No marker",
                  "Same window",
                  "\"No /AIPrivateData marker found · possibly an older version saved without Create PDF Compatible File, or a PDF written by another program\"",
                ],
                [
                  "`/Creator`, `/Producer`",
                  "Trailer `/Info`",
                  "Both strings are shown verbatim; containing Illustrator adds \"produced by Illustrator\", otherwise \"no Illustrator in /Creator or /Producer\"",
                ],
                [
                  "Shared PDF structure",
                  "Whole file",
                  "Cross-reference tables, trailer, objects, object streams, page tree, encryption and end of file all reuse the PDF adapter; PDF's own signature node is skipped to avoid duplication",
                ],
              ],
            },
            {
              type: "p",
              text: "The signature node stops at the first line, because the second line of a PDF is usually a binary marker that decodes into unreadable characters. The document information node has exactly the same children as `/Info` on the PDF page: title, author, subject, keywords, creator, producer, and creation and modification dates.",
            },
          ],
        },
        {
          id: "ai-dsc",
          heading: "PostScript form: DSC comments and page marks",
          blocks: [
            {
              type: "p",
              text: "DSC comments are the consecutive `%`-prefixed lines at the start of the file; scanning stops at `%%EndComments` or at the first non-comment line. Each comment becomes a node labelled with the keyword before the colon (up to 40 characters; the opening `%!` line is labelled \"Header\") and described by the line text (whitespace collapsed, cut at 200 characters). Values that can be split become fields; anything else yields a single value field instead of a guess.",
            },
            {
              type: "table",
              columns: ["Comment keyword", "Fields produced", "Extra note"],
              rows: [
                [
                  "`%%BoundingBox`, `%%HiResBoundingBox`, `%%PageBoundingBox`, `%%EPSBoundingBox` and friends",
                  "Left, Bottom, Right, Top",
                  "A \"W × H pt\" note computed from the third and fourth values minus the first and second",
                ],
                [
                  "`%%CreationDate`",
                  "Creation date",
                  "Folded into a timestamp when the DSC date layout matches; otherwise the raw string is kept",
                ],
                [
                  "`%%DocumentFonts`, `%%DocumentNeededFonts`, `%%DocumentSuppliedFonts` and friends",
                  "Font 1 … Font N",
                  "Split on commas or whitespace, with an \"N items\" note",
                ],
                ["`%%DocumentProcSets`", "ProcSet 1 … ProcSet N", "Split into name-and-version pairs; an odd token count keeps single items"],
                ["Any other keyword", "Value", "One text field, no extra interpretation; no field at all when there is no colon, the value is empty, or it reads `(atend)` / `(null)`"],
              ],
            },
            {
              type: "p",
              text: "All three scan windows are capped: DSC comments read the first 256 KB and at most 200 lines, `%%Page:` markers search the first 4 MB and stop at 500, and `%%EOF` is looked for in the last 2048 bytes. Hitting any cap is stated in the description (\"more than 200 comments, truncated\", \"only the first 4 MB was scanned; entries may be missing\", \"%%EOF not found (file may be truncated)\") rather than silently shortening the tree.",
            },
          ],
        },
        {
          id: "ai-in-tool",
          heading: "What you see in the tool",
          blocks: [
            {
              type: "ul",
              items: [
                "The PDF-compatible root expands to: Signature → AI private data → document info → cross-reference table #1 → trailer → objects → object streams → page tree → encryption → end of file. The first three are AI-specific, the rest are shared PDF nodes.",
                "The PostScript root expands to: Signature → DSC comments → page marks → PostScript data → end of file.",
                "Signature shows the first 16 bytes plus a one-line statement of the form. The PostScript data node is called \"PostScript data\", described as \"PostScript instructions (preview / hex on demand)\"; it can be read as text or as hex.",
                "The page marks node reads \"N %%Page markers · in document order\" and expands into Page 1, Page 2 …, each described by its original `%%Page:` line.",
                "The document info node expands into the localised `/Info` fields. AI private data is a single leaf node with an offset and the note \"the format is undocumented, so it is not decoded\".",
              ],
            },
          ],
        },
        {
          id: "ai-neighbors",
          heading: "AI versus PDF versus EPS",
          blocks: [
            {
              type: "table",
              columns: ["Format", "Container", "How this site routes it"],
              rows: [
                [
                  "AI (PDF-compatible)",
                  "Full PDF with private marker streams",
                  "Extension `.ai` and detected PDF: the AI adapter takes over and adds private data and document info nodes",
                ],
                [
                  "AI (PostScript)",
                  "PostScript with DSC comments",
                  "Extension `.ai` and a `%!` header: the PostScript branch of the same adapter",
                ],
                [
                  { text: "PDF", page: "pdf" },
                  "PDF object database",
                  "Extension `.pdf` or detected PDF: the PDF adapter, with no AI private data node",
                ],
                [
                  "EPS",
                  "PostScript with DSC comments",
                  "`.eps` is not in the AI adapter's extension list, so there is no DSC hierarchy: text-detected content reads as plain text lines, anything else gets byte ranges only",
                ],
              ],
            },
            {
              type: "p",
              text: "Put differently, AI and PDF share one container with half the content in each: the half the tree can read is PDF, and the half it cannot read (PGF) only gets a location. AI and EPS instead share the same kind of text container and differ by extension — the file name decides which pipeline runs, so the same PostScript bytes renamed show an entirely different hierarchy.",
            },
          ],
        },
        {
          id: "ai-limits",
          heading: "Limits of what this site parses",
          blocks: [
            {
              type: "ul",
              items: [
                "PGF private data is located but not decoded, and this site does not attempt to infer layers, artboards or gradient meshes from it.",
                "Marker search covers the first 4 MB only and records at most 50 hits; both limits are stated in the description when they apply.",
                "200 DSC comments / 256 KB, 500 `%%Page:` markers / 4 MB and 2048 bytes for `%%EOF` are scanner caps, not format limits.",
                "PostScript drawing operators are never interpreted, and no font substitution or page reconstruction happens; PostScript data offers a text preview and a hex view only.",
                "Page preview is offered for the PDF-compatible form only. The PostScript form has no rendering component, so it gets structure and bytes.",
              ],
            },
          ],
        },
        {
          id: "ai-related",
          heading: "Related pages",
          blocks: [
            {
              type: "links",
              items: [
                { page: "pdf", label: "PDF structure: objects, cross-reference table and trailer" },
                { page: "cdr", label: "CDR structure: RIFF container and record blocks" },
                { page: "signature", label: "File header (magic number) reference" },
                { page: "tool", label: "Upload an AI file and read private data and PDF structure separately" },
              ],
            },
          ],
        },
      ],
    },
    cdr: {
      heading: "CDR file structure: RIFF container, form type and record blocks",
      lead: "From CorelDRAW 3.0 to X5, `.cdr` is a RIFF container: `RIFF`, a 4-byte little-endian length and a 4-byte form type, with record blocks starting at offset 12. Every record carries a 4-byte tag and a 4-byte length, and `LIST` records nest one more level — the whole document is built that way.",
      sections: [
        {
          id: "cdr-what",
          heading: "What this format is",
          blocks: [
            {
              type: "p",
              text: "RIFF is a plain rule: a 4-byte `RIFF` signature, a 4-byte little-endian data length, and a 4-byte form type. From offset 12 the file is a sequence of record blocks, each of them a 4-byte tag, a 4-byte little-endian length and the data. `LIST` and `RIFF` records prepend another 4-byte list type before their child records, so `LIST` holds `LIST page`, `LIST layr`, `LIST obj ` and even `LIST grp `, and the hierarchy is expressed by the list types themselves.",
            },
            {
              type: "p",
              text: "Version numbers come in two flavours. CorelDRAW 15 and earlier use `vrsn`, two bytes holding major × 100 + minor; version 16 and later use the 16-byte `fver`, where the second-to-last byte is the major version and the third-to-last the minor. From X6 on, `.cdr` became a ZIP container (with content/root.dat inside), so content detection reports a ZIP archive and the RIFF path is not used at all.",
            },
          ],
        },
        {
          id: "cdr-header",
          heading: "Header and version block",
          blocks: [
            {
              type: "table",
              columns: ["Field", "Offset", "Length", "Meaning"],
              rows: [
                ["Signature", "0", "4 B", "`RIFF`; anything else raises \"missing RIFF header\""],
                [
                  "Declared length",
                  "4",
                  "4 B little-endian",
                  "Declared data length; add 8 for the header. A mismatch appends \"actual file size N B\"",
                ],
                [
                  "Form type",
                  "8",
                  "4 B",
                  "Must start with `CDR`, `cdr` or `CDT`, otherwise \"RIFF form type … is not CDR\"",
                ],
                ["Version block tag", "12", "4 B", "`vrsn` or `fver`; with neither, the version is derived from the form type"],
                ["`vrsn` value", "20", "2 B little-endian", "Major × 100 + minor"],
                ["`fver` value", "20", "16 B", "Third-to-last byte minor, second-to-last byte major"],
              ],
            },
            {
              type: "p",
              text: "The fourth byte of the form type is a version character, converted with the same rule as libcdr: a space means 3.0, `1`–`9` multiply by 100 (`CDR9` is 9.0), and `A` upward step by ten (`CDRA` is 10.0, `CDRE` is 14.0, that is X4). A few specials are recognised separately: `CDR ` is 3.0 with a space as placeholder, `cdr8` is the bidirectional-text build of 8.0, and `CDT ` is the 4.4 template. The form type must start with `CDR`, `cdr` or `CDT` to get any further, so the `CDST` and `DESC` templates (generic and 12.5) are rejected at the container check. From 13 on the product is named by X series or year, while the stored number stays major × 100 + minor.",
            },
          ],
        },
        {
          id: "cdr-records",
          heading: "Record blocks and list types",
          blocks: [
            {
              type: "p",
              text: "The four-character tag decides the meaning. A record's length comes only from the 4-byte little-endian value in its header; RIFF's even-byte alignment is not applied on top of it, and zero bytes between two records are skipped while scanning (up to 4096). This site uses libcdr's identification table for the Chinese and English captions, prints unknown tags as they are, and never guesses beyond the table:",
            },
            {
              type: "table",
              columns: ["Tag", "Caption used by this site"],
              rows: [
                ["`vrsn` / `fver`", "Version / version (16 bytes)"],
                ["`doc ` / `page` / `layr`", "Document / page / layer"],
                ["`obj ` / `grp ` / `lnkg` / `vect` / `clpt`", "Object / layer group / linked group / vector graphic / clipping path"],
                ["`stlt` / `styd` / `txsm` / `udta`", "Text style / style definition / text content / user data"],
                ["`font` / `fill` / `fild` / `outl` / `arrw`", "Font / fill / fill definition / outline / arrow"],
                ["`bmp ` `bmpt` `bmpx` / `bmpf` / `ftil` / `iccd` `iccp`", "Bitmap / bitmap field / fill tile / ICC color profile"],
                ["`bbox` / `flgs` / `mcfg` / `uidr` / `vpat` / `sytr` / `summ`", "Bounding box / flags / configuration / unique ID / vector pattern / symbol definition / summary"],
                ["`ppdt` / `cmpr` / `ole2` `olel`", "Envelope points / compressed list / embedded object (OLE)"],
              ],
            },
            {
              type: "p",
              text: "A `LIST` record is labelled with its tag plus the list type, for example `LIST page` (the rare `RIFF` record takes the same path and reads `RIFF …`), and its description gives three items: the raw list type, its caption and the byte count, plus a \"length out of range (truncated)\" note when the length overruns. When the list type is `cmpr` the compressed path takes over; nesting beyond 24 levels stops expansion and marks the node truncated.",
            },
          ],
        },
        {
          id: "cdr-payloads",
          heading: "Three records with fields: `ppdt`, `font` and `cmpr`",
          blocks: [
            {
              type: "p",
              text: "Most records carry only an offset and a length, and the bytes are read as hex on demand. Only three record types are split into fields. `ppdt` holds envelope points, not a page size: a 2-byte point count, four skipped bytes, then two signed coordinates per point, and finally a run of u32 knots. Coordinates are inches, divided by 1000 at 16-bit precision and by 254000 at 32-bit precision; from version 6.0 the coordinates are 4 bytes wide.",
            },
            {
              type: "table",
              columns: ["Record", "Fields", "Notes"],
              rows: [
                ["`ppdt`", "Point 0 X / point 0 Y … point N X / point N Y", "At most 8 points; beyond that the description says \"showing the first 8\""],
                ["`ppdt`", "Knot 0 … knot N", "u32, at most 8"],
                ["`font`", "Font ID", "u16"],
                ["`font`", "Character set", "u16, present from CorelDRAW 5 on, shown as `0x…`"],
                [
                  "`font`",
                  "Name",
                  "UTF-16LE from CorelDRAW 12 on, single-byte before that, terminated by 0; 14 bytes are skipped after the character set field",
                ],
              ],
            },
            {
              type: "p",
              text: "`cmpr` is the compressed list, handled the way libcdr's `CDRParser` does it. Its payload starts with a 28-byte header: the `cmpr` list type, a 4-byte compressed length, 12 reserved bytes, `CPng`, version 1 as a u16 and type 4 as a u16. The first zlib stream right after it inflates to the record block; the remaining bytes of the list are a second zlib stream that inflates to a u32 chunk-length table. The length field inside a compressed record is in fact an index into that table, and an out-of-range index falls back to the raw value clamped to the remaining bytes.",
            },
            {
              type: "ul",
              items: [
                "Decompression happens on demand in the node panel; the tree keeps only the compressed byte range and a marker, and the inflated result opens as its own \"CDR compressed list\" tree.",
                "Offsets inside the decompressed records use \"node data start + relative offset\", which is not a real position in the file.",
                "Caps: 8 MB of input, 4 MB of record stream, 1 MB of chunk-length table, 4 MB per request overall and 100,000 table entries; exceeding any of them degrades to a readable note.",
              ],
            },
          ],
        },
        {
          id: "cdr-in-tool",
          heading: "What you see in the tool",
          blocks: [
            {
              type: "ul",
              items: [
                "The root node is labelled `CDR`, reading \"CorelDRAW X4 (14.0) · 148 top-level record blocks · expand on demand\"; an incomplete scan appends \"(scan incomplete)\".",
                "The first child is `File Header`, expanding into Signature, declared length and form type. The form type value looks like \"CDR9 · CorelDRAW 9.0\".",
                "Top-level records follow file order, labelled with the tag itself (`doc `, `page`, `bmp `, `fill` …) and described as caption plus byte count, for example \"Page · 1,204 B\". An out-of-range length becomes \"N B declared, truncated\".",
                "`vrsn` and `fver` nodes give the version name and the arithmetic, for example \"vrsn · major 12 × 100 + minor 0 = 1200\".",
                "`font` expands into Font ID, character set and name, with a summary such as \"Font · ID 12 · \"Arial\" · 0x0000\".",
                "`cmpr` is a data node described as \"Compressed list · zlib (CPng) · 82,000 B compressed · decompress in the node panel to view records\"; a bad header or overrunning length replaces that with the matching note and marks the node truncated.",
                "When an unreadable tag, an overrunning length, or the record or time cap is hit, a final \"Remaining records\" node appears with \"records cannot be parsed further or the scan limit was reached (truncated)\".",
              ],
            },
          ],
        },
        {
          id: "cdr-neighbors",
          heading: "Other RIFF form types and the ZIP-era CDR",
          blocks: [
            {
              type: "p",
              text: "`RIFF` is only the outer frame; the four bytes at offset 8 are what actually claim the file as CDR. That keeps the rest of the RIFF family out: a mismatched form type raises \"RIFF form type … is not CDR; only RIFF-based CorelDRAW files are supported\" and no structure tree is produced.",
            },
            {
              type: "table",
              columns: ["Situation", "What this site does"],
              rows: [
                ["`RIFF` + `CDR9` / `CDRA` / `CDRE` and so on", "Record blocks expand lazily; the header node reports form type and version first"],
                ["`RIFF` + any other form type", "A clear error; the structure tree stays empty"],
                ["ZIP container (X6 and later)", "Detected as ZIP, entries are listed as an archive, content/root.dat is not parsed"],
                ["`.cdr` extension holding PDF, PNG or similar", "Content detection wins and the real format is parsed, never forced through CDR"],
              ],
            },
            {
              type: "p",
              text: "This also explains why the \"same\" CorelDRAW document has completely different structure across versions: the RIFF generation can be opened record by record, while the ZIP generation only shows a list of entries. The header decides, not the extension.",
            },
          ],
        },
        {
          id: "cdr-limits",
          heading: "Limits of what this site parses",
          blocks: [
            {
              type: "ul",
              items: [
                "Vector drawing data is not decoded: curves, fill rules, spot colours and separations are never reconstructed, and records expose offset, length and hex only.",
                "Pixels inside bitmap records are not decoded; `bmp `, `bmpt` and `bmpx` are data nodes.",
                "`txsm` text frames vary by version (libcdr has separate 5, 6 and 16 parsers), so this site keeps the hex and does not guess.",
                "Record scanning stops at 2000 records per level, 24 levels of nesting, and at most 4096 zero-fill bytes between records; hitting any cap marks truncation and adds a \"Remaining records\" node.",
                "A `cmpr` list that fails to inflate, overruns its length or exceeds a cap degrades to a note node; no exception is thrown and nothing is read past the end of the buffer.",
              ],
            },
          ],
        },
        {
          id: "cdr-related",
          heading: "Related pages",
          blocks: [
            {
              type: "links",
              items: [
                { page: "tool", label: "Upload a CDR and expand record blocks and compressed lists" },
                { page: "ai", label: "AI structure: PDF-compatible container and Illustrator private data" },
                { page: "signature", label: "File header (magic number) reference" },
                { page: "faq", label: "Questions and usage notes" },
              ],
            },
          ],
        },
      ],
    },
  },
}
