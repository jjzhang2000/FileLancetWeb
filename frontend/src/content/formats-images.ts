/**
 * 图片类格式介绍页正文：JPEG、PNG、GIF、BMP，中英各一套。
 *
 * 事实来源（只写解析器真正产出的层级、字段名、偏移与长度）：
 * - `backend/app/structure/adapters/jpeg.py`：按标记顺序扫描段，SOI/EOI/TEM/RST 无长度字段，
 *   APP0 JFIF 与 APP1 EXIF / XMP 的子项，SOF 帧头字段，DQT 按 8/16 位精度切表，DHT 的
 *   表头三字段，SOS 拆成 Header 与 Data，扫描数据到下一个非 RST 标记；
 * - `png.py`：8 字节签名 + 「长度 / 类型 / 数据 / CRC」块序列，IHDR 字段，PLTE 颜色项，
 *   IDAT 连续块聚合，tEXt / zTXt / iTXt 文本块，tRNS / sBIT / bKGD / gAMA / cHRM / pHYs
 *   的字段构造器，eXIf 交给 TIFF 适配器，CRC 只在 256 KB 以内校验；
 * - `gif.py`：Header + 逻辑屏幕描述符 + 全局调色板 + 逐块图像描述符 / 扩展 + 结束符，
 *   图像数据按 LZW 最小码长与子块链扫描，应用扩展解析 NETSCAPE2.0 循环次数；
 * - `bmp.py`：14 字节文件头 + 按头长度分派的 DIB 头 + 位域掩码 + 调色板 + 像素数据
 *   （只给偏移与大小）+ 声明大小之外的尾部，BI_RGB 时算行对齐；
 * - `registry.py` 的 `signatures`（`FF D8`、PNG 8 字节、`GIF87a`/`GIF89a`、`BM`）与
 *   `file_service.py` 的内容检测（同属图片但 MIME 不同也判为扩展名不符）。
 *
 * 注意：与 `site.ts` / `formats.ts` 一样必须是「纯数据 + 类型」，`vite.config.ts` 会在
 * Node 侧直接 import 它来生成 `<noscript>` 静态正文，因此这里不 import 任何 React。
 */

import type { FormatFamilyContent } from "./formats-types.ts"

export const IMAGE_FORMATS: FormatFamilyContent = {
  zh: {
    jpeg: {
      heading: "JPEG 文件结构",
      lead: "JPEG 不由固定位置的头部描述，而是一条由 `FF` 标记串起来的段链：从 `FF D8` 开始，一路走到 `FF D9`，中途每个标记自己声明长度。看懂这条链，就能判断一份 JPEG 里写了什么元数据、用了哪张量化表，以及压缩数据到底从哪一字节开始。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "JPEG 是分段容器。文件以两字节的 `FF D8`（SOI）开头，随后是一串标记：每个标记都以 `FF` 起头，紧跟一个标识字节；除 SOI、EOI、TEM 与 RST0–RST7 这几个没有长度字段的标记外，其余标记后面都跟着 2 字节大端段长，段长把自己这 2 个字节也算在内。因此只要顺着「标记 → 段长 → 跳过数据」走，就能在不解压的前提下把整份文件切成一串互不重叠的区间。",
            },
            {
              type: "p",
              text: "真正决定图像怎么解码的是三类段。SOF 帧头给出精度、宽高与每个颜色分量的采样因子、绑定的量化表编号；DQT 给出量化表本身，8 位精度一张表 65 字节（1 字节表头 + 64 字节数据），16 位精度一张 129 字节；DHT 给出霍夫曼表，表头 17 字节里第一个字节拆成表类别与表编号，后 16 字节是每种码长的码字个数，累加之和就是后面符号表要吃掉多少字节。",
            },
            {
              type: "p",
              text: "压缩数据住在 SOS 段之后。SOS 的段长字段只覆盖扫描头（几个颜色分量、光谱选择、近似值），头后面是熵编码数据，长度不由任何字段声明，只能靠扫描找到下一个既不是 `FF 00`（字节填充）也不是 `FF D0`–`FF D7`（重启标记）的 `FF` 才算结束。这一步决定了结构树能不能给出准确的扫描数据长度。",
            },
            {
              type: "ul",
              items: [
                "SOI 与 EOI 各占 2 字节 `FF D8` / `FF D9`，不带长度字段。",
                "APP0 只在数据以 `JFIF\\0` 开头时才按 JFIF 解析，APP1 是 EXIF 或 XMP，APP2 常见 ICC，APP13 / APP14 是 Adobe 与 Photoshop 的私有段。",
                "EXIF 段去掉 6 字节 `Exif\\0\\0` 标识之后就是一份完整的 TIFF 文件，按 IFD 与 12 字节条目继续展开。",
                "COM 段是纯文本注释，DRI 段给重启间隔（以 MCU 计）。",
              ],
            },
          ],
        },
        {
          id: "segments",
          heading: "段标记对照表",
          blocks: [
            {
              type: "p",
              text: "下表的标记是适配器实际会命名的那些。标记都写成「`FF` + 标识字节」的四位十六进制形式，例如 `FF D8` 是 SOI、`FF E0` 是 APP0。未登记的标记按 `0x` 加两位十六进制显示，不会再猜它是哪种段。",
            },
            {
              type: "table",
              columns: ["标记", "段名", "长度字段", "内容 / 含义"],
              rows: [
                ["`FF D8`", "SOI", "无", "文件起始；缺它就不是 JPEG，直接给可读错误"],
                ["`FF E0`", "APP0", "2 B 大端", "JFIF 标识、版本、密度单位、X/Y 密度、缩略图宽高"],
                ["`FF E1`", "APP1", "2 B 大端", "`Exif\\0\\0` 之后是 TIFF 结构；`http:/` 开头则按 XMP 文本"],
                ["`FF E2`", "APP2", "2 B 大端", "ICC 色彩配置 / FPXR"],
                ["`FF DB`", "DQT", "2 B 大端", "量化表；8 位表 65 B、16 位表 129 B，按真实精度逐张切分"],
                ["`FF C4`", "DHT", "2 B 大端", "霍夫曼表；每张 = 1 B 类别/编号 + 16 B 码数 + 符号表"],
                ["`FF C0` / `FF C1` / `FF C2`", "SOF0 / SOF1 / SOF2", "2 B 大端", "帧头：精度、高、宽、分量数、每分量的采样与量化表编号"],
                ["`FF DD`", "DRI", "2 B 大端", "重启间隔，按 MCU 计"],
                ["`FF DA`", "SOS", "2 B 大端", "扫描头 + 熵编码数据（数据长度靠扫描得出）"],
                ["`FF FE`", "COM", "2 B 大端", "文本注释，去掉尾部 `00` 后按可打印文本预览"],
                ["`FF D9`", "EOI", "无", "文件结束；走到这里停止枚举"],
              ],
            },
            {
              type: "ul",
              items: [
                "帧头内部字段：1 字节精度、2 字节高度、2 字节宽度、1 字节分量数，之后每个分量 3 字节（编号、采样因子、量化表编号），采样因子的高 4 位是横向、低 4 位是纵向。",
                "帧头标记不止上表那三个：`FF C3`、`FF C5`–`FF C7`、`FF C9`–`FF CB`、`FF CD`–`FF CF` 同样按帧头字段解析（`FF C4` 是 DHT，`FF C8` 与 `FF CC` 不是帧头）。",
                "JFIF 字段：版本占 2 字节（显示成 `1.02` 这种形式）、密度单位 1 字节（0 无单位 / 1 dpi / 2 dpcm）、X 与 Y 密度各 2 字节、缩略图宽高各 1 字节。",
                "霍夫曼表字段：表类别与表编号同占第 1 个字节，码字总数取后 16 字节之和，因此一张表的总长是 17 加上码字总数。",
                "DQT 的表头字节高 4 位是精度（0 = 8 位、1 = 16 位），低 4 位是表编号；精度未知或数据不足时干脆不构造半张表。",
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
              text: "结构树的根层就是段序列本身，按文件里的出现顺序排列，每条描述都以「`FF XX` · 说明」的形式给出（没有额外说明时只给标记本身）：",
            },
            {
              type: "ul",
              items: [
                "SOI 与 EOI 是 type 为 segment 的两字节节点，描述分别为「`FF D8` · 文件起始标记」与「`FF D9` · 文件结束标记」。",
                "APP0 命中 JFIF 时描述折成「JFIF v1.02 · 300 × 300 dpi · 0 × 0 px」，展开后是 JFIF 版本、密度单位、X 密度、Y 密度、缩略图尺寸五个字段，每个字段带自己的偏移与长度。",
                "APP1 命中 `Exif\\0\\0` 时描述是「EXIF 元数据」，展开后交给 TIFF 适配器：IFD0、ExifIFD、GPS IFD 与各条目照常出现；TIFF 头无效时只写「EXIF 元数据（TIFF 头无效）」，不硬解。",
                "APP1 命中 `http:/` 时按 XMP 处理，节点框里以 XML 文本预览，不做内容嗅探。",
                "SOF 节点的描述形如「1600 × 1200 px · 8 位 · 3 个分量」，展开后是精度、高度、宽度、分量数与每个分量的「采样 2×2 · 量化表 0」。",
                "DQT 节点的描述是「2 张量化表」，展开后每张表一个节点，再展开是 64 或 128 字节的裸数据。",
                "DHT 节点的描述是「4 张霍夫曼表」，展开后每张表给出「DC 表 · 码字总数: 12」这类摘要，再展开是表类别、表编号、码字总数三个字段。",
                "SOS 节点有两个子项：Header 给扫描头（含颜色分量数），Data 给压缩图像数据的字节数。",
                "COM 节点的描述直接是「注释: …」去掉尾部零字节后的可打印文本。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与 PNG、GIF 的差异",
          blocks: [
            {
              type: "p",
              text: "三种格式都是「容器 + 图像数据」，但容器的自描述程度完全不同。JPEG 的段长只覆盖段头与段内数据，扫描数据没有长度字段；PNG 每个块都带 4 字节长度和 4 字节 CRC，一读就知道该跳多远；GIF 用 1 字节块标识加子块链，靠一个 0 长度子块收尾。",
            },
            {
              type: "ul",
              items: [
                "签名强度：JPEG 只有 `FF D8` 两字节，比 PNG 的 8 字节 `89 50 4E 47 0D 0A 1A 0A` 弱得多；段链走不通时工具不会给出一份错位的结构。",
                "长度字段：JPEG 是大端 2 字节且自含，最长 65535 字节，扫描数据不在其中；PNG 是大端 4 字节，整块含数据与 CRC；GIF 的子块长度是 1 字节，最长 255 字节，靠链式拼接表达大块数据。",
                "元数据位置：JPEG 的 EXIF 在 APP1 里，本身就是一份 TIFF；PNG 的 EXIF 在 `eXIf` 块里，也是 TIFF；GIF 没有结构化元数据段，只有注释扩展与应用扩展。",
                "压缩方式：JPEG 是 DCT 加霍夫曼或算术编码，量化表与霍夫曼表都在文件里明写；PNG 是 deflate 加逐行滤波，压缩参数只有一个方法字段；GIF 是 LZW，只有最小码长一个参数。",
                "校验：PNG 每块有 CRC，JPEG 与 GIF 都没有内建校验，字节损坏只能靠解码失败察觉。",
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
                "不解码像素：结构树只给段、表与字节区间，不做 DCT 反变换，也不输出图像矩阵。",
                "EXIF 只展开到 IFD 与条目，不逐个解释标签的拍摄语义；MakerNote 按私有数据给字节区间。",
                "扫描数据受单次探测预算约束：熵编码数据过大时超时，该 SOS 节点只给到扫描头末尾，描述写「压缩数据过大，长度未计算」，并且不再枚举后面的段。",
                "段头不足 4 字节、段长小于 2、段长越过文件末尾时，节点照常产出并标截断，描述里写明原因，不抛越界异常。",
                "没有 SOI 的文件直接判为不是 JPEG，不会退回按 TIFF 或其它格式猜一遍。",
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
                { page: "tool", label: "上传 JPEG，在结构树里逐段展开" },
                { page: "png", label: "PNG 文件结构：块序列与 CRC" },
                { page: "gif", label: "GIF 文件结构：调色板与逐帧图像" },
                { page: "signature", label: "文件头（魔数）对照表" },
              ],
            },
          ],
        },
      ],
    },
    png: {
      heading: "PNG 文件结构",
      lead: "PNG 只有一种结构单元：块。8 字节签名之后，每个块都由「4 字节长度 + 4 字节类型 + 数据 + 4 字节 CRC」组成，连图像数据本身也是若干个同类型的 `IDAT` 块拼起来的。这种整齐的排布让 PNG 成为最容易逐字节讲清楚的图片格式。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "PNG 的签名固定 8 字节：`89 50 4E 47 0D 0A 1A 0A`。前四字节里 `50 4E 47` 就是 ASCII 的 `PNG`，前面的 0x89 最高位为 1，用来区分 7 位传输通道；后四字节 `0D 0A` 与 `1A 0A` 分别是回车换行与 DOS 的 EOF 标记，专门用来检测文件有没有被文本模式传输或编辑器破坏。签名之后全是块，一直到 `IEND` 为止。",
            },
            {
              type: "p",
              text: "块的读取完全不需要猜：先读 4 字节大端长度 L，再读 4 字节类型，接着跳过 L 字节数据，最后 4 字节 CRC。CRC 覆盖「类型 + 数据」，不覆盖长度字段。适配器把 CRC 当作可选校验：块数据超过 256 KB 或探测预算耗尽时直接跳过计算，算出来对不上也只写进描述，不会拒绝解析。",
            },
            {
              type: "p",
              text: "`IHDR` 必须紧跟签名，是唯一的强制首块。它 13 字节里依次是宽度、高度、位深、颜色类型、压缩方式、滤波方式、隔行方式，全部解析成可读取值：颜色类型 0 灰度、2 真彩色、3 索引色、4 灰度加 Alpha、6 真彩色加 Alpha；压缩与滤波只定义了 0；隔行 0 无、1 是 Adam7。索引色文件的调色板放在 `PLTE`，每 3 字节一色。",
            },
            {
              type: "ul",
              items: [
                "`IDAT` 通常不止一个：编码器会把压缩流切成多块，适配器按连续出现聚合成一个节点，再展开成逐块列表。",
                "文本块有三种：`tEXt` 明文、`zTXt` 压缩、`iTXt` 带语言标签与译名的 UTF-8 压缩/非压缩文本。",
                "颜色辅助块里，`gAMA`、`cHRM`、`sRGB`、`iCCP`、`pHYs` 描述色彩与密度，`tRNS`、`sBIT`、`bKGD` 描述透明、有效位与建议背景。",
                "`tIME` 给最后修改时间，`eXIf` 装一份 TIFF 结构的 EXIF。",
              ],
            },
          ],
        },
        {
          id: "chunks",
          heading: "块结构对照表",
          blocks: [
            {
              type: "p",
              text: "所有块共用同一个外壳，区别只在类型与数据布局。下表列出适配器会分别命名并展开的块；其余块按类型原样显示，数据与 CRC 拆成两个字节节点。",
            },
            {
              type: "table",
              columns: ["块类型", "长度", "数据布局", "适配器给出的信息"],
              rows: [
                ["`IHDR`", "13 B", "宽 4 B、高 4 B、位深 1 B、颜色类型 1 B、压缩 1 B、滤波 1 B、隔行 1 B", "字段级节点 + 一行摘要「宽 × 高 · 位深 · 颜色类型 · 隔行」"],
                ["`PLTE`", "3N B", "每 3 字节一个 RGB 颜色", "颜色数与逐项 `#RRGGBB`；长度不是 3 的倍数时直接写明"],
                ["`IDAT`", "变长", "deflate 压缩的滤波后扫描行", "聚合节点给块数与总字节，展开后逐块列出"],
                ["`tRNS`", "1 / 2 / 6 / N B", "索引色给 N 个 Alpha；灰度给 2 B 透明灰度；真彩给 6 B 透明 RGB", "逐项字段，索引色还会带上对应调色板颜色"],
                ["`sBIT`", "1–4 B", "每通道 1 字节有效位数", "「N 位 → M 级」换算"],
                ["`bKGD`", "1 / 2 / 6 B", "索引 1 B、灰度 2 B、真彩 6 B", "建议背景色"],
                ["`gAMA`", "4 B", "u32 定点，除以 100000", "伽马值保留 5 位小数"],
                ["`cHRM`", "32 B", "8 个 u32 定点：白点与三原色各 x/y", "8 个色度坐标字段"],
                ["`pHYs`", "9 B", "X 密度 4 B、Y 密度 4 B、单位 1 B", "单位 1 时折成 dpi，否则原样给数值"],
                ["`tEXt` / `zTXt` / `iTXt`", "变长", "`tEXt`：关键字 + `00` + 文本；`zTXt`：关键字 + `00` + 压缩方法 + deflate 数据；`iTXt`：关键字 + `00` + 压缩标志 + 压缩方法 + 语言标签 + `00` + 译名 + `00` + 文本", "「关键字: 文本」预览；解不出来时写明原因"],
                ["`eXIf`", "变长", "一份 TIFF 结构", "交给 TIFF 适配器展开 IFD 与条目"],
                ["`IEND`", "0 B", "无", "「图像数据结束」，枚举在此停止"],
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
              text: "根层第一个节点是 Signature，描述为「`89 50 4E 47 0D 0A 1A 0A` · PNG 文件签名」；其后按文件里的块顺序逐个列出，块名就是真实类型名（`IHDR`、`IDAT` 这样四个 ASCII 字母；类型字节不全是字母时按十六进制大写显示），描述后可能带「CRC 校验值缺失」或「CRC 错误」。",
            },
            {
              type: "ul",
              items: [
                "IHDR 展开后是宽度、高度、位深、颜色类型、压缩方式、滤波方式、隔行方式七个字段，每个字段带真实偏移与字节区间。",
                "PLTE 展开后是逐项颜色节点，描述直接是 `#1E90FF` 这样的十六进制颜色。",
                "IDAT 是聚合节点：描述形如「3 个块聚合，共 61440 B」，展开后每块自己再展开成 Data 与 CRC 两个子项。",
                "tEXt / zTXt / iTXt 的节点类型是 text，描述是「Author: 张三」，节点框里给出整段文本；压缩文本块解压失败时节点只写错误原因，不给出半截文本。",
                "tRNS、sBIT、bKGD、gAMA、cHRM、pHYs 走字段构造器：tRNS、sBIT、bKGD 的描述是一行摘要加数据字节数（例如「建议背景色 #000000 · 6 B」），gAMA、cHRM、pHYs 的描述只有数据字节数（例如「32 B」），具体取值在字段节点里。",
                "eXIf 展开后直接是 TIFF 的 IFD 结构；TIFF 头无效时节点描述写明「EXIF 元数据（TIFF 头无效）」并退回字节节点。",
                "未知类型块仍然照常出现，描述是数据字节数，展开后是 Data 与 CRC 两个字节节点，可以在节点框里按 Hex 看。",
                "块长越过文件末尾时节点标截断，描述写「块长越界（剩余 N B），已截断」；文件尾部不足 8 字节时会产出一个名为 Trailing 的节点。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与 JPEG、GIF 及 APNG 的关系",
          blocks: [
            {
              type: "p",
              text: "PNG 与 GIF 都是调色板与分块思路，但 PNG 用整数字节对齐的块头与 CRC，GIF 用 1 字节标识与子块链；PNG 与 JPEG 都用大端长度字段，但 PNG 的长度覆盖整块且必带 CRC，JPEG 的扫描数据根本没有长度字段。",
            },
            {
              type: "ul",
              items: [
                "静态与动图：APNG 并不另造格式，只是在标准 PNG 里增加 `acTL`（帧数）、`fcTL`（帧控制）与 `fdAT`（后续帧数据）三个块，文件头仍是 `89 50 4E 47`。本站按普通 PNG 的块序列解析，这几个块会以类型名出现并给出数据字节数，但不会合成动画。",
                "GIF 的动图信息写在图形控制扩展里（延迟、处置方式、透明色索引），本站逐字段解析；APNG 写在 `fcTL` 里，本站只把这类块当未知块给出字节区间，不解析帧参数。",
                "透明度：PNG 有专门的 Alpha 通道与 `tRNS` 块两套机制；GIF 只有一个透明色索引；JPEG 完全没有透明概念。",
                "压缩：PNG 的 `IHDR` 压缩方式字段只允许 0（deflate），滤波方式也只允许 0（五种逐行滤波器自适应）；JPEG 的量化表与霍夫曼表都是文件自带的，所以同尺寸 JPEG 的画质差异能从表里看出来。",
                "色彩：PNG 可以用 `gAMA` / `cHRM` / `sRGB` / `iCCP` 四套方式描述色彩；GIF 只有一张调色板；BMP 靠 DIB 头里的位域掩码与 V4/V5 的端点字段。",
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
                "不解码像素：`IDAT` 只给压缩流的偏移与大小，不做 deflate 解压，也不还原滤波后的扫描行。",
                "CRC 只在块数据不超过 256 KB 时校验，且失败仅写进描述；超过上限的块不做校验，也不因此标错。",
                "`iCCP` 只取配置名与「压缩剖面」一句摘要，不解压 ICC 内部结构；`sRGB` 只翻译渲染意图。",
                "`acTL` / `fcTL` / `fdAT` 这类 APNG 扩展块按未知块处理，只给字节区间，不组合帧序列。",
                "签名不符时直接判为不是 PNG，不会尝试按 GIF 或 BMP 再读一遍。",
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
                { page: "tool", label: "上传 PNG，在结构树里逐块展开" },
                { page: "jpeg", label: "JPEG 文件结构：标记段链" },
                { page: "gif", label: "GIF 文件结构：调色板与逐帧图像" },
                { page: "signature", label: "文件头（魔数）对照表" },
              ],
            },
          ],
        },
      ],
    },
    gif: {
      heading: "GIF 文件结构",
      lead: "GIF 是少数把「动画」写进格式本体的图片容器：它没有全局的图像头，而是先在逻辑屏幕描述符里声明画布，再用一个个图像描述符把帧贴上画布。每一帧可以有自己的局部调色板、自己的延迟与处置方式，这也解释了为什么同一份 GIF 在不同播放器里会出不一样的效果。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "GIF 开头 6 字节是版本标识，只有 `GIF87a` 与 `GIF89a` 两种合法取值（`47 49 46 38 37 61` / `47 49 46 38 39 61`）。紧接着是 7 字节的逻辑屏幕描述符：2 字节画布宽、2 字节画布高、1 字节打包位域、1 字节背景色索引、1 字节像素纵横比。所有多字节整数都是小端，这与 JPEG、PNG 的大端正好相反。",
            },
            {
              type: "p",
              text: "打包位域一个字节里塞了四件事：最高位表示有没有全局调色板，低 3 位决定表大小，中间 3 位是色彩分辨率，第 4 位是排序标志。表大小的算法是 `2 << (低 3 位)`，所以全局调色板最多 256 色。像素纵横比字段 0 表示未指定，其它值按 `(值 + 15) / 64` 折算。",
            },
            {
              type: "p",
              text: "描述符之后是块的循环：`0x2C` 开始一个图像描述符，`0x21` 开始一个扩展块，`0x3B` 是文件结束符。图像描述符以 `0x2C` 开头，后面固定 9 字节（左、上、宽、高各 2 字节，1 字节打包位域），随后按需跟一张局部调色板，再后面是 1 字节 LZW 最小码长和一条子块链；子块链每块以 1 字节长度开头，长度为 0 表示链结束，这也是 GIF 表达超长数据的方式。",
            },
            {
              type: "ul",
              items: [
                "图形控制扩展（`0x21 0xF9`）是动画的关键：延迟以 1/100 秒为单位，处置方式决定这一帧画完要不要恢复背景或前一帧。",
                "应用扩展（`0x21 0xFF`）前 11 字节是应用标识与认证码，`NETSCAPE2.0` 的后续子块里带循环次数。",
                "注释扩展（`0x21 0xFE`）是纯文本，可以出现在文件任何位置。",
                "纯文本扩展（`0x21 0x01`）给出一块等宽字符网格的尺寸与前景/背景色索引。",
              ],
            },
          ],
        },
        {
          id: "blocks",
          heading: "块结构对照表",
          blocks: [
            {
              type: "p",
              text: "下表按适配器的实际解析顺序列出：先头与屏幕描述符，再全局调色板，然后按出现的顺序交替出现图像描述符与扩展块，最后是结束符。",
            },
            {
              type: "table",
              columns: ["块", "长度", "数据布局", "适配器给出的信息"],
              rows: [
                ["Header", "6 B", "`GIF87a` / `GIF89a`", "版本字符串加「· GIF 文件头」"],
                ["Logical Screen Descriptor", "7 B", "宽 2 B、高 2 B、打包位域 1 B、背景色索引 1 B、纵横比 1 B", "画布尺寸、是否有全局调色板、色数、色彩分辨率、排序、背景索引、纵横比"],
                ["Global Color Table", "3N B", "每 3 字节一色（RGB）", "颜色数与逐项颜色"],
                ["Image Descriptor", "`0x2C` + 9 B", "左 2 B、上 2 B、宽 2 B、高 2 B、打包位域 1 B", "帧在画布上的位置与尺寸，以及是否隔行、是否带局部调色板"],
                ["Local Color Table", "3N B", "同全局调色板格式", "颜色数；声明项数多于文件剩余数据时标截断"],
                ["Image Data", "变长", "1 B LZW 最小码长 + 子块链", "「LZW 最小码长 N · M 个子块，共 K B」，展开是逐个子块"],
                ["Graphic Control Extension", "8 B", "`0x21 0xF9`、块大小 1 B、打包位域 1 B、延迟 2 B、透明色索引 1 B、终结符 1 B", "延迟秒数、处置方式、透明色标志与索引"],
                ["Comment Extension", "变长", "子块链", "注释文本预览"],
                ["Application Extension", "≥11 B", "应用标识 8 B、认证码 3 B、子块链", "标识/认证码，`NETSCAPE2.0` 时补「循环 N 次」或「循环 无限」"],
                ["Plain Text Extension", "1 B 块大小 + 12 B 固定字段 + 子块链", "`0x21 0x01`、块大小 1 B（=12）、网格左/上/宽/高各 2 B、单元宽高各 1 B、前景/背景索引各 1 B", "「N × M 文本网格」"],
                ["Trailer", "1 B", "`0x3B`", "「`0x3B` · GIF 结束符」，枚举在此停止"],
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
              text: "GIF 是这份清单里层级最深的一种：根层是块序列，图像描述符自己又是一个容器，展开后既有字段又有子块，最多可以点到第四层。",
            },
            {
              type: "ul",
              items: [
                "Header 节点描述形如「GIF89a · GIF 文件头」；逻辑屏幕描述符描述形如「640 × 480 · 背景色索引 0 · 全局调色板 256 色」。",
                "逻辑屏幕描述符展开后是宽度、高度、全局调色板、色彩分辨率、排列顺序、调色板大小、背景色索引、像素纵横比八个字段；全局调色板、色彩分辨率、排列顺序、调色板大小读的是同一个字节的不同位。",
                "每个图像描述符是一个名为「Image 1」「Image 2」的节点，描述形如「0,0 · 640 × 480 · 隔行 · 局部调色板」。",
                "图像描述符展开后先是左边、顶部、宽度、高度、局部调色板、隔行、调色板大小七个字段，随后按需出现 Local Color Table 与 Image Data 两个子节点。",
                "Image Data 展开后是逐个子块节点，节点区间含 1 字节长度前缀，所以大小列与文件里的真实字节数一致。",
                "图形控制扩展展开后是处置方式、用户输入、透明色标志、延迟、透明色索引五个字段；描述行直接写「延迟 0.10 秒 · 处置方式 恢复背景色 · 透明色索引 5」。",
                "应用扩展在描述里带上循环信息：`NETSCAPE2.0` 且循环值为 0 时写「循环 无限」，否则写「循环 12 次」。",
                "注释扩展是 type 为 comment 的节点，节点框里显示拼接后的整段文本。",
                "遇到未识别的块标识时，会给出一个名为 Unknown 的节点并写明「`0x??` · 未知块标识（已截断）」，随后停止枚举，不再猜边界。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与 PNG、JPEG 的差异",
          blocks: [
            {
              type: "p",
              text: "GIF、PNG、JPEG 三家都能装图片，但只有 GIF 的原生结构里就有「帧」的概念。PNG 的动画要靠 APNG 的私有扩展块，JPEG 根本没有多帧概念（除了少见的 MPO 之类的拼接变体，本站不解析）。",
            },
            {
              type: "ul",
              items: [
                "字节序：GIF 与 BMP 都是小端，JPEG 与 PNG 是大端；同一个十六进制数在 GIF 与 PNG 里拼出来的字节顺序相反。",
                "长度表达：GIF 的子块长度只有 1 字节，最长 255 字节，超长数据只能靠子块链拼接；PNG 用 4 字节长度，单块可达 2 GB；JPEG 的段长是 2 字节，但扫描数据不受长度字段管辖。",
                "调色板：GIF 最多一张全局调色板加每帧一张局部调色板，每色 3 字节；PNG 的 `PLTE` 只有索引色文件才需要，且可以额外用 `tRNS` 给每个索引配 Alpha；BMP 的调色板每项 4 字节（12 字节的 OS/2 1.x 头每项 3 字节，其余头多出的第 4 字节是保留位）。",
                "透明：GIF 的透明是一个颜色索引（二进制透明），PNG 有真正的 Alpha 通道，JPEG 没有透明。",
                "动画参数：GIF 把延迟与处置方式放在每帧的图形控制扩展里，延迟单位是 1/100 秒；APNG 把它们放在 `fcTL` 里，本站只按普通 PNG 块显示，不解析动画语义。",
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
                "不解 LZW：图像数据只给最小码长、子块数与总字节，展开后是原始字节区间，不还原索引位图。",
                "不做合成：即使把每帧的位置、尺寸、延迟、处置方式都读出来了，结构树也不会渲染动画，播放由浏览器的图片预览负责。",
                "子块链受单次探测预算约束：扫描子块过多时该节点标「子块过多，长度未计算（已截断）」，并停止后续解析。",
                "纯文本扩展只给网格尺寸，不把它当成可显示的文本；应用扩展只给标识与认证码，只有在子块以 `01` 开头时才读出循环次数（`NETSCAPE2.0` 的写法），其余子块按字节区间展示。",
                "头不是 `GIF87a` / `GIF89a` 时直接判为不是 GIF，不会尝试按 PNG 或 BMP 再读一遍。",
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
                { page: "tool", label: "上传 GIF，在结构树里逐帧展开" },
                { page: "png", label: "PNG 文件结构：块序列与 CRC" },
                { page: "bmp", label: "BMP 文件结构：DIB 头与位深" },
                { page: "signature", label: "文件头（魔数）对照表" },
              ],
            },
          ],
        },
      ],
    },
    bmp: {
      heading: "BMP 文件结构",
      lead: "BMP 把「怎么解释这段像素」几乎全写在头部：14 字节文件头给出像素起点，紧随其后的 DIB 头用第一个字段声明自己有多长，从而决定后面跟着哪些字段。位深、压缩方式、调色板、位域掩码与色彩空间都在这些头部里读得到，像素区本身往往只是原样排列的字节。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "BMP 由两段头加三段可选数据组成。开头 14 字节是 `BITMAPFILEHEADER`：`42 4D`（`BM`）两字节标识、4 字节文件大小、两个 2 字节保留字段、4 字节像素数据偏移。偏移 14 起的 DIB 头第一个字段是它自己的字节长度，适配器正是靠这个数字在 BITMAPCOREHEADER、OS/2 头与 V2–V5 之间分派，而不是猜版本。",
            },
            {
              type: "p",
              text: "这种「头里带头的长度」的设计让 BMP 的兼容性极强，也带来了字段位置的分岔。12 字节的 OS/2 1.x 头里宽高各 2 字节且无符号，也没有压缩方式字段；16 / 64 字节的 OS/2 2.x 头与 40 字节起的 Windows 头都用 4 字节有符号宽高，位深与压缩方式也都读得到；只有 40 字节及以上的头才继续读图像大小、分辨率与调色板项数，并把负高度写成「N px · 自上而下」。",
            },
            {
              type: "p",
              text: "头之后的顺序由位深与压缩方式决定：先是位域掩码（V2 及以上的头把掩码写在头内 +40 起的位置；40 字节的 V1 头则在头后补 12 或 16 字节，且只在 BI_BITFIELDS / BI_ALPHABITFIELDS 时才有），再是调色板（只在低位深或头里声明了调色板项数时存在），最后是像素数据。像素区在适配器里只给偏移与大小，但 BI_RGB 时会按 `((宽 × 位深 + 31) / 32) × 4` 算出每行对齐字节数与应有的总字节数，两者不符就写进描述。",
            },
            {
              type: "ul",
              items: [
                "调色板每项 3 字节（OS/2 1.x 头）或 4 字节（其余头），字节顺序是 B、G、R，显示时还原成 `#RRGGBB`。",
                "V4 / V5 头补上色彩空间标识、9 个 CIEXYZ 端点与 3 个 Gamma 值，V5 再加渲染意图与 ICC 配置文件的偏移和大小。",
                "BI_JPEG / BI_PNG 的像素区本身就是一张完整图片，适配器会检查签名后允许在节点框里直接预览。",
                "文件大小字段小于实际文件大小时，多出来的字节会单独给出一个 Trailing 节点。",
              ],
            },
          ],
        },
        {
          id: "headers",
          heading: "头字段对照表",
          blocks: [
            {
              type: "p",
              text: "下表的偏移都相对文件开头。DIB 头的偏移以「头起点之后第几个字节」计，因为头起点固定是 14，但字段的真实位置会随头长度变化。",
            },
            {
              type: "table",
              columns: ["结构", "长度", "说明"],
              rows: [
                ["File Header", "14 B", "`Type`（`BM`）、`File Size`、`Reserved 1`、`Reserved 2`、`Data Offset`"],
                ["DIB Header · Header Size", "4 B", "头长度：12 / 16 / 40 / 52 / 56 / 64 / 108 / 124，对应 OS/2 1.x、OS/2 2.x 短版、V1、V2、V3、OS/2 2.x、V4、V5"],
                ["宽度 / 高度", "2 B 或 4 B", "12 字节头为 u16；16 / 64 字节的 OS/2 头与 40 字节及以上的头为 i32；只有 40 字节及以上的头会把负高度标成自上而下"],
                ["面数 / 位深", "各 2 B", "位深 1 / 4 / 8 / 16 / 24 / 32，分别对应 2 色、16 色、256 色调色板与高彩、真彩、真彩加 Alpha"],
                ["压缩方式", "4 B", "0 BI_RGB、1 BI_RLE8、2 BI_RLE4、3 BI_BITFIELDS、4 BI_JPEG、5 BI_PNG、6 BI_ALPHABITFIELDS，另识别 11–13 的 CMYK 变体"],
                ["图像大小", "4 B", "压缩后的像素区字节数，0 表示未声明"],
                ["水平 / 垂直分辨率", "各 4 B", "单位是像素/米，不是 dpi"],
                ["调色板项数 / 重要颜色数", "各 4 B", "调色板项数 0 时按位深推断（1 位 2 项、4 位 16 项、8 位 256 项）"],
                ["色彩空间（V4/V5）", "4 B", "`LCS_CALIBRATED_RGB`、`sRGB`、`LCS_WINDOWS_COLOR_SPACE`、`PROFILE_LINKED`"],
                ["CIEXYZ 端点（V4/V5）", "36 B", "红、绿、蓝各 3 个 s15Fixed16 端点，共 9 个字段"],
                ["Gamma（V4/V5）", "12 B", "红、绿、蓝三个 Gamma 值，除以 10000 显示"],
                ["渲染意图 / ICC 配置文件（V5）", "各 4 B", "渲染意图 4 B；ICC 配置文件的偏移与大小各 4 B，大小为 0 时显示「无」"],
                ["Bit Masks", "12 B 或 16 B", "R/G/B（+A）掩码，显示成「`0x00FF0000` · 位移 16 · 8 位」；V2 及以上的头把掩码放在头内 +40 起，只有 40 字节的 V1 头在头后单独占 12 或 16 B"],
                ["Color Table", "3N 或 4N B", "逐项颜色，条目数夹在文件范围内"],
                ["Pixel Data", "变长", "只给偏移与大小；BI_RGB 时补每行对齐字节数"],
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
              text: "BMP 的根节点本身就叫 BMP，描述直接是摘要，形如「1920 × 1080 px · 24 位 · 真彩色 · BI_RGB · 无压缩」。它下面按顺序是 File Header、DIB Header、Bit Masks、Color Table、Pixel Data、Trailing 六种区段，缺哪段就不出现哪个节点。",
            },
            {
              type: "ul",
              items: [
                "File Header 描述是「14 B · BITMAPFILEHEADER」，展开后是 Type、File Size、Reserved 1、Reserved 2、Data Offset 五个字段；File Size 与真实文件大小不一致时，取值栏直接写「N B（与文件实际大小 M B 不一致）」。",
                "DIB Header 描述是头版本名加位深与压缩方式，例如「BITMAPINFOHEADER · 24 位 · BI_RGB · 无压缩」，展开后是头长度与上表列出的各字段。",
                "Bit Masks 描述把 R/G/B/A 掩码拼成一行，每个掩码给出十六进制值、位移与位宽；展开后是 Red Mask、Green Mask、Blue Mask，V3 及以上的头再多一个 Alpha Mask。",
                "Color Table 描述形如「256 种颜色 · 每项 4 B」，展开后是逐项颜色节点，描述就是 `#1E90FF` 这样的颜色值。",
                "Pixel Data 描述给出位深、压缩方式，BI_RGB 时再补「行 2880 B 对齐」；数据量与声明尺寸对不上时补「按 1920 × 1080 应为 6220800 B」。",
                "BI_JPEG / BI_PNG 的 Pixel Data 节点会在描述里加「内嵌 JPEG（可在节点框预览）」，节点框直接渲染这张图。",
                "Trailing 描述是「声明大小之外的追加数据（可能为 ICC / 附加信息）」，用来解释为什么文件比头里声明的更长。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "位深、压缩方式与相邻格式",
          blocks: [
            {
              type: "p",
              text: "BMP 的位深不只是「每像素几位」：它同时决定调色板存不存在、像素数据怎么对齐、以及位域掩码要不要出现。这一点和 PNG 的位深加颜色类型两字段设计形成对照。",
            },
            {
              type: "ul",
              items: [
                "1 / 4 / 8 位必然带调色板，每个像素存的是索引；16 位是高彩，通常靠 BI_BITFIELDS 的掩码把 16 位拆成 R/G/B；24 位是 B、G、R 三字节直排；32 位多出的第 4 字节通常按 Alpha 处理（适配器按位深这样标注，不核对像素里是否真的写了 Alpha）。",
                "压缩方式影响解析路径：BI_RGB 无压缩，适配器能算出理论字节数；BI_RLE8 / BI_RLE4 是行程编码，实际字节数只能看头里的图像大小字段；BI_JPEG / BI_PNG 的像素区是另一种格式的完整文件。",
                "与 PNG 的差异：PNG 有逐块 CRC 与 deflate 压缩，BMP 两者都没有；PNG 的行滤波是逐行选择，BMP 的每行必须补齐到 4 字节边界，所以 24 位、宽为奇数的图每行末尾会多出填充字节。",
                "与 GIF 的差异：两者都是小端、都用调色板，但 GIF 的调色板项是 3 字节且最多 256 色，BMP 的调色板项是 4 字节（12 字节头的 OS/2 1.x 每项 3 字节，其余头多出的第 4 字节是保留位），条目数由头的字段决定。",
                "与 JPEG 的差异：BMP 自己的压缩只有行程编码，没有 DCT，所以同尺寸 BMP 通常远大于 JPEG；JPEG 的量化与霍夫曼表在文件里明写，BMP 没有任何编码参数表。",
                "OS/2 与 Windows 的差别集中在 DIB 头长度：12 字节头没有压缩方式字段，16 / 64 字节头的字段顺序与 40 字节头前段一致，适配器按这两种布局分别读取。",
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
                "不解码像素：Pixel Data 只给偏移与大小，节点框里按 Hex 查看（只有 BI_JPEG / BI_PNG 的内嵌图可以直接预览）；BI_RGB 的行对齐计算只是字节数核对，不读颜色值。",
                "RLE 数据不展开成行程列表，BI_RLE8 / BI_RLE4 只在压缩方式字段里标出类型。",
                "ICC 配置文件只给偏移与大小，不解析 profile 内部结构；色彩空间只翻译四个已知取值，其余按十六进制原样显示。",
                "DIB 头长度小于 12 或超过 4096 时视为非法，只产出 File Header 与一个 DIB Header 节点并写明「DIB 头长度 N 非法，无法继续解析」，不再定位调色板与像素区。",
                "签名不是 `BM` 时直接判为不是 BMP，不会尝试按其它位图格式重读。",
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
                { page: "tool", label: "上传 BMP，在结构树里对照头字段与像素区" },
                { page: "png", label: "PNG 文件结构：块序列与 CRC" },
                { page: "gif", label: "GIF 文件结构：调色板与逐帧图像" },
                { page: "jpeg", label: "JPEG 文件结构：标记段链" },
              ],
            },
          ],
        },
      ],
    },
  },
  en: {
    jpeg: {
      heading: "JPEG file structure",
      lead: "A JPEG is not described by a fixed-position header but by a chain of `FF`-prefixed markers: it starts at `FF D8`, ends at `FF D9`, and every marker in between declares its own length. Following that chain is how you find out what metadata a file carries, which quantisation tables it uses, and exactly which byte the compressed data starts at.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "JPEG is a segmented container. The file opens with the two-byte `FF D8` (SOI) and then a run of markers: each one starts with `FF` followed by an identifier byte. Apart from SOI, EOI, TEM and RST0–RST7, which have no length field, every marker is followed by a 2-byte big-endian segment length that counts those two bytes itself. Walking marker → length → skip is therefore enough to cut the whole file into non-overlapping ranges without decompressing anything.",
            },
            {
              type: "p",
              text: "Three segment kinds decide how the image decodes. SOF states the sample precision, width and height, plus the sampling factors and quantisation table ID of every colour component. DQT holds the tables themselves: an 8-bit table is 65 bytes (one header byte plus 64 data bytes) and a 16-bit table is 129. DHT holds Huffman tables, whose 17-byte header splits its first byte into table class and table ID, then spends 16 bytes on per-code-length counts whose sum is exactly how many symbol bytes follow.",
            },
            {
              type: "p",
              text: "Compressed data lives after the SOS segment. The SOS length field covers only the scan header (component count, spectral selection, approximation), and the entropy-coded data behind it has no declared length at all: the only way to bound it is to scan forward until an `FF` appears that is neither `FF 00` (byte stuffing) nor `FF D0`–`FF D7` (restart markers). That step is what makes an accurate scan-data length possible in the tree.",
            },
            {
              type: "ul",
              items: [
                "SOI and EOI are exactly two bytes, `FF D8` and `FF D9`, with no length field.",
                "APP0 is read as JFIF only when its payload starts with `JFIF\\0`; APP1 is EXIF or XMP, APP2 is usually ICC, and APP13 / APP14 carry Adobe and Photoshop private data.",
                "Once the six-byte `Exif` identifier is stripped, an EXIF segment is a complete TIFF file that expands through IFDs and 12-byte entries.",
                "COM is a plain-text comment and DRI gives the restart interval in MCUs.",
              ],
            },
          ],
        },
        {
          id: "segments",
          heading: "Marker reference",
          blocks: [
            {
              type: "p",
              text: "These are the markers the adapter actually names. The four-hex-digit form is `FF` plus the identifier byte, so `FF E0` is APP0. Unlisted markers are shown as `0x` plus two hex digits rather than guessed at.",
            },
            {
              type: "table",
              columns: ["Marker", "Segment", "Length field", "Content / meaning"],
              rows: [
                ["`FF D8`", "SOI", "none", "Start of image; without it the file is rejected with a readable error"],
                ["`FF E0`", "APP0", "2 B big endian", "JFIF identifier, version, density unit, X/Y density, thumbnail size"],
                ["`FF E1`", "APP1", "2 B big endian", "`Exif\\0\\0` followed by TIFF structure, or XMP text when it starts with `http:/`"],
                ["`FF E2`", "APP2", "2 B big endian", "ICC colour profile / FPXR"],
                ["`FF DB`", "DQT", "2 B big endian", "Quantisation tables; 65 B at 8-bit precision, 129 B at 16-bit, split by real precision"],
                ["`FF C4`", "DHT", "2 B big endian", "Huffman tables; each is 1 B class/ID + 16 B code counts + symbols"],
                ["`FF C0` / `FF C1` / `FF C2`", "SOF0 / SOF1 / SOF2", "2 B big endian", "Frame header: precision, height, width, component count, per-component sampling and table ID"],
                ["`FF DD`", "DRI", "2 B big endian", "Restart interval in MCUs"],
                ["`FF DA`", "SOS", "2 B big endian", "Scan header plus entropy-coded data, whose length comes from scanning"],
                ["`FF FE`", "COM", "2 B big endian", "Text comment, trailing NULs trimmed before preview"],
                ["`FF D9`", "EOI", "none", "End of image; enumeration stops here"],
              ],
            },
            {
              type: "ul",
              items: [
                "Frame header fields: one byte of precision, two of height, two of width, one of component count, then three bytes per component (ID, sampling factor, quantisation table ID); the high nibble of the sampling byte is horizontal, the low nibble vertical.",
                "Frame headers are not limited to the three markers in the table: `FF C3`, `FF C5`–`FF C7`, `FF C9`–`FF CB` and `FF CD`–`FF CF` are parsed the same way (`FF C4` is DHT, and `FF C8` and `FF CC` are not frame headers).",
                "JFIF fields: a two-byte version shown as `1.02`, a one-byte density unit (0 none, 1 dpi, 2 dpcm), two-byte X and Y density, and one byte each of thumbnail width and height.",
                "Huffman table fields: table class and table ID share the first byte, and the symbol count is the sum of the following sixteen bytes, so a table is 17 bytes plus that count.",
                "A DQT header byte carries precision in its high nibble (0 = 8-bit, 1 = 16-bit) and the table ID in its low nibble; an unknown precision or a short payload stops table construction instead of emitting half a table.",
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
              text: "The root level of the tree is the segment sequence in file order, and every description reads \"`FF XX` · explanation\", or just the marker when there is nothing more to say:",
            },
            {
              type: "ul",
              items: [
                "SOI and EOI are two-byte segment nodes described as `FF D8` · Start of image and `FF D9` · End of image.",
                "An APP0 that matches JFIF is summarised as \"JFIF v1.02 · 300 × 300 dpi · 0 × 0 px\" and expands into five fields — JFIF version, density unit, X density, Y density, thumbnail size — each with its own offset and length.",
                "An APP1 that matches `Exif` is described as EXIF metadata and handed to the TIFF adapter, so IFD0, ExifIFD, the GPS IFD and their entries all appear; when the TIFF header is invalid the description says so instead of parsing on.",
                "An APP1 that starts with `http:/` is treated as XMP and previewed as XML text in the node panel, with no content sniffing.",
                "An SOF node reads like \"1600 × 1200 px · 8 bit · 3 components\" and expands into precision, height, width, component count, and one \"sampling 2×2 · quant table 0\" field per component.",
                "A DQT node says \"quantization tables: 2\"; each table expands into its raw 64 or 128 bytes.",
                "A DHT node says \"Huffman tables: 4\"; each table summarises as \"DC table · Symbol count: 12\" and expands into table class, table ID and symbol count.",
                "SOS has two children: Header for the scan header (including the colour component count) and Data for the compressed image bytes.",
                "A COM node's description is the comment text itself, trailing NULs removed.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How it differs from PNG and GIF",
          blocks: [
            {
              type: "p",
              text: "All three are a container plus image data, but they are self-describing to very different degrees. A JPEG segment length covers only the header and payload, and the scan data has no length field at all; every PNG chunk carries a 4-byte length and a 4-byte CRC so you always know how far to jump; GIF uses a one-byte block marker and a sub-block chain that ends on a zero-length block.",
            },
            {
              type: "ul",
              items: [
                "Signature strength: JPEG offers two bytes, `FF D8`, far weaker than the eight bytes of `89 50 4E 47 0D 0A 1A 0A`. When the segment chain does not hold, the tool refuses to build a misaligned tree.",
                "Lengths: JPEG uses a self-inclusive big-endian 2-byte length capped at 65535 bytes, and the scan data sits outside it; PNG uses a 4-byte length covering payload and CRC; GIF uses a 1-byte sub-block length of at most 255 bytes and expresses long payloads by chaining.",
                "Metadata: JPEG keeps EXIF in APP1, which is itself TIFF; PNG keeps it in an `eXIf` chunk, also TIFF; GIF has no structured metadata block, only comment and application extensions.",
                "Compression: JPEG is DCT plus Huffman or arithmetic coding, with quantisation and Huffman tables written in the file; PNG is deflate over filtered rows with a single method field; GIF is LZW with a minimum code size.",
                "Checksums: PNG validates every chunk with a CRC. JPEG and GIF have no built-in checksum, so damage only surfaces as a decode failure.",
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
                "No pixel decoding: the tree reports segments, tables and byte ranges, performs no inverse DCT and produces no image matrix.",
                "EXIF stops at IFDs and entries; individual tag semantics are not spelled out, and MakerNote is exposed as private bytes.",
                "Scan data is bounded by a probe budget: when the entropy-coded run is too large the scan times out, that SOS node stops at the end of the scan header, its description reads \"compressed data too large; length not computed\", and no further segments are enumerated.",
                "A short segment header, a length below 2, or a length past the end of file still produces a node marked truncated with a readable reason instead of an out-of-bounds error.",
                "A file without SOI is rejected outright rather than retried as TIFF or another format.",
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
                { page: "tool", label: "Upload a JPEG and expand it segment by segment" },
                { page: "png", label: "PNG structure: chunks and CRCs" },
                { page: "gif", label: "GIF structure: colour tables and per-frame images" },
                { page: "signature", label: "File signature (magic number) reference" },
              ],
            },
          ],
        },
      ],
    },
    png: {
      heading: "PNG file structure",
      lead: "PNG knows exactly one structural unit: the chunk. After an 8-byte signature, every chunk is a 4-byte length, a 4-byte type, the data and a 4-byte CRC — and even the image data is just several chunks of the same `IDAT` type. That regularity is what makes PNG the easiest image format to explain byte by byte.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "The signature is a fixed eight bytes: `89 50 4E 47 0D 0A 1A 0A`. The first four are `PNG` preceded by 0x89, whose top bit guards against 7-bit transfer channels; the last four are CR LF and the DOS EOF marker, included specifically so that text-mode transfers and editors mangle the file visibly. Everything after the signature is a chunk, all the way to `IEND`.",
            },
            {
              type: "p",
              text: "Reading chunks requires no guessing: read the 4-byte big-endian length L, read the 4-byte type, skip L bytes of data, then read the 4-byte CRC. The CRC covers type plus data and excludes the length field. The adapter treats validation as optional: chunks above 256 KB, or a run that exhausts the probe budget, skip the calculation entirely, and a mismatch is written into the description rather than rejecting the file.",
            },
            {
              type: "p",
              text: "`IHDR` must follow the signature and is the only mandatory first chunk. Its 13 bytes are width, height, bit depth, colour type, compression, filter and interlace, all resolved into readable values: colour type 0 grayscale, 2 truecolour, 3 indexed, 4 grayscale with alpha, 6 truecolour with alpha; compression and filtering define only 0; interlace 0 is none and 1 is Adam7. Indexed files carry their palette in `PLTE`, three bytes per colour.",
            },
            {
              type: "ul",
              items: [
                "There is usually more than one `IDAT`: encoders split the deflate stream into chunks, so the adapter aggregates consecutive ones into a single node and expands it into a per-chunk list.",
                "Text comes in three flavours: `tEXt` plain, `zTXt` compressed, and `iTXt` with a language tag and translated keyword.",
                "Of the colour chunks, `gAMA`, `cHRM`, `sRGB`, `iCCP` and `pHYs` describe colour and density, while `tRNS`, `sBIT` and `bKGD` describe transparency, significant bits and a suggested background.",
                "`tIME` carries a modification time and `eXIf` carries EXIF as a TIFF structure.",
              ],
            },
          ],
        },
        {
          id: "chunks",
          heading: "Chunk reference",
          blocks: [
            {
              type: "p",
              text: "Every chunk shares one envelope; only the type and the data layout differ. The table lists the chunks the adapter names and expands. Any other type still appears, with its data and CRC split into two byte nodes.",
            },
            {
              type: "table",
              columns: ["Chunk", "Length", "Data layout", "What the adapter reports"],
              rows: [
                ["`IHDR`", "13 B", "width 4 B, height 4 B, depth 1 B, colour 1 B, compression 1 B, filter 1 B, interlace 1 B", "Field nodes plus a summary of width × height · depth · colour type · interlace"],
                ["`PLTE`", "3N B", "one RGB triple per entry", "Colour count and per-entry `#RRGGBB`; a length that is not a multiple of three is stated as such"],
                ["`IDAT`", "variable", "deflate-compressed filtered scanlines", "Aggregate node with chunk count and total bytes, expanding into individual chunks"],
                ["`tRNS`", "1 / 2 / 6 / N B", "N alpha bytes for indexed, 2 B transparent gray, 6 B transparent RGB", "Per-entry fields; indexed entries also show the palette colour"],
                ["`sBIT`", "1–4 B", "one significant-bit byte per channel", "\"N bit → M levels\" conversion"],
                ["`bKGD`", "1 / 2 / 6 B", "index 1 B, gray 2 B, truecolour 6 B", "Suggested background colour"],
                ["`gAMA`", "4 B", "u32 fixed point divided by 100000", "Gamma to five decimals"],
                ["`cHRM`", "32 B", "eight u32 fixed-point values: white point and primaries", "Eight chromaticity fields"],
                ["`pHYs`", "9 B", "X density 4 B, Y density 4 B, unit 1 B", "Converted to dpi when the unit is 1, otherwise the raw numbers"],
                ["`tEXt` / `zTXt` / `iTXt`", "variable", "`tEXt`: keyword, `00`, text; `zTXt`: keyword, `00`, compression method, deflate data; `iTXt`: keyword, `00`, compression flag, method, language tag, `00`, translated keyword, `00`, text", "\"keyword: text\" preview; failures report the reason"],
                ["`eXIf`", "variable", "a complete TIFF structure", "Handed to the TIFF adapter for IFDs and entries"],
                ["`IEND`", "0 B", "none", "End of image data; enumeration stops"],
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
              text: "The first root node is Signature, described as `89 50 4E 47 0D 0A 1A 0A` · PNG file signature. Below it chunks appear in file order and carry their real type name — four ASCII letters such as `IHDR` or `IDAT`, or uppercase hex when the type bytes are not all letters — with \"CRC value missing\" or \"CRC mismatch\" appended when that is the case.",
            },
            {
              type: "ul",
              items: [
                "IHDR expands into width, height, bit depth, colour type, compression, filter and interlace, each with its real offset and byte range.",
                "PLTE expands into one node per colour whose description is the hex colour such as `#1E90FF`.",
                "IDAT is an aggregate node reading \"3 chunks aggregated, 61440 B total\"; each chunk inside expands into Data and CRC children.",
                "tEXt, zTXt and iTXt are text nodes described as \"Author: Jane\"; the node panel shows the full text. When a compressed chunk cannot be inflated, the node says so instead of showing a truncated string.",
                "tRNS, sBIT, bKGD, gAMA, cHRM and pHYs come from dedicated field builders: tRNS, sBIT and bKGD describe themselves with a one-line summary plus the byte count (for example \"Suggested background #000000 · 6 B\"), while gAMA, cHRM and pHYs show only the byte count (for example \"32 B\") and keep the values in their field nodes.",
                "eXIf expands straight into TIFF IFDs; when the TIFF header is invalid the description says so and the node falls back to raw bytes.",
                "Unknown chunk types still appear, described by their data length, expanding into Data and CRC byte nodes you can inspect as hex.",
                "A chunk whose length overruns the file is marked truncated with \"chunk length overruns the file, truncated\"; fewer than eight trailing bytes produce a node named Trailing.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How it relates to JPEG, GIF and APNG",
          blocks: [
            {
              type: "p",
              text: "PNG and GIF both think in palettes and blocks, but PNG aligns every chunk header on integer bytes and checksums it with a CRC, while GIF uses one-byte markers and a sub-block chain. PNG and JPEG both use big-endian length fields, yet a PNG length covers the whole chunk and always comes with a CRC, whereas JPEG's scan data has no length field at all.",
            },
            {
              type: "ul",
              items: [
                "Animated or static: APNG does not invent a new format. It adds `acTL` (frame count), `fcTL` (frame control) and `fdAT` (subsequent frame data) to a standard PNG, and the header stays `89 50 4E 47`. This site parses the chunk sequence as usual, so those chunks appear with their data lengths, but no animation is assembled.",
                "GIF puts animation parameters in the graphic control extension (delay, disposal, transparent index), which this site does expand field by field; APNG puts them in `fcTL`, which is only reported as an unknown chunk with its byte range.",
                "Transparency: PNG has both a real alpha channel and the legacy `tRNS` mechanism, GIF has a single transparent colour index, and JPEG has no notion of transparency.",
                "Compression: the PNG compression field allows only 0 (deflate) and the filter field only 0 (five adaptive row filters); JPEG carries its quantisation and Huffman tables in the file, which is how two same-size JPEGs can differ so much in quality.",
                "Colour: PNG can describe colour through `gAMA`, `cHRM`, `sRGB` or `iCCP`; GIF has one palette; BMP relies on bit-field masks plus the V4/V5 endpoint fields.",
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
                "No pixel decoding: `IDAT` reports the compressed offset and size only; nothing is inflated and no filtered scanline is reconstructed.",
                "CRCs are checked only below 256 KB of chunk data, and a mismatch is merely noted; larger chunks are skipped rather than flagged.",
                "`iCCP` yields only the profile name and a \"compressed profile\" note; the ICC internals stay unparsed. `sRGB` is translated into its rendering intent.",
                "APNG chunks such as `acTL`, `fcTL` and `fdAT` are handled as unknown chunks and shown as byte ranges, with no frame sequencing.",
                "A signature mismatch rejects the file; the bytes are not retried as GIF or BMP.",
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
                { page: "tool", label: "Upload a PNG and expand it chunk by chunk" },
                { page: "jpeg", label: "JPEG structure: the marker segment chain" },
                { page: "gif", label: "GIF structure: colour tables and per-frame images" },
                { page: "signature", label: "File signature (magic number) reference" },
              ],
            },
          ],
        },
      ],
    },
    gif: {
      heading: "GIF file structure",
      lead: "GIF is one of the few image containers that stores animation in the format itself. There is no single image header: the logical screen descriptor declares a canvas, then image descriptors paste frames onto it. Each frame may bring its own local colour table, its own delay and its own disposal method, which is exactly why the same GIF can look different in different players.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "A GIF opens with a six-byte version string, and only two values are legal: `GIF87a` and `GIF89a` (`47 49 46 38 37 61` and `47 49 46 38 39 61`). Next comes the seven-byte logical screen descriptor: a 2-byte canvas width, a 2-byte canvas height, a 1-byte packed field, a 1-byte background colour index and a 1-byte pixel aspect ratio. Every multi-byte integer is little endian — the opposite of JPEG and PNG.",
            },
            {
              type: "p",
              text: "The packed byte carries four things at once: its top bit says whether a global colour table exists, its low three bits size that table, the next three bits give colour resolution, and bit 4 is the sort flag. The size formula is `2 << (low three bits)`, so the table tops out at 256 colours. An aspect ratio of 0 means unspecified; anything else resolves as `(value + 15) / 64`.",
            },
            {
              type: "p",
              text: "After the descriptor comes a loop of blocks: `0x2C` starts an image descriptor, `0x21` starts an extension, `0x3B` ends the file. An image descriptor begins with `0x2C` and is followed by nine fixed bytes (left, top, width and height as 2-byte values, plus one packed byte), optionally a local colour table, then a 1-byte LZW minimum code size and a sub-block chain. Each sub-block starts with a one-byte length and a length of zero terminates the chain, which is how GIF expresses payloads larger than 255 bytes.",
            },
            {
              type: "ul",
              items: [
                "The graphic control extension (`0x21 0xF9`) is what makes animation work: the delay is in hundredths of a second and the disposal method decides whether to restore the background or the previous frame afterwards.",
                "An application extension (`0x21 0xFF`) begins with an eight-byte identifier and a three-byte authentication code; `NETSCAPE2.0` carries the loop count in a following sub-block.",
                "A comment extension (`0x21 0xFE`) is plain text and may appear anywhere in the file.",
                "A plain text extension (`0x21 0x01`) describes a monospaced character grid with foreground and background colour indices.",
              ],
            },
          ],
        },
        {
          id: "blocks",
          heading: "Block reference",
          blocks: [
            {
              type: "p",
              text: "The table follows the adapter's real parse order: header and screen descriptor first, then the global colour table, then image descriptors and extensions in the order they appear, and finally the trailer.",
            },
            {
              type: "table",
              columns: ["Block", "Length", "Data layout", "What the adapter reports"],
              rows: [
                ["Header", "6 B", "`GIF87a` / `GIF89a`", "Version string plus \"· GIF header\""],
                ["Logical Screen Descriptor", "7 B", "width 2 B, height 2 B, packed 1 B, background index 1 B, aspect 1 B", "Canvas size, global table presence, colour count, colour resolution, sort flag, background index, aspect ratio"],
                ["Global Color Table", "3N B", "one RGB triple per entry", "Colour count and per-entry colours"],
                ["Image Descriptor", "`0x2C` + 9 B", "left 2 B, top 2 B, width 2 B, height 2 B, packed 1 B", "Frame position and size on the canvas, plus interlace and local-table flags"],
                ["Local Color Table", "3N B", "same layout as the global table", "Colour count; marked truncated when the declared entries exceed the remaining bytes"],
                ["Image Data", "variable", "1 B LZW minimum code size + sub-block chain", "\"LZW minimum code size N · M sub-blocks, K B total\", expanding into individual sub-blocks"],
                ["Graphic Control Extension", "8 B", "`0x21 0xF9`, block size 1 B, packed 1 B, delay 2 B, transparent index 1 B, terminator 1 B", "Delay in seconds, disposal method, transparency flag and index"],
                ["Comment Extension", "variable", "sub-block chain", "Comment text preview"],
                ["Application Extension", "≥11 B", "identifier 8 B, auth code 3 B, sub-block chain", "Identifier and auth code, plus \"Loops: N\" or \"Loops: infinite\" for `NETSCAPE2.0`"],
                ["Plain Text Extension", "1 B block size + 12 B fixed fields + sub-blocks", "`0x21 0x01`, block size 1 B (=12), grid left/top/width/height as 2 B each, cell width and height 1 B each, foreground and background indices 1 B each", "\"N × M text grid\""],
                ["Trailer", "1 B", "`0x3B`", "\"`0x3B` · GIF trailer\"; enumeration stops here"],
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
              text: "GIF goes deeper than anything else on this list: the root level is the block sequence, an image descriptor is itself a container, and expanding it yields both fields and children — up to four levels of clicking.",
            },
            {
              type: "ul",
              items: [
                "The Header node reads \"GIF89a · GIF header\" and the logical screen descriptor reads \"640 × 480 · Background colour index 0 · Global color table: 256 colors\".",
                "The screen descriptor expands into width, height, global colour table, colour resolution, sort order, colour table size, background colour index and pixel aspect ratio — four of which read different bits of the same byte.",
                "Every image descriptor is a node called Image 1, Image 2 and so on, described as \"0,0 · 640 × 480 · Interlaced · Local color table\".",
                "Inside, it first lists left, top, width, height, local colour table, interlaced and colour table size, then adds Local Color Table and Image Data children when present.",
                "Image Data expands into one node per sub-block; each node's range includes the one-byte length prefix, so the size column matches the real bytes in the file.",
                "A graphic control extension expands into disposal method, user input, transparency flag, delay and transparent colour index, and its description reads like \"Delay 0.10 s · Disposal method Restore background color · Transparent color index 5\".",
                "An application extension states the loop count: \"Loops: infinite\" when `NETSCAPE2.0` reports zero, otherwise \"Loops: 12\".",
                "A comment extension is a comment node and the node panel shows the concatenated text.",
                "An unrecognised block marker produces a node named Unknown reading \"`0x??` · Unknown block marker (truncated)\", and enumeration stops rather than guessing boundaries.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How it differs from PNG and JPEG",
          blocks: [
            {
              type: "p",
              text: "GIF, PNG and JPEG all hold images, but only GIF has frames in its native structure. PNG needs the private APNG chunks for animation, and JPEG has no multi-frame notion at all (aside from rare concatenated variants such as MPO, which this site does not parse).",
            },
            {
              type: "ul",
              items: [
                "Endianness: GIF and BMP are little endian while JPEG and PNG are big endian, so the same hex value assembles into opposite byte orders in GIF and PNG.",
                "Length expression: a GIF sub-block length is a single byte, at most 255 bytes, so anything longer is chained; PNG uses a 4-byte length reaching 2 GB per chunk; JPEG uses a 2-byte segment length that does not govern the scan data at all.",
                "Palettes: GIF has one global table plus an optional local table per frame, three bytes per colour; PNG's `PLTE` exists only for indexed files and can be paired with `tRNS` for per-index alpha; BMP stores four bytes per entry — three in the 12-byte OS/2 1.x header, with the fourth byte reserved elsewhere.",
                "Transparency: a GIF transparency is one colour index, effectively on or off; PNG has a real alpha channel; JPEG has none.",
                "Animation parameters: GIF keeps them per frame in the graphic control extension with hundredths-of-a-second delays; APNG keeps them in `fcTL`, which this site shows as an ordinary chunk without interpreting the animation.",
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
                "No LZW decoding: image data reports the minimum code size, sub-block count and total bytes, and expands into raw byte ranges without reconstructing the index bitmap.",
                "No compositing: even with frame positions, sizes, delays and disposal methods all listed, the tree renders no animation; playback is left to the browser preview.",
                "Sub-block scanning is bounded by a probe budget: past the limit the node reads \"too many sub-blocks; length not computed (truncated)\" and parsing stops there.",
                "The plain text extension yields only a grid size and is never treated as displayable text; an application extension reports its identifier and authentication code, a loop count is read only when a sub-block starts with `01` (the `NETSCAPE2.0` convention), and the remaining sub-blocks stay byte ranges.",
                "A header that is neither `GIF87a` nor `GIF89a` rejects the file instead of retrying it as PNG or BMP.",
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
                { page: "tool", label: "Upload a GIF and step through its frames" },
                { page: "png", label: "PNG structure: chunks and CRCs" },
                { page: "bmp", label: "BMP structure: DIB headers and bit depth" },
                { page: "signature", label: "File signature (magic number) reference" },
              ],
            },
          ],
        },
      ],
    },
    bmp: {
      heading: "BMP file structure",
      lead: "BMP writes almost everything about how to read its pixels into the headers: a 14-byte file header gives the pixel offset, and the DIB header that follows declares its own length in its first field, which decides which fields come next. Bit depth, compression, palette, bit-field masks and colour space are all readable there, while the pixel area itself is usually just bytes in a row.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "A BMP is two headers plus three optional sections. The first 14 bytes are `BITMAPFILEHEADER`: the two-byte `42 4D` (`BM`) type, a 4-byte file size, two 2-byte reserved fields and a 4-byte pixel-data offset. The DIB header starting at offset 14 begins with its own byte length, and that number is precisely how the adapter dispatches between BITMAPCOREHEADER, the OS/2 headers and V2 through V5 instead of guessing a version.",
            },
            {
              type: "p",
              text: "A length inside the header buys BMP enormous compatibility, and it also forks the field layout. The 12-byte OS/2 1.x header stores width and height as unsigned 16-bit values and has no compression field; the 16- and 64-byte OS/2 2.x headers and the 40-byte-and-larger Windows headers all store signed 32-bit values and all expose bit depth and compression. Only headers of 40 bytes and up go on to read the image size, the resolution and the palette counts, and only they annotate a negative height as \"N px · top-down\".",
            },
            {
              type: "p",
              text: "What follows the headers depends on bit depth and compression: bit-field masks first (headers of 52 bytes and up keep them inside the header from +40; the 40-byte V1 header appends 12 or 16 bytes after it, and only for BI_BITFIELDS and BI_ALPHABITFIELDS), then a colour table (only at low bit depths or when the header declares entries), then pixel data. The adapter reports the pixel area by offset and size only, but for BI_RGB it computes the row stride as `((width × depth + 31) / 32) × 4` and compares the expected total against the bytes actually present, noting any difference.",
            },
            {
              type: "ul",
              items: [
                "Palette entries are three bytes (OS/2 1.x header) or four bytes (every other header), ordered B, G, R, and displayed as `#RRGGBB`.",
                "The V4 and V5 headers add a colour-space identifier, nine CIEXYZ endpoints and three gamma values; V5 adds the rendering intent plus the ICC profile offset and size.",
                "For BI_JPEG and BI_PNG the pixel area is a complete image of another format, and the adapter checks its signature so the node panel can preview it directly.",
                "When the declared file size is smaller than the real file, the extra bytes get their own Trailing node.",
              ],
            },
          ],
        },
        {
          id: "headers",
          heading: "Header reference",
          blocks: [
            {
              type: "p",
              text: "The offsets below are measured from the start of the file. DIB fields are given as an offset from the start of the DIB header, because that header always begins at 14 while its internal positions shift with its length.",
            },
            {
              type: "table",
              columns: ["Structure", "Length", "Notes"],
              rows: [
                ["File Header", "14 B", "`Type` (`BM`), `File Size`, `Reserved 1`, `Reserved 2`, `Data Offset`"],
                ["DIB Header · Header Size", "4 B", "12 / 16 / 40 / 52 / 56 / 64 / 108 / 124, mapping to OS/2 1.x, the short OS/2 2.x header, V1, V2, V3, OS/2 2.x, V4 and V5"],
                ["Width / height", "2 B or 4 B", "u16 in the 12-byte header; i32 in the 16- and 64-byte OS/2 headers and from 40 bytes up; only headers of 40 bytes and up label a negative height as top-down"],
                ["Planes / bit depth", "2 B each", "Depth 1 / 4 / 8 / 16 / 24 / 32, i.e. 2-colour, 16-colour and 256-colour palettes, then high colour, truecolour and truecolour with alpha"],
                ["Compression", "4 B", "0 BI_RGB, 1 BI_RLE8, 2 BI_RLE4, 3 BI_BITFIELDS, 4 BI_JPEG, 5 BI_PNG, 6 BI_ALPHABITFIELDS, plus the 11–13 CMYK variants"],
                ["Image size", "4 B", "Compressed pixel byte count; 0 means undeclared"],
                ["Horizontal / vertical resolution", "4 B each", "Pixels per metre, not dpi"],
                ["Palette entries / important colours", "4 B each", "A palette count of 0 is inferred from bit depth: 2, 16 or 256 entries"],
                ["Colour space (V4/V5)", "4 B", "`LCS_CALIBRATED_RGB`, `sRGB`, `LCS_WINDOWS_COLOR_SPACE`, `PROFILE_LINKED`"],
                ["CIEXYZ endpoints (V4/V5)", "36 B", "Three s15Fixed16 endpoints each for red, green and blue — nine fields"],
                ["Gamma (V4/V5)", "12 B", "Three gamma values divided by 10000 for display"],
                ["Rendering intent / ICC profile (V5)", "4 B each", "Rendering intent 4 B; the ICC profile offset and the profile size are one 4-byte field each (a size of 0 shows \"None\")"],
                ["Bit Masks", "12 B or 16 B", "R/G/B (plus A) masks shown as `0x00FF0000` · shift 16 · 8 bits; headers of 52 bytes and up keep them inside the header from +40, and only the 40-byte V1 header adds a separate 12 or 16 B area"],
                ["Color Table", "3N or 4N B", "Per-entry colours, with the entry count clamped to the file size"],
                ["Pixel Data", "variable", "Offset and size only; BI_RGB adds the row stride"],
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
              text: "The root node is simply called BMP and its description is a summary such as \"1920 × 1080 px · 24 bit · truecolor · BI_RGB · uncompressed\". Below it come File Header, DIB Header, Bit Masks, Color Table, Pixel Data and Trailing in that order, and any section the file does not have is simply absent.",
            },
            {
              type: "ul",
              items: [
                "File Header reads \"14 B · BITMAPFILEHEADER\" and expands into Type, File Size, Reserved 1, Reserved 2 and Data Offset; when the declared size differs from the real one the value column says so explicitly.",
                "DIB Header reads as the header version plus depth and compression, for instance \"BITMAPINFOHEADER · 24 bit · BI_RGB · uncompressed\", and expands into the header size plus the fields above.",
                "Bit Masks summarises the R/G/B/A masks on one line, each with its hex value, shift and bit width, and expands into Red Mask, Green Mask and Blue Mask, plus Alpha Mask in headers of 56 bytes and up.",
                "Color Table reads \"256 colors · 4 B each\" and expands into per-entry colour nodes whose description is the hex colour.",
                "Pixel Data states the depth and compression and, for BI_RGB, the row stride, e.g. \"rows aligned to 2880 B\"; a size that disagrees with the declared dimensions adds the expected byte count.",
                "For BI_JPEG and BI_PNG the Pixel Data node notes that an embedded JPEG or PNG can be previewed in the node panel, and the panel renders it.",
                "Trailing reads \"extra data beyond the declared size (possibly ICC or additional info)\", which explains why the file is longer than the header claims.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "Bit depth, compression and neighbouring formats",
          blocks: [
            {
              type: "p",
              text: "In BMP the bit depth is not just how many bits a pixel takes: it also decides whether a palette exists, how each row is padded, and whether bit-field masks appear at all. That contrasts with PNG, which splits the same information across bit depth and colour type.",
            },
            {
              type: "ul",
              items: [
                "1, 4 and 8 bits always come with a palette and each pixel stores an index; 16-bit is high colour, usually split into R/G/B by BI_BITFIELDS masks; 24-bit stores B, G, R bytes directly; the fourth byte of a 32-bit pixel is usually treated as alpha (the label follows the bit depth, and the pixels themselves are not inspected).",
                "Compression changes the parse path: BI_RGB is uncompressed, so the adapter can compute the expected byte count; BI_RLE8 and BI_RLE4 are run-length coded, so only the image-size field bounds the data; BI_JPEG and BI_PNG wrap a complete file of another format.",
                "Against PNG: PNG checksums every chunk and compresses with deflate, BMP does neither; PNG chooses a row filter per row, BMP pads every row to a 4-byte boundary, which is why a 24-bit image of odd width ends each row with padding bytes.",
                "Against GIF: both are little endian and palette-based, but GIF entries are three bytes with at most 256 colours, while BMP entries are four bytes (three in the 12-byte OS/2 1.x header, with the fourth byte reserved elsewhere) and the count comes from a header field.",
                "Against JPEG: BMP's own compression is run-length coding only, never DCT, so a BMP of the same size is usually far larger; JPEG writes its quantisation and Huffman tables in the file while BMP has no coding parameter tables at all.",
                "OS/2 versus Windows comes down to the DIB header length: the 12-byte header has no compression field, and the 16- and 64-byte OS/2 headers share the field order of the first part of the 40-byte header. The adapter reads both layouts accordingly.",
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
                "No pixel decoding: Pixel Data reports offset and size and shows hex (only the embedded BI_JPEG / BI_PNG image can be previewed); the BI_RGB row calculation only checks byte counts and never reads colour values.",
                "RLE data is not expanded into a run list; BI_RLE8 and BI_RLE4 are only named in the compression field.",
                "The ICC profile is reported as offset and size without parsing the profile internals, and colour space translates only the four known values, leaving others as hex.",
                "A DIB header shorter than 12 bytes or longer than 4096 is treated as invalid: only the File Header and one DIB Header node appear, stating that the length is invalid and that parsing cannot continue, so no palette or pixel range is guessed.",
                "A signature other than `BM` rejects the file instead of re-reading it as another bitmap format.",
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
                { page: "tool", label: "Upload a BMP and compare headers with the pixel range" },
                { page: "png", label: "PNG structure: chunks and CRCs" },
                { page: "gif", label: "GIF structure: colour tables and per-frame images" },
                { page: "jpeg", label: "JPEG structure: the marker segment chain" },
              ],
            },
          ],
        },
      ],
    },
  },
}
