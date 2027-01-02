/**
 * 格式介绍页正文数据：TIFF、CRW（中英各一份）。
 *
 * 与其他 `formats-*.ts` 一样是「纯数据」：不 import React / 浏览器 API，
 * `vite.config.ts` 会在 Node 侧直接 import 它生成 `<noscript>` 静态正文。
 *
 * 事实来源（只写适配器真正实现的节点、字段、偏移与长度）：
 * - `backend/app/structure/adapters/tiff.py`：8 字节文件头、魔数 42 / 43、IFD 链与
 *   12 字节条目、类型码 1–13 与单元素宽度、子 IFD 标签 0x8769 / 0x8825 / 0xA005、
 *   条带 0x0111 + 0x0117、瓦片 0x0144 + 0x0145、条目预览 8 个元素与取值上限、
 *   每层 100 个子项与 80 ms / 1.2 s 探测预算；
 * - `backend/app/structure/adapters/crw.py`：26 字节 CIFF 头、`HEAPCCDR` / `HEAPJPGM`、
 *   堆区末尾 4 字节的目录偏移、2 字节记录数 + 每条 10 字节、标签位 0x4000 / 0x8000 /
 *   类型位 0x28·0x30、深度上限 8 与单层 2000 条、记录名表与已解析记录；
 * - `cr2.py` 复用 `tiff` 的部分（IFD 链、条目、条带），用于说明 CR2 与 TIFF 的关系；
 * - `registry.py` 的 signatures / extensions、`file_service.py` 的内容检测
 *   （filetype + 文本嗅探，只读开头 8 KB）；
 * - `jpeg.py` APP1（`Exif\0\0` 之后接 `tiff.context`）与 `png.py` 的 `eXIf` 块，
 *   用于说明 EXIF 与 TIFF 的复用关系。
 */

// 与 `formats.ts` 一致：相对导入带扩展名，Node 侧的 nodenext 解析才能通过。
import type { FormatFamilyContent } from "./formats-types.ts"

export const RAW_FORMATS: FormatFamilyContent = {
  zh: {
    tiff: {
      heading: "TIFF 文件结构：IFD 索引与条目",
      lead: "TIFF 不按顺序堆放字段，而是把每个字段写成一条 12 字节的索引记录，再用偏移把这些记录串成 IFD 链。看懂这一层，EXIF、CR2、DNG 以及 PNG 的 eXIf 块全都变成同一套东西。",
      sections: [
        {
          id: "index",
          heading: "这是什么：一套用偏移搭起来的索引",
          blocks: [
            {
              type: "p",
              text: "TIFF 6.0 的做法是把「数据在哪」和「数据是什么」分开：文件头只交代字节序与第一个索引块的位置，之后每一段元数据都是一个 IFD（Image File Directory），逐条写明标签号、数据类型、元素个数与值的存放位置。所以读一份 TIFF 不是顺序扫描，而是跟着偏移跳。",
            },
            {
              type: "p",
              text: "值的存放只有两种情形：类型宽度乘上元素个数不超过 4 字节时，值直接塞进条目末尾的 4 个字节里；超过 4 字节时，这 4 个字节改放一个相对文件开头的偏移。同一份文件里两种情形一定同时出现——一边是内联的 1 字节版本号，一边是指向几百 KB XMP 的偏移，而判断依据只有那个乘积。",
            },
            {
              type: "p",
              text: "值得单独拆开看的原因，是这套机制跑得比 .tif 扩展名远得多：EXIF 本身就是一份 TIFF 结构，CR2 是 TIFF 加一个私有 IFD，DNG 是它的子集，JPEG 的 APP1 段与 PNG 的 eXIf 块里装的也是它。把 IFD、条目、条带这三件事认清楚，几十种格式的元数据部分就不再是新东西。",
            },
            {
              type: "ul",
              items: [
                "文件头定长 8 字节：偏移 4 处的 32 位整数就是第一个 IFD 的位置。",
                "一个 IFD 是「2 字节条目数 + 每条 12 字节 + 4 字节下一个 IFD 偏移」的定形表。",
                "值超过 4 字节时，条目里放的是从 TIFF 头起点算起的绝对偏移：独立文件里就是文件开头，嵌在 JPEG APP1 或 PNG eXIf 里则是段内 TIFF 头的起点。",
                "像素数据不在任何 IFD 里，条带与瓦片标签只描述文件其它位置的字节区间。",
              ],
            },
          ],
        },
        {
          id: "header",
          heading: "文件头字段（8 字节）",
          blocks: [
            {
              type: "p",
              text: "前两个字节决定后面所有多字节整数怎么读：工具按它们选小端或大端读取器，而不是先假定小端。字节序标记与紧随其后的魔数对不上时，直接判为「不是有效的 TIFF 文件」，不会用错的字节序硬解出一屏假标签。",
            },
            {
              type: "table",
              columns: ["字段", "偏移", "长度", "取值 / 含义"],
              rows: [
                [
                  "字节序",
                  "0",
                  "2 B",
                  "`49 49`（`II`，小端）/ `4D 4D`（`MM`，大端）",
                ],
                [
                  "魔数",
                  "2",
                  "2 B",
                  "`2A 00` 或 `00 2A`，即 42；写成 43 则是 BigTIFF",
                ],
                [
                  "IFD0 偏移",
                  "4",
                  "4 B",
                  "第一个 IFD 相对文件开头的绝对偏移",
                ],
              ],
            },
            {
              type: "p",
              text: "文件头节点还带一句现成的摘要，形如「小端 · TIFF 6.0，IFD0 @ 0x…」。BigTIFF 用魔数 43 报名，本站在文件头这一步就能认出来，但只给一句「只支持 TIFF 6.0」的说明，不会把 64 位偏移当成 32 位继续往下读。",
            },
          ],
        },
        {
          id: "ifd",
          heading: "结构单元：IFD 与 12 字节条目",
          blocks: [
            {
              type: "p",
              text: "IFD 是一张形状固定的表：开头 2 字节给条目数，随后每条 12 字节，条目区之后 4 字节给下一个 IFD 的偏移，0 表示链到此结束。命名也跟着链走：主链第一个叫 IFD0，下一个叫 IFD1，依次递增；子 IFD 自己的 next 指针产出的节点会在名字后面加「(next)」，免得和主链页码撞在一起。",
            },
            {
              type: "table",
              columns: ["字段", "长度", "说明"],
              rows: [
                ["Entry count", "2 B", "本 IFD 的条目数；实际可容纳数按段剩余字节算，超出部分按截断处理"],
                [
                  "Tag",
                  "2 B",
                  "标签号决定含义：0x0100 宽、0x0101 高、0x0103 压缩、0x0111 条带偏移、0x0117 条带字节数、0x0144 瓦片偏移、0x0145 瓦片字节数",
                ],
                ["Type", "2 B", "数据类型码，1–13，决定单元素字节数"],
                ["Count", "4 B", "元素个数"],
                [
                  "Value / Offset",
                  "4 B",
                  "类型宽度 × 个数 ≤ 4 B 时内联，否则为相对文件开头的偏移",
                ],
                ["Next IFD", "4 B", "下一个 IFD 的偏移，0 结束链"],
              ],
            },
            {
              type: "table",
              columns: ["类型码", "名称", "单元素字节"],
              rows: [
                ["1", "BYTE", "1"],
                ["2", "ASCII", "1"],
                ["3", "SHORT", "2"],
                ["4", "LONG", "4"],
                ["5", "RATIONAL", "8"],
                ["6", "SBYTE", "1"],
                ["7", "UNDEFINED", "1"],
                ["8", "SSHORT", "2"],
                ["9", "SLONG", "4"],
                ["10", "SRATIONAL", "8"],
                ["11", "FLOAT", "4"],
                ["12", "DFLOAT", "8"],
                ["13", "IFD", "4"],
              ],
            },
            {
              type: "ul",
              items: [
                "0x8769 ExifIFD、0x8825 GPS IFD、0xA005 Interop IFD 是子 IFD，各自展开成节点；子 IFD 先展开，队列随后才回到主链的下一页。",
                "条带用 0x0111 给偏移、0x0117 给字节数；瓦片用 0x0144 配 0x0145。两组都必须成对，缺字节数标签时只能标「长度未知」。",
                "类型码落在 1–13 之外时算不出总长，工具只保留条目内联的那 4 个字节并标记截断，不会按错误的宽度一路读下去。",
                "访问过的 IFD 偏移会被记住：偏移重复或成环时产出「已跳过」节点，展开不会无限循环。",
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
              text: "上传一份 .tif 之后，根层第一个节点是文件头，往后是 IFD 链。每次只返回目标节点的一层子项，所以展开哪一级，才真的读那一级。",
            },
            {
              type: "ul",
              items: [
                "TIFF Header：8 个字节的 Hex，描述给出「小端 / 大端 · TIFF 6.0，IFD0 @ 0x…」。",
                "IFD0 / IFD1 / ExifIFD / GPS IFD / Interop IFD：描述形如「12 个条目 · 4000 × 3000 · JPEG · 8 条带」，宽高、压缩方式与条带、瓦片数都是从条目里现算的。",
                "条目节点用标签号命名，例如 `0x0100`，描述形如「ImageWidth: LONG ×1 = 4000」；值放不进条目时描述里补 `@ 0x…`，指针越界再补「越界」。",
                "展开条目得到 Tag 与 Value 两个字节节点：Tag 覆盖条目前 8 个字节，Value 覆盖值所在区间；标签 700 的 XMP 直接按 XML 文本预览，其余只给 Hex。",
                "条带偏移条目下面会多出 Strip 0、Strip 1…… 数据节点，字节数取自配套标签；瓦片同理给 Tile 0 起。",
                "值按类型格式化：ASCII 去掉尾零后加引号，SHORT 与 LONG 列整数，RATIONAL 折成两位小数（分母为 0 时原样写成 0 分母），UNDEFINED 给大写十六进制；预览最多 8 个元素，溢出用省略号表示，完整值在节点框里按需取。",
                "枚举型标签补一层含义（压缩方式、方向、闪光灯等）；GPS 经纬度折成度分秒并带半球参考，海拔补单位，EXIF 日期统一成「年-月-日 时:分:秒」，Windows XP* 文本按 UTF-16LE 解成标题、主题、作者、关键词、注释。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与 CR2、DNG、ARW、NEF 的差异",
          blocks: [
            {
              type: "p",
              text: "TIFF 派生的 RAW 共用同一套 IFD 容器：CR2 是佳能的 TIFF 扩展，DNG、ARW、NEF 分别是 Adobe、索尼与尼康在同一容器上加私有标签得到的格式，目录机制与条目格式都直接沿用 TIFF，差别只在标签含义与分流依据。",
            },
            {
              type: "table",
              columns: ["格式", "容器", "头部特征", "结构单元"],
              rows: [
                [
                  "TIFF",
                  "TIFF 6.0",
                  "`II 2A 00` / `MM 00 2A` 后接 IFD0 偏移",
                  "IFD 链与 12 字节条目",
                ],
                [
                  { text: "CR2", page: "cr2" },
                  "TIFF 6.0 + CR2 扩展",
                  "前 8 字节的布局同 TIFF（IFD0 固定在 0x10）；偏移 8 起是 `CR`、版本与 RAW IFD 偏移",
                  "IFD 链 + 私有 RAW IFD",
                ],
                [
                  { text: "DNG", page: "dng" },
                  "TIFF 6.0 + DNG 标签",
                  "前 8 字节同 TIFF，且 IFD0 有 0xC612",
                  "IFD 链 + SubIFD",
                ],
                [
                  { text: "ARW", page: "arw" },
                  "TIFF 6.0 + 索尼标签",
                  "前 8 字节同 TIFF，且 IFD0 的相机厂商含 SONY",
                  "IFD 链 + SubIFD，SR2 私有数据与 MakerNote",
                ],
                [
                  { text: "NEF", page: "nef" },
                  "TIFF 6.0 + 尼康标签",
                  "前 8 字节同 TIFF，且 IFD0 的相机厂商含 NIKON",
                  "IFD 链 + SubIFD，MakerNote 与镜头数据",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "扩展名决定走哪条适配器：.tif / .tiff 走 TIFF，.cr2 / .dng / .arw / .nef 在内容检测为 TIFF 族时走各自的适配器。把 .dng 改名成 .tif，SubIFD 就不再展开，DNG 版本与唯一机型也不会出现在文件头里。",
                "分流依据各不相同：TIFF 与 CR2 看扩展名加签名（CR2 在偏移 8 处还要求 `CR`），DNG 要求 IFD0 里有 0xC612，ARW / NEF 要求相机厂商含 SONY / NIKON，所以必须扩展名与内容检测一起看。",
                "JPEG 的 EXIF 就住在这套结构里：APP1 段以 Exif 六字节标识开头，之后是一份完整的 TIFF 头与 IFD，工具在段边界内直接复用同一个读取器；PNG 的 eXIf 块同理。所以同一台相机的元数据在 JPEG、TIFF、PNG 里长得一模一样。",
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
                "BigTIFF（魔数 43、64 位偏移）只识别不解析，给出可读提示而不是错误的结构。",
                "MakerNote（0x927C）按 UNDEFINED 给 Hex，不在结构树里按厂商 IFD 逐字段展开。",
                "像素不解码：条带与瓦片只给偏移、字节数、区间预览与 Hex，不做 TIFF 渲染。",
                "SubIFDs（0x014A）当普通 LONG 数组列出，不自动递归成子 IFD 节点。",
                "为避免超大文件拖死首屏，每层最多返回 100 个子项，其余按分页续取；整次请求的探测预算为 1.2 s（单个子项 80 ms）。条目预览最多 8 个元素，完整值上限 20 万字符。",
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
                { page: "tool", label: "上传 TIFF，在结构树里展开 IFD 与条带" },
                { page: "cr2", label: "CR2 文件结构：TIFF 容器与私有 IFD" },
                { page: "crw", label: "CRW 文件结构：CIFF 堆与目录" },
                { page: "jpeg", label: "JPEG 文件结构：段链与 APP1 里的 EXIF" },
              ],
            },
          ],
        },
      ],
    },
    crw: {
      heading: "CRW 文件结构：CIFF 堆与目录",
      lead: "CRW 是佳能早期 RAW 使用的 CIFF 容器，和 TIFF 没有关系：26 字节文件头之后是一整块堆区，堆区最后 4 个字节告诉你目录在哪，目录里每条记录再用「标签 + 长度 + 偏移」指向自己的数据。整份文件更像一个小型归档，而不是一张索引表。",
      sections: [
        {
          id: "heap",
          heading: "这是什么：堆加目录，不是索引表",
          blocks: [
            {
              type: "p",
              text: "CIFF 把文件切成「头」和「堆」两段。头固定 26 字节，说明自己是 CIFF 以及堆区从哪里开始；堆区没有全局索引，只在最后 4 个字节写着根目录相对堆起点的偏移。目录是一张表：2 字节记录数，随后每条 10 字节。一条记录要么指向堆里的一段数据（给长度与偏移），要么把值直接内联在目录条目自己身上。",
            },
            {
              type: "p",
              text: "和 TIFF 的差别不只是字节序。TIFF 的条目是类型化的 12 字节记录，值偏移相对文件开头；CIFF 的目录记录是 10 字节，偏移相对当前堆块起点，类型信息藏在标签高位里。子目录又是一块独立的堆（同样在末尾 4 字节给出自己的目录偏移），所以这里的「展开」是一层层进堆，而不是跟着一条链往下走。",
            },
            {
              type: "p",
              text: "它值得单独拆开看，是因为记录比同期的 TIFF 标签更直白：一条 0x1810 里就放着图像宽高、旋转与位深，不用查标签表；而 0x2007 与 0x2008 两条记录本身就装着内嵌的 JPEG 原图和缩略图，这也是本站能给你出预览图的原因。",
            },
          ],
        },
        {
          id: "header",
          heading: "文件头字段（26 字节）",
          blocks: [
            {
              type: "p",
              text: "头长度不是猜的，而是写在偏移 2 的 4 个字节里。工具要求它至少 26 且小于文件长度，两个条件有一个不成立就报「CIFF 头长度不合理」，因为长度一旦算错，后面每个偏移都会指向噪音。",
            },
            {
              type: "table",
              columns: ["字段", "偏移", "长度", "取值 / 含义"],
              rows: [
                ["签名", "0", "2 B", "`49 49`（`II`），CIFF 沿用了 TIFF 的小端标记"],
                [
                  "头长度",
                  "2",
                  "4 B",
                  "固定 26（`1A 00 00 00`），堆区从这里开始",
                ],
                [
                  "容器标记",
                  "6",
                  "8 B",
                  "`HEAPCCDR`；JPEG 变体是 `HEAPJPGM`",
                ],
                [
                  "根目录指针",
                  "堆区末尾",
                  "4 B",
                  "目录相对堆起点的偏移，根堆与每个子堆都用这一条规则",
                ],
              ],
            },
            {
              type: "p",
              text: "把目录指针放在堆区最后 4 个字节而不是文件头里，正是 CIFF 能递归的原因：不管根堆还是子堆，末尾都是「本块目录在哪」。工具读根目录时把堆起点取成头长度，读子目录时把堆起点取成父记录给出的偏移。",
            },
          ],
        },
        {
          id: "records",
          heading: "结构单元：目录与 10 字节记录",
          blocks: [
            {
              type: "p",
              text: "目录开头的 2 字节声明记录数，但工具不会无条件相信它：实际可容纳的条目数是「堆尾减目录位置再减 2，除以 10」。声明数大于可容纳数时按可容纳数展开，并在父节点上标「截断」。",
            },
            {
              type: "table",
              columns: ["字段", "偏移", "长度", "说明"],
              rows: [
                [
                  "标签",
                  "0",
                  "2 B",
                  "高两位是标志：0x4000 值内联、0x8000 条目损坏；其余是标签号，类型位为 (tag >> 8) & 0x38",
                ],
                ["长度", "2", "4 B", "数据字节数；内联记录的值占「长度 + 偏移」这 8 个字节"],
                ["偏移", "6", "4 B", "相对当前堆起点的偏移"],
              ],
            },
            {
              type: "ul",
              items: [
                "标签位 0x8000 置位说明这条记录本身不可信（写坏了或被截断），工具只产出一个截断节点，不再往下读。",
                "0x4000 置位表示值就在目录条目里，占用标签之后的 8 个字节；这类记录通常只有几个字节，例如 0x101C 的基础 ISO。",
                "类型位是 0x28 或 0x30 且非内联时，这条记录是一个子目录：偏移指向的区间本身又是一块堆，末尾 4 字节给它自己的目录偏移。",
                "其余类型位只够给一句说明：0x00 八位整数、0x08 字符串、0x10 十六位整数、0x18 三十二位整数、0x20 未定义数据。",
                "认得的标签号直接写成名字（0x080A 相机厂商与型号、0x1810 图像信息、0x1834 机型 ID、0x2005 RAW 数据等），认不出的只显示 0xXXXX。",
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
              text: "根节点叫 CRW，描述是一句「CIFF 容器 · N 个记录 · 按需展开」。往下第一层是文件头，之后就是根目录里的记录。",
            },
            {
              type: "ul",
              items: [
                "CRW Header：四个字段各给偏移与取值——签名 II · CIFF、头长度、`HEAPCCDR` 或 `HEAPJPGM`、根目录位置。",
                "记录节点用 `0xXXXX` 命名，标签号已去掉标志位；描述前半段是记录名，后半段是类型或「已解析 N 个字段」，数据记录还会带上声明的字节数。",
                "做过字段级解析的记录会多一层子项：0x1810 展开成图像宽度、图像高度、像素宽高比、旋转、组件位深、色彩位深、色彩/黑白标记；0x1818 给曝光补偿、快门速度值、光圈值；0x10A9 按十个白平衡分组各给一组 RGGB 系数。",
                "0x2007 与 0x2008 在开头两个字节是 `FF D8` 时声明为图片，节点框里直接出图；图片预览取两者中较大的那一份，并校验 SOI / EOI，容器本身不会被当成图片。",
                "0x2005 RAW 数据只给偏移与字节数，里面是未解码的传感器数据，工具既不解码也不猜。",
                "内联记录（0x4000）的字节区间就在目录条目的那 8 个字节上，点开看到的是目录自身的一段 Hex——这一点和 TIFF 的「值放得下就内联」是同一个思路。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与 TIFF、CR2、JPEG 的差异",
          blocks: [
            {
              type: "p",
              text: "CRW 与 TIFF 家族没有共同的容器：一个是堆加目录，一个是索引表加偏移链。开头两个字节都是 `49 49`，会让人以为同源，但第三、四个字节立刻分道扬镳——TIFF 那里是魔数 42，CIFF 这里是头长度 26。",
            },
            {
              type: "ul",
              items: [
                "重叠只有前两个字节：CRW 的完整签名是 `II` + 头长度 26 + `HEAPCCDR`，比 `II 2A 00` 具体得多，所以注册表里两者不会互相认领。",
                "CR2 是 TIFF 变体，偏移 8 起写 `CR` 标记、版本与私有 IFD 偏移；CRW 偏移 6 起就是 `HEAPCCDR`。同样是佳能 RAW，两代产品换了完全不同的容器。",
                "与 JPEG 的关系有两层：`HEAPJPGM` 是 CIFF 的 JPEG 变体，同名容器里装的是 JPEG 数据；而 CRW 本体也内嵌 JPEG（0x2007 原图、0x2008 缩略图），预览图就是从这两条记录取的。",
                "偏移基准是实操里最容易踩的坑：CRW 的偏移相对当前堆块起点，TIFF 的条目值偏移相对文件开头；把一边的偏移套到另一边，只会指到无关字节。",
                "扩展名与内容：.crw 走 CIFF 适配器、.cr2 走 TIFF 变体、.tif 走纯 TIFF；改名不改变文件内容，却会改变结构树能给出的层级。",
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
                "只做容器与已登记记录的字段级解析：没列出的标签保留标签号、类型说明与 Hex，不逐字段拆。",
                "目录深度上限 8 层、单层记录上限 2000 条，超出即停止并标「截断」；每层子项同样按 100 条分页。",
                "0x2005 RAW 数据与图像载荷都不解码，节点框只给 Hex 与字节区间。",
                "不提供「值」页签：CIFF 的值可能内联也可能散在堆里，统一走节点框的 Hex，避免给出一个错位的数值。",
                "损坏记录（标签高位 0x8000）与越界偏移只产出一句可读说明，不会让整份文件解析失败。",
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
                { page: "tool", label: "上传 CRW，展开 CIFF 堆与目录" },
                { page: "tiff", label: "TIFF 文件结构：IFD 索引与条目" },
                { page: "cr2", label: "CR2 文件结构：TIFF 容器与私有 IFD" },
                { page: "jpeg", label: "JPEG 文件结构：段链与 APP1 里的 EXIF" },
              ],
            },
          ],
        },
      ],
    },
    dng: {
      heading: "DNG 文件结构：TIFF/EP 容器与 DNG 私有标签",
      lead: "DNG 是 Adobe 公开的 TIFF/EP 子集：容器层与 TIFF 6.0 完全一样，差别全落在标签上——IFD0 的 0xC612 声明 DNG 版本，0x014A 的 SubIFD 装着传感器数据与预览，光度解释写的是 CFA 或 LinearRaw。读 DNG 就是读一份 TIFF，再记住这几条约定。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "DNG 以 TIFF 头开头：`49 49 2A 00`（小端）或 `4D 4D 00 2A`（大端），偏移 4 的 32 位整数给出第一个 IFD 的位置。头之后没有新的容器层，全部语义都在标签里——IFD0 写 DNG 版本（0xC612，4 个字节，形如 1.4.0.0）、唯一机型（0xC614）与相机厂商 / 型号 / 软件；0x014A 的 SubIFDs 是一串偏移，指向装着传感器数据与预览图的子 IFD。",
            },
            {
              type: "p",
              text: "判断一份文件是不是 DNG，只看 IFD0 里有没有 0xC612：TIFF 结构有效但缺这个标签时，本站不按 DNG 解析，而是给出可读错误。这也是 DNG 与 TIFF、ARW、NEF 唯一的分流依据——四者的前 8 个字节完全相同，签名本身分不出谁是谁。",
            },
            {
              type: "ul",
              items: [
                "IFD0 通常是元数据与缩略图；全分辨率 RAW 在 SubIFD 里，两者的宽高可以完全不同。",
                "预览图是一个 `NewSubfileType = 1`（缩减分辨率）的 IFD，数据一般是内嵌 JPEG（0x0201 / 0x0202）或 JPEG 压缩的条带、瓦片。",
                "传感器数据的「这是什么颜色」写在光度解释（0x0106）里：CFA（32803）表示拜耳阵列，LinearRaw（34892）表示线性原始数据，RGB 则表示这张是已经处理好的图。",
                "像素数据永远不在任何 IFD 里，标签只描述文件其它位置的字节区间。",
              ],
            },
          ],
        },
        {
          id: "header",
          heading: "关键字段表",
          blocks: [
            {
              type: "p",
              text: "前三行位置固定，后面几行在 IFD0 的条目里——值放得下就内联在条目最后 4 个字节，放不下才是文件里另一处偏移，所以没有固定位置可写。工具在文件头节点上给的是「值实际所在的字节区间」，与 Hex 视图是同一套绝对偏移。",
            },
            {
              type: "table",
              columns: ["字段", "位置", "长度", "取值 / 含义"],
              rows: [
                ["字节序", "偏移 0", "2 B", "`49 49`（`II`，小端）/ `4D 4D`（`MM`，大端）"],
                ["魔数", "偏移 2", "2 B", "`2A 00` 或 `00 2A`，即 42；43 是 BigTIFF，本站只识别不解析"],
                ["IFD0 偏移", "偏移 4", "4 B", "第一个 IFD 相对文件开头的绝对偏移"],
                [
                  "DNG 版本（0xC612）",
                  "IFD0 条目值区",
                  "4 B",
                  "4 个 BYTE，按 `1.4.0.0` 展示；缺失即判定为「不是 DNG」",
                ],
                ["唯一机型（0xC614）", "IFD0 条目值区", "变长", "ASCII，例如 `Canon EOS 300D`"],
                [
                  "相机厂商 / 型号 / 软件（0x010F / 0x0110 / 0x0131）",
                  "IFD0 条目值区",
                  "变长",
                  "ASCII；三者一并写进文件头节点的摘要行",
                ],
              ],
            },
          ],
        },
        {
          id: "structure",
          heading: "结构单元：IFD、SubIFD 与那些标签",
          blocks: [
            {
              type: "p",
              text: "IFD 是 TIFF 的索引单元：2 字节条目数，随后每条 12 字节（2 字节标签、2 字节类型、4 字节数量、4 字节值或偏移），条目区之后 4 字节给下一个 IFD。SubIFD 不是新容器，它就是「另一个 IFD」，只是入口写在父 IFD 的 0x014A 标签里。",
            },
            {
              type: "table",
              columns: ["标签", "名称", "在这份文件里装什么"],
              rows: [
                [
                  "0x00FE",
                  "NewSubfileType",
                  "按位标志：0x1 缩减分辨率（预览）、0x2 多页文档的单独一页、0x4 透明度蒙版；都没有则按全分辨率展示",
                ],
                ["0x0100 / 0x0101", "ImageWidth / ImageLength", "本 IFD 的宽与高，预览与 RAW 各自一套"],
                ["0x0102", "BitsPerSample", "位深，常见 12 / 14 / 16"],
                [
                  "0x0103",
                  "Compression",
                  "1 未压缩、6 / 7 JPEG、厂商私有值照实显示数字（例如索尼 ARW 的 32767）",
                ],
                [
                  "0x0106",
                  "PhotometricInterpretation",
                  "CFA（32803）/ LinearRaw（34892）/ RGB 等，决定这段数据怎么解释",
                ],
                ["0x0111 + 0x0117", "StripOffsets / StripByteCounts", "条带的偏移与字节数，成对出现"],
                ["0x0144 + 0x0145", "TileOffsets / TileByteCounts", "大图按瓦片切分时的偏移与字节数"],
                ["0x014A", "SubIFDs", "子 IFD 的偏移数组，预览与 RAW 的入口"],
                ["0x0201 / 0x0202", "JPEGInterchangeFormat / Length", "内嵌 JPEG 预览的偏移与长度"],
                ["0xC612 / 0xC614", "DNGVersion / UniqueCameraModel", "DNG 版本与唯一机型"],
              ],
            },
            {
              type: "ul",
              items: [
                "「全分辨率 / 缩减分辨率（预览）/ 透明度蒙版」三个词都来自 0x00FE 的位，工具按位判断，不靠文件名或尺寸猜。",
                "SubIFD 会继续展开成 IFD 节点，摘要与主链一致，只是把 RAW 侧的含义（位深、光度解释、子文件类型）补在后面。",
                "访问过的 IFD 偏移会被记住：偏移重复或成环时产出「已跳过」节点，展开不会无限循环。",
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
              text: "上传一份 .dng 后，根层是 `DNG Header`，其后是 IFD 链与各自展开的 SubIFD。以一份 Canon EOS 300D 的 DNG 为例，工具给出的层级是这样：",
            },
            {
              type: "ul",
              items: [
                "DNG Header：描述为「DNG（TIFF/EP）容器 · 大端 · TIFF 6.0 · IFD0 @ 0x8 · Canon EOS DIGITAL REBEL · 1 个 SubIFD」，字段逐个给偏移、长度与取值（字节序、魔数、IFD0 偏移、DNG 版本、唯一机型、相机厂商、相机型号）。",
                "IFD0：「34 个条目 · 256 × 171 · 未压缩 · 1 条带 · 位深 8/8/8 · 光度解释 RGB · 缩减分辨率（预览）」——这张 256 × 171 的缩略图就是它。",
                "SubIFD 0：「26 个条目 · 3088 × 2055 · JPEG · 104 瓦片 · 位深 16 · 光度解释 CFA · 全分辨率」，全分辨率传感器数据的入口。",
                "条目节点用标签号命名，例如 `0x0100`，描述形如「ImageWidth: LONG ×1 = 3088」；值放不进条目时补 `@ 0x…`，指针越界再补「越界」。",
                "展开条目得到 Tag 与 Value 两个字节节点；条带与瓦片偏移条目下面会多出 Strip 0、Tile 0 这样的数据节点，字节数取自配套标签。",
                "值按类型格式化：SHORT / LONG 列整数，RATIONAL 折成两位小数，ASCII 去掉尾零加引号，UNDEFINED 给大写十六进制；枚举型标签补一层含义（压缩方式、光度解释、方向等）。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与 TIFF、ARW、NEF 的差异",
          blocks: [
            {
              type: "p",
              text: "TIFF 派生的 RAW 共用同一套容器，真正的差别只在「哪个标签说了算」以及厂商私有数据怎么放。",
            },
            {
              type: "table",
              columns: ["格式", "容器", "分流依据", "私有部分"],
              rows: [
                [{ text: "TIFF", page: "tiff" }, "TIFF 6.0", "扩展名 .tif / .tiff", "无"],
                [
                  "DNG",
                  "TIFF 6.0 + DNG 标签",
                  ".dng 且内容检测为 TIFF 族；IFD0 必须有 0xC612",
                  "DNGVersion / UniqueCameraModel、SubIFD 组织",
                ],
                [
                  { text: "ARW", page: "arw" },
                  "TIFF 6.0 + 索尼标签",
                  ".arw 且 IFD0 的相机厂商含 SONY",
                  "SR2 私有数据、MakerNote",
                ],
                [
                  { text: "NEF", page: "nef" },
                  "TIFF 6.0 + 尼康标签",
                  ".nef 且 IFD0 的相机厂商含 NIKON",
                  "MakerNote、镜头与降噪数据",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "四者签名完全相同，所以分流必须同时看扩展名与内容检测：只把文件改成 .dng 并不会让它变成 DNG，缺少 0xC612 时报可读错误。",
                "把 .dng 改名成 .tif 后走的是 TIFF 适配器：SubIFD 标签只当普通 LONG 数组列出，不再展开，DNG 版本与唯一机型也不会出现在文件头里。",
                "DNG 有公开发布的规范（Adobe 的 DNG 1.4 文档），ARW 与 NEF 没有：它们的私有 IFD 与 MakerNote 只有社区整理，本站因此只做容器层与标准标签层面的解析。",
                "CR2 也是 TIFF 变体，但它在偏移 8 处写 `CR` 与私有 RAW IFD 偏移，与 DNG 的判定完全不同路。",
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
                "只解析 TIFF 6.0：BigTIFF（魔数 43、64 位偏移）只识别，给出可读提示后停住。",
                "像素不解码：条带与瓦片只给偏移、字节数、区间与 Hex，不做 DNG 渲染。",
                "MakerNote（0x927C）按 UNDEFINED 给 Hex，不按厂商 IFD 逐字段展开。",
                "预览只取内嵌 JPEG（0x0201 / 0x0202 标签，或 JPEG 压缩的条带与瓦片）：未压缩的缩略图 IFD（例如 256 × 171 的 RGB 数据）不解码转码成图片，这类文件在预览页只得到一句可读说明。",
                "SubIFD 最多递归 4 层、单个 IFD 最多展开 64 个子 IFD；每层最多返回 100 个子项，整次请求的探测预算为 1.2 s（单个子项 80 ms）。",
                "条目预览最多 8 个元素，完整值上限 20 万字符；超出的部分按截断标记。",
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
                { page: "tool", label: "上传 DNG，在结构树里展开 IFD 与 SubIFD" },
                { page: "tiff", label: "TIFF 文件结构：IFD 索引与条目" },
                { page: "arw", label: "ARW 文件结构：索尼 RAW 的 TIFF 容器" },
                { page: "raf", label: "RAF 文件结构：富士私有头与 CFA 参数表" },
                { page: "signature", label: "文件头（魔数）对照表" },
              ],
            },
          ],
        },
      ],
    },
    arw: {
      heading: "ARW 文件结构：索尼 RAW 的 TIFF 容器",
      lead: "ARW 就是一份 TIFF 6.0：IFD0 记录相机厂商 SONY、机型与内嵌 JPEG 预览，传感器数据挂在 SubIFD 上，索尼自己的参数再塞进 MakerNote 与私有数据里。读 ARW 与读 TIFF 是同一件事，差别只在标签含义与那条厂商校验。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "把一份 ARW 的前 8 个字节读出来，得到的是标准 TIFF 头：`II 2A 00` 或 `MM 00 2A`，偏移 4 指向第一个 IFD。往后同样是 12 字节条目的 IFD 链、条带与瓦片标签、内嵌 JPEG 标签，没有一处是索尼独有的容器结构。",
            },
            {
              type: "p",
              text: "索尼在这套容器上加的只有内容：IFD0 的相机厂商写成 `SONY`，机型写成 `SLT-A35` 这样的名字；全分辨率传感器数据放在 SubIFD（0x014A）；自己的拍摄参数、镜头校正与 SR2 私有数据放在 MakerNote（0x927C）与一串私有偏移里，这些字段连 TIFF 规范都没有定义。",
            },
            {
              type: "p",
              text: "所以本站对 ARW 多做了一步校验：IFD0 的相机厂商不含 `SONY` 时直接报「TIFF 结构有效，但相机厂商记录为 X，不是 SONY」，而不是把一份佳能或尼康的 RAW 硬按 ARW 解析；厂商标签缺失时不拦截，交给结构树继续展开。",
            },
          ],
        },
        {
          id: "header",
          heading: "关键字段表",
          blocks: [
            {
              type: "table",
              columns: ["字段", "位置", "长度", "取值 / 含义"],
              rows: [
                ["字节序", "偏移 0", "2 B", "`49 49`（`II`，小端）/ `4D 4D`（`MM`，大端）"],
                ["魔数", "偏移 2", "2 B", "`2A 00` 或 `00 2A`，即 42"],
                ["IFD0 偏移", "偏移 4", "4 B", "第一个 IFD 的绝对偏移"],
                ["相机厂商（0x010F）", "IFD0 条目值区", "变长", "ASCII，ARW 里固定是 `SONY`，也是本站的校验依据"],
                ["相机型号（0x0110）", "IFD0 条目值区", "变长", "ASCII，例如 `SLT-A35`"],
                ["软件（0x0131）", "IFD0 条目值区", "变长", "ASCII，例如 `SLT-A35 v1.00`"],
                [
                  "内嵌 JPEG（0x0201 / 0x0202）",
                  "IFD0（或 IFD1）条目值区",
                  "4 B + 4 B",
                  "预览图的偏移与长度，预览页取的就是这一段",
                ],
                ["SubIFDs（0x014A）", "IFD0 条目值区", "4 B × N", "子 IFD 偏移数组，RAW 数据的入口"],
              ],
            },
            {
              type: "p",
              text: "除前三行外都没有固定偏移：它们在 IFD0 的条目里，值放得下就内联，放不下才指向别处。文件头节点给出的是值实际所在的字节区间。",
            },
          ],
        },
        {
          id: "structure",
          heading: "结构单元：IFD 链、SubIFD 与厂商私有值",
          blocks: [
            {
              type: "p",
              text: "ARW 的层级与 TIFF 完全一致：IFD0 是主目录，0x0201 / 0x0202 给预览 JPEG，0x014A 给子 IFD；子 IFD 里才是全分辨率的传感器数据，带位深、光度解释 CFA 与成对出现的条带或瓦片标签。",
            },
            {
              type: "ul",
              items: [
                "预览 IFD 一般带 `NewSubfileType = 1`（缩减分辨率），结构树据此标「缩减分辨率（预览）」；全分辨率 IFD 标「全分辨率」。",
                "压缩方式是厂商私有值时，工具照实显示数字而不是猜名字——实测一份 SLT-A35 的 ARW，SubIFD 的压缩方式就是 32767，摘要里写作「压缩 32767」。",
                "MakerNote（0x927C）在结构树里是 UNDEFINED 字节节点，不给预览、不按厂商 IFD 拆字段；索尼的 SR2 私有偏移同样只作为条目存在。",
                "加密与补偿参数（部分机型的 MakerNote 是加密的）本站不解密：那属于厂商私有协议，不属于容器结构。",
                "访问过的 IFD 偏移会被记住，重复或成环时产出「已跳过」节点，展开不会无限循环。",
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
              text: "以一份 SONY SLT-A35 的 ARW 为例，根层是 `ARW Header`，然后是 IFD0、ExifIFD、Interop IFD、IFD1 与 SubIFD 0：",
            },
            {
              type: "ul",
              items: [
                "ARW Header：描述为「索尼 ARW（TIFF 容器）· 小端 · TIFF 6.0 · IFD0 @ 0x8 · SONY SLT-A35 · 1 个 SubIFD」，字段给字节序、魔数、IFD0 偏移、相机厂商、相机型号、软件。",
                "IFD0：「18 个条目 · JPEG · 缩减分辨率（预览）」，带 0x0201 / 0x0202 指向预览 JPEG。",
                "SubIFD 0：「21 个条目 · 4928 × 3280 · 压缩 32767 · 1 条带 · 位深 12 · 光度解释 CFA · 全分辨率」。",
                "IFD1 与 ExifIFD、Interop IFD 照常展开成条目；条目用 `0xXXXX` 命名，描述形如「ImageWidth: LONG ×1 = 4928」。",
                "条带偏移条目下面会给出条带数据节点；展开条目得到 Tag 与 Value 两个字节节点，偏移与 Hex 视图一致。",
                "预览页取的是那份 776,655 字节的内嵌 JPEG，不是解码传感器数据得来的。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与 TIFF、DNG、NEF 的差异",
          blocks: [
            {
              type: "table",
              columns: ["格式", "容器", "分流依据", "私有部分"],
              rows: [
                [{ text: "TIFF", page: "tiff" }, "TIFF 6.0", "扩展名 .tif / .tiff", "无"],
                [
                  { text: "DNG", page: "dng" },
                  "TIFF 6.0 + DNG 标签",
                  ".dng 且 IFD0 有 0xC612",
                  "DNGVersion / UniqueCameraModel、SubIFD 组织",
                ],
                [
                  "ARW",
                  "TIFF 6.0 + 索尼标签",
                  ".arw 且 IFD0 的相机厂商含 SONY",
                  "SR2 私有数据、MakerNote",
                ],
                [
                  { text: "NEF", page: "nef" },
                  "TIFF 6.0 + 尼康标签",
                  ".nef 且 IFD0 的相机厂商含 NIKON",
                  "MakerNote、镜头与降噪数据",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "与 TIFF：容器一模一样，差别在 SubIFD 会不会被展开。把 .arw 改名成 .tif 后走 TIFF 适配器，0x014A 只当普通 LONG 数组列出，RAW 那一层就从树里消失了。",
                "与 DNG：DNG 靠 0xC612 自证身份，ARW 靠相机厂商字符串；DNG 的 SubIFD 组织有公开规范，ARW 的没有。",
                "与 NEF：同为 TIFF 容器、同样把 RAW 放 SubIFD，只有厂商字符串与私有数据不同，所以本站的核心解析代码是共用的。",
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
                "只按 TIFF 6.0 解析：BigTIFF（魔数 43）不解析；不是 TIFF 容器的索尼 RAW 变体也不会构建结构树，只有 Hex 与哈希。",
                "厂商校验只做一次字符串包含判断：IFD0 的相机厂商不含 SONY 时报错，缺失时不拦截。",
                "MakerNote 与 SR2 私有数据只给字节区间与 Hex，不解密、不按厂商标签拆字段。",
                "像素不解码：条带与瓦片只给偏移、字节数与 Hex。",
                "预览只取内嵌 JPEG；没有内嵌 JPEG 的文件，预览页给一句可读说明，而不是把传感器数据当图片渲染。",
                "每层最多 100 个子项、整次请求 1.2 s 探测预算（单个子项 80 ms）；条目预览最多 8 个元素，完整值上限 20 万字符。",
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
                { page: "tool", label: "上传 ARW，在结构树里展开 IFD 与 SubIFD" },
                { page: "tiff", label: "TIFF 文件结构：IFD 索引与条目" },
                { page: "dng", label: "DNG 文件结构：TIFF/EP 容器与 DNG 私有标签" },
                { page: "nef", label: "NEF 文件结构：尼康 RAW 的 TIFF 容器" },
                { page: "signature", label: "文件头（魔数）对照表" },
              ],
            },
          ],
        },
      ],
    },
    nef: {
      heading: "NEF 文件结构：尼康 RAW 的 TIFF 容器",
      lead: "NEF 同样是 TIFF 6.0：IFD0 写相机厂商 NIKON CORPORATION、机型与内嵌 JPEG 预览，全分辨率传感器数据挂在 SubIFD 上，尼康自己的拍摄参数、镜头数据与降噪信息再放进 MakerNote。容器层没有新东西，私有部分才是 NEF 的全部特点。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "NEF 的开头是标准 TIFF 头（`II 2A 00` 或 `MM 00 2A`），偏移 4 指向 IFD0，往后照旧是 12 字节条目的 IFD 链与条带、瓦片标签。也就是说，任何能读 TIFF 的工具都已经能列出 NEF 的目录，缺的只是标签语义。",
            },
            {
              type: "p",
              text: "尼康在这层容器上加的东西比索尼更多：MakerNote（0x927C）里塞了拍摄模式、镜头信息、降噪与白平衡细节，部分机型的这一段还是加密的；RAW 传感器数据在 SubIFD（0x014A）里，压缩方式与位深随机型变化。",
            },
            {
              type: "p",
              text: "本站因此对 NEF 也只做一次额外校验：IFD0 的相机厂商不含 `NIKON` 时报「TIFF 结构有效，但相机厂商记录为 X，不是 NIKON」；厂商标签缺失时不拦截，继续按 TIFF 展开。",
            },
          ],
        },
        {
          id: "header",
          heading: "关键字段表",
          blocks: [
            {
              type: "table",
              columns: ["字段", "位置", "长度", "取值 / 含义"],
              rows: [
                ["字节序", "偏移 0", "2 B", "`49 49`（`II`，小端）/ `4D 4D`（`MM`，大端）"],
                ["魔数", "偏移 2", "2 B", "`2A 00` 或 `00 2A`，即 42"],
                ["IFD0 偏移", "偏移 4", "4 B", "第一个 IFD 的绝对偏移"],
                [
                  "相机厂商（0x010F）",
                  "IFD0 条目值区",
                  "变长",
                  "ASCII，NEF 里是 `NIKON CORPORATION`，也是本站的校验依据",
                ],
                ["相机型号（0x0110）", "IFD0 条目值区", "变长", "ASCII，例如 `NIKON D850`"],
                ["软件（0x0131）", "IFD0 条目值区", "变长", "ASCII"],
                [
                  "内嵌 JPEG（0x0201 / 0x0202）",
                  "IFD0 条目值区",
                  "4 B + 4 B",
                  "预览图的偏移与长度",
                ],
                ["SubIFDs（0x014A）", "IFD0 条目值区", "4 B × N", "子 IFD 偏移数组，RAW 数据的入口"],
              ],
            },
            {
              type: "p",
              text: "后六行都没有固定偏移：它们在 IFD0 的条目里，值放得下就内联在条目最后 4 个字节，放不下才是文件里另一处偏移；文件头节点给出的是值实际所在的字节区间。",
            },
          ],
        },
        {
          id: "structure",
          heading: "结构单元：IFD 链、SubIFD 与 MakerNote",
          blocks: [
            {
              type: "p",
              text: "层级与 TIFF 一致：IFD0 是主目录（预览 JPEG、相机信息、SubIFD 偏移），ExifIFD 放拍摄参数，SubIFD 放全分辨率数据。真正属于尼康的是 MakerNote 与它内部那一套私有标签。",
            },
            {
              type: "ul",
              items: [
                "预览 IFD 带 `NewSubfileType = 1`（缩减分辨率），工具据此标「缩减分辨率（预览）」；RAW IFD 标「全分辨率」。",
                "SubIFD 的摘要会补上 RAW 侧含义，例如「位深 14 · 光度解释 CFA · 全分辨率」。",
                "MakerNote（0x927C）在结构树里是 UNDEFINED 字节节点，整段给 Hex，不按尼康私有 IFD 拆字段。",
                "部分机型的 MakerNote 是加密的，本站不解密——那不是容器结构的一部分。",
                "0x0111 / 0x0117 或 0x0144 / 0x0145 成对给出条带与瓦片的偏移和字节数，缺一半时长度只能标「未知」。",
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
                "NEF Header：描述为「尼康 NEF（TIFF 容器）· 小端/大端 · TIFF 6.0 · IFD0 @ 0x… · 相机型号 · N 个 SubIFD」。",
                "文件头字段：字节序、魔数、IFD0 偏移、相机厂商、相机型号、软件——每一项都能单独点开看 Hex。",
                "IFD0、ExifIFD、GPS IFD、Interop IFD 与 SubIFD n 各自成节点，摘要里带条目数、尺寸、压缩方式、条带或瓦片数与 RAW 侧含义。",
                "条目节点用 `0xXXXX` 命名，描述形如「ImageWidth: LONG ×1 = 8256」；值放不进条目时补 `@ 0x…`，指针越界补「越界」。",
                "展开条目得到 Tag 与 Value 两个字节节点；条带与瓦片偏移条目下面继续给出各自的 Strip / Tile 数据节点。",
                "预览页取内嵌 JPEG（0x0201 / 0x0202 或 JPEG 压缩的条带与瓦片），不解码传感器数据。",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与 TIFF、DNG、ARW 的差异",
          blocks: [
            {
              type: "table",
              columns: ["格式", "容器", "分流依据", "私有部分"],
              rows: [
                [{ text: "TIFF", page: "tiff" }, "TIFF 6.0", "扩展名 .tif / .tiff", "无"],
                [
                  { text: "DNG", page: "dng" },
                  "TIFF 6.0 + DNG 标签",
                  ".dng 且 IFD0 有 0xC612",
                  "DNGVersion / UniqueCameraModel、SubIFD 组织",
                ],
                [
                  { text: "ARW", page: "arw" },
                  "TIFF 6.0 + 索尼标签",
                  ".arw 且 IFD0 的相机厂商含 SONY",
                  "SR2 私有数据、MakerNote",
                ],
                [
                  "NEF",
                  "TIFF 6.0 + 尼康标签",
                  ".nef 且 IFD0 的相机厂商含 NIKON",
                  "MakerNote、镜头与降噪数据",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "与 TIFF：容器相同。把 .nef 改名成 .tif 后走 TIFF 适配器，SubIFD 不再展开，RAW 那一层从树里消失，MakerNote 仍然只是 Hex。",
                "与 DNG：DNG 靠 0xC612 自证身份且 SubIFD 组织有公开规范；NEF 只能靠相机厂商字符串认，私有部分没有公开规范。",
                "与 ARW：两者是同一套 TIFF 容器加不同厂商私有数据，本站共用同一份解析代码，差别只在厂商校验与节点文案。",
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
                "只解析 TIFF 6.0：BigTIFF（魔数 43）只识别不解析。",
                "MakerNote 只给 Hex：尼康的私有标签表、加密段与镜头校正曲线都不在结构树里展开。",
                "像素不解码：条带与瓦片只给偏移、字节数与十六进制。",
                "预览只取内嵌 JPEG；没有内嵌 JPEG 的文件在预览页给一句可读说明。",
                "厂商校验只看 0x010F 是否包含 NIKON：不匹配时报错，缺失时继续按 TIFF 解析。",
                "每层最多 100 个子项、整次请求 1.2 s 探测预算（单个子项 80 ms）；条目预览最多 8 个元素，完整值上限 20 万字符。",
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
                { page: "tool", label: "上传 NEF，在结构树里展开 IFD 与 SubIFD" },
                { page: "tiff", label: "TIFF 文件结构：IFD 索引与条目" },
                { page: "dng", label: "DNG 文件结构：TIFF/EP 容器与 DNG 私有标签" },
                { page: "arw", label: "ARW 文件结构：索尼 RAW 的 TIFF 容器" },
                { page: "signature", label: "文件头（魔数）对照表" },
              ],
            },
          ],
        },
      ],
    },
    raf: {
      heading: "RAF 文件结构：富士私有头与 CFA 参数表",
      lead: "RAF 既不是 TIFF 也不是 CIFF：开头是一段大端定长头，魔数 `FUJIFILMCCD-RAW`，随后六个 u32 分别指向内嵌 JPEG、CFA 参数表与 CFA 原始数据。看懂这张偏移表，整份文件就变成三段互不重叠的字节区间。",
      sections: [
        {
          id: "what",
          heading: "这是什么",
          blocks: [
            {
              type: "p",
              text: "RAF 的头部是一张定长表，不是索引链：0x00 是 16 字节魔数 `FUJIFILMCCD-RAW `（第 16 个字节是空格），0x10 是 4 字节格式版本（如 `0201`），0x14 是 8 字节相机编号，0x1C 是 32 字节机型字符串，0x3C 是 4 字节目录版本，0x40 起 20 字节厂商未公开。",
            },
            {
              type: "p",
              text: "头部最后 24 个字节才是关键：0x54 / 0x58 给内嵌 JPEG 的偏移与长度，0x5C / 0x60 给 CFA 参数表的偏移与长度，0x64 / 0x68 给 CFA 原始数据的偏移与长度。三段区间在真实文件里首尾相接、互不重叠，预览图与 RAW 参数表都靠这三个偏移直接定位。",
            },
            {
              type: "p",
              text: "这些整数全部是大端。用错字节序的后果很具体：一份 X-T2 的 RAF 里，偏移 0x54 的四个字节是 `00 00 00 94`，按大端读是 148（正好是 JPEG 的起点），按小端读就是 25 亿多，越界到文件外，预览与参数表全部失效。",
            },
            {
              type: "ul",
              items: [
                "头部里没有目录表、没有 IFD 链，也没有 TIFF 头；RAF 的元数据不在 TIFF 容器里。",
                "CFA 参数表是「4 字节记录数 + 每条 2 字节标签 + 2 字节长度 + 数据」的大端记录数组。",
                "CFA 原始数据是传感器读出的原始数值，本站只给区间，不解码。",
                "EXIF 拍摄信息在内嵌 JPEG 的 APP1 段里，属于另一条解析路径。",
              ],
            },
          ],
        },
        {
          id: "header",
          heading: "文件头字段（到 0x6C 为止）",
          blocks: [
            {
              type: "p",
              text: "工具要求文件至少 108 字节（0x6C），因为要读的最后一个字段在 0x68。以一份 X-T2 的 RAF 为例，头部 148 字节之后紧接着就是内嵌 JPEG，因此文件头节点覆盖 0..148 这一整段。",
            },
            {
              type: "table",
              columns: ["字段", "偏移", "长度", "取值 / 含义"],
              rows: [
                ["魔数", "0x00", "16 B", "`FUJIFILMCCD-RAW`（15 字节）+ 1 个空格"],
                ["格式版本", "0x10", "4 B", "ASCII，如 `0201`"],
                ["相机编号", "0x14", "8 B", "ASCII，如 `FF129502`"],
                ["机型", "0x1C", "32 B", "ASCII，NUL 结尾，如 `X-T2`"],
                ["目录版本", "0x3C", "4 B", "ASCII，如 `0430` / `0100`"],
                ["未公开区", "0x40", "20 B", "厂商未公开，只给 Hex"],
                ["内嵌 JPEG 偏移", "0x54", "4 B", "大端 u32；工具会就地校验目标是不是 JPEG 的 `FF D8`"],
                ["内嵌 JPEG 长度", "0x58", "4 B", "大于文件剩余字节时标「长度越界，已截断」"],
                ["CFA 参数表偏移", "0x5C", "4 B", "大端 u32；就地校验记录数是否落在 1..255"],
                ["CFA 参数表长度", "0x60", "4 B", "参数表的字节数"],
                ["CFA 数据偏移", "0x64", "4 B", "传感器的原始数据从哪里开始"],
                ["CFA 数据长度", "0x68", "4 B", "原始数据的字节数，通常占文件绝大部分"],
              ],
            },
          ],
        },
        {
          id: "structure",
          heading: "结构单元：CFA 参数表",
          blocks: [
            {
              type: "p",
              text: "参数表开头 4 个字节是记录数，随后每条记录是「2 字节标签 + 2 字节长度 + 该长度的数据」。因为每条记录自带长度，整张表可以顺序扫完，不需要目录或偏移表；这也是它能和 TIFF 的 IFD 一样「逐条列出」的原因。",
            },
            {
              type: "table",
              columns: ["标签", "长度", "含义"],
              rows: [
                [
                  "0x0100",
                  "4 B",
                  "原始尺寸：两个大端 u16，先是高、后是宽（X-T2 样本为 4032 × 6160）",
                ],
                [
                  "0x0111",
                  "4 B",
                  "输出尺寸：两个大端 u16，先是高、后是宽（同一份样本为 4000 × 6000）",
                ],
                [
                  "其余标签",
                  "不定",
                  "厂商未公开：0x0110、0x0112、0x0113、0x0115、0x0130、0x0131、0x0141、0x9650、0xC000 等只按标签与字节数列出，不解释语义",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "记录数超过 255 视为不合理（LibRaw 的 `parse_fuji` 同样以 255 为界），工具给出「记录数不合理」而不是按错误计数读下去。",
                "单次最多展开 256 条记录，超出部分在父节点标「记录数按 256 截断」。",
                "记录越过参数表末尾时，该条目标「记录被截断」，之后的记录不再产出。",
                "只有 0x0100 与 0x0111 被折成「高 × 宽」展示，其余标签一律只给字节区间——猜错尺寸比不显示更糟。",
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
              text: "根节点是 `RAF`，描述为「富士 RAW 容器 · 机型 · 按需展开」。往下四层分别是文件头、内嵌 JPEG、CFA 参数表与 CFA 原始数据：",
            },
            {
              type: "ul",
              items: [
                "RAF 头：12 个字段各给偏移、长度与取值；偏移类字段后面跟着就地校验的结论——「指向 JPEG 图像」「目标不是 JPEG」「偏移越界」「指向 CFA 参数表」「记录数不合理」。",
                "内嵌 JPEG 预览：节点框里直接出图，预览页取的就是这一段；以 X-T2 样本为例是 835,669 字节。",
                "CFA 参数表：描述为「11 条记录」，展开后逐条列出 `0x0100`「原始尺寸（高 × 宽）· 4032 × 6160 · 4 B」这样的节点。",
                "CFA 原始数据：只给偏移、长度与「未解码的传感器数据」，节点框里是 Hex。",
                "偏移越界或长度越界时，节点被标为截断并附一句可读说明，整份文件仍然可以展开其它层。",
              ],
            },
            {
              type: "p",
              text: "头部给出的 JPEG 长度不可信（为 0、越界或目标不是 JPEG）时，预览会从给的偏移起找第一个 `FF D8`，再按最后一个 EOI 截一段；这一步只在 32 MB 窗口内扫描，不会为一张预览图把整份 RAW 读进内存。",
            },
          ],
        },
        {
          id: "neighbors",
          heading: "与 TIFF 派生 RAW、CRW 的差异",
          blocks: [
            {
              type: "p",
              text: "几家主流的 RAW 里只有 RAF 不用 TIFF 容器：DNG、ARW、NEF 的前 8 个字节都是 TIFF 头，RAF 的前 15 个字节是 `FUJIFILMCCD-RAW`，一眼就能分开。",
            },
            {
              type: "table",
              columns: ["格式", "容器", "文件头特征", "结构单元"],
              rows: [
                [
                  { text: "TIFF", page: "tiff" },
                  "TIFF 6.0",
                  "`II 2A 00` / `MM 00 2A` 后接 IFD0 偏移",
                  "IFD 链与 12 字节条目",
                ],
                [
                  { text: "DNG", page: "dng" },
                  "TIFF 6.0 + DNG 标签",
                  "同 TIFF，且 IFD0 有 0xC612",
                  "IFD 链 + SubIFD",
                ],
                [
                  { text: "CRW", page: "crw" },
                  "CIFF",
                  "`II` + 头长度 26 + `HEAPCCDR`",
                  "堆区 + 目录（2 字节记录数 + 每条 10 字节）",
                ],
                [
                  "RAF",
                  "富士私有",
                  "大端，`FUJIFILMCCD-RAW` 16 字节魔数",
                  "定长头 + 三段由偏移指向的区间 + CFA 参数表记录",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "与 TIFF：容器、字节序、索引方式全不同；RAF 的偏移是文件绝对偏移，不存在 TIFF 那种「值放不下就内联」的规则。",
                "与 CRW：两者都是厂商私有容器，也都把元数据入口写在别处；但 CRW 是堆区 + 目录记录，RAF 是定长头 + 参数表，偏移与标签都不通用。",
                "与内嵌 JPEG：RAF 的预览图是一份完整 JPEG，EXIF 就藏在它的 APP1 段里；本站的结构树只把 JPEG 当一个字节区间，不会再把里面的 EXIF 展开。",
                "扩展名与内容：`.raf` 与签名 `FUJIFILMCCD-RAW` 都能命中，内容检测给 `image/RAF` 一类的类型名，判定不依赖扩展名。",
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
                "0x40 起 20 字节厂商未公开区只给 Hex，不猜含义。",
                "CFA 参数表除 0x0100 / 0x0111 外的标签只按标签号与长度列出，不解释语义。",
                "CFA 原始数据不解码，也不做去马赛克或任何图像处理。",
                "不解析内嵌 JPEG 里的 EXIF / XMP；拍摄参数要另外看 JPEG 或 ExifIFD（TIFF 派生格式才有）。",
                "预览只认 JPEG：头部区间不是 JPEG 时按 `FF D8` / EOI 兜底，仍取不到就给一句可读说明，避免断链图片。",
                "文件不足 108 字节时报「RAF 头被截断」，签名不符时报「不是有效的 RAF 文件」。",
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
                { page: "tool", label: "上传 RAF，展开文件头、预览与 CFA 参数表" },
                { page: "tiff", label: "TIFF 文件结构：IFD 索引与条目" },
                { page: "dng", label: "DNG 文件结构：TIFF/EP 容器与 DNG 私有标签" },
                { page: "crw", label: "CRW 文件结构：CIFF 堆与目录" },
                { page: "signature", label: "文件头（魔数）对照表" },
              ],
            },
          ],
        },
      ],
    },
  },
  en: {
    tiff: {
      heading: "TIFF file structure: the IFD index",
      lead: "A TIFF does not store its metadata in sequence. Each field becomes a 12-byte index record, and offsets chain those records into IFD blocks. Once that layer is clear, EXIF, CR2, DNG and even PNG's eXIf chunk all read as the same thing.",
      sections: [
        {
          id: "index",
          heading: "What it is: an index assembled from offsets",
          blocks: [
            {
              type: "p",
              text: "TIFF 6.0 separates where the data is from what the data means. The header states only the byte order and the position of the first index block; after that, every metadata block is an IFD (Image File Directory) listing tag number, data type, element count and where the value lives. Reading a TIFF is therefore not a sequential scan — it is a series of jumps between offsets.",
            },
            {
              type: "p",
              text: "A value can live in exactly two places. When type width times element count is four bytes or less, the value is squeezed into the last four bytes of its own entry. Otherwise those four bytes become an offset measured from the start of the file. Real files always contain both cases at once: a one-byte version number inline next to a pointer to several hundred kilobytes of XMP, and the only thing deciding which is that product.",
            },
            {
              type: "p",
              text: "It is worth unpacking on its own because the mechanism travelled far beyond the .tif extension. EXIF metadata is a TIFF structure, CR2 is TIFF plus one private IFD, DNG is a subset of TIFF, and the payload of a JPEG APP1 segment and a PNG eXIf chunk is the same thing again. Understand IFD, entry and strip, and the metadata half of dozens of formats stops being new.",
            },
            {
              type: "ul",
              items: [
                "The header is a fixed eight bytes: the 32-bit integer at offset 4 is where the first IFD begins.",
                "An IFD is a fixed shape — a 2-byte entry count, 12 bytes per entry, then a 4-byte pointer to the next IFD.",
                "When a value outgrows four bytes, the entry holds an absolute offset measured from the start of the TIFF header: the file start for a standalone file, the embedded TIFF header inside a JPEG APP1 segment or a PNG eXIf chunk otherwise.",
                "Pixel data sits in no IFD at all; strip and tile tags only describe byte ranges elsewhere in the file.",
              ],
            },
          ],
        },
        {
          id: "header",
          heading: "The file header (8 bytes)",
          blocks: [
            {
              type: "p",
              text: "The first two bytes decide how every later multi-byte integer is read, so the parser chooses a little- or big-endian reader from them instead of assuming little endian. When the byte-order mark and the magic number that follows disagree, the file is rejected as not a valid TIFF rather than decoded with the wrong order into a screenful of invented tags.",
            },
            {
              type: "table",
              columns: ["Field", "Offset", "Length", "Value / meaning"],
              rows: [
                [
                  "Byte order",
                  "0",
                  "2 B",
                  "`49 49` (`II`, little endian) or `4D 4D` (`MM`, big endian)",
                ],
                [
                  "Magic",
                  "2",
                  "2 B",
                  "`2A 00` or `00 2A`, that is 42; 43 means BigTIFF",
                ],
                [
                  "IFD0 offset",
                  "4",
                  "4 B",
                  "Absolute offset of the first IFD from the file start",
                ],
              ],
            },
            {
              type: "p",
              text: "The header node also carries a ready-made summary such as little endian · TIFF 6.0, IFD0 @ 0x… . BigTIFF announces itself with magic 43, and this stage already notices it — but the answer is a plain statement that only TIFF 6.0 is parsed, never an attempt to read 64-bit offsets as if they were 32-bit.",
            },
          ],
        },
        {
          id: "ifd",
          heading: "The structural unit: IFDs and 12-byte entries",
          blocks: [
            {
              type: "p",
              text: "An IFD is a table with a fixed shape: a 2-byte entry count, then the entries, then a 4-byte offset to the next IFD where zero ends the chain. Naming follows the chain — IFD0 first, then IFD1, IFD2 and upwards. A next pointer found inside a sub-IFD produces a node suffixed (next) so it never collides with main-chain numbering.",
            },
            {
              type: "table",
              columns: ["Field", "Length", "Notes"],
              rows: [
                [
                  "Entry count",
                  "2 B",
                  "Number of entries in this IFD; the count that actually fits is computed from the remaining bytes of the segment, and the rest is truncated",
                ],
                [
                  "Tag",
                  "2 B",
                  "The tag decides the meaning: 0x0100 width, 0x0101 height, 0x0103 compression, 0x0111 strip offsets, 0x0117 strip byte counts, 0x0144 tile offsets, 0x0145 tile byte counts",
                ],
                ["Type", "2 B", "Data type code 1–13, which fixes the width of one element"],
                ["Count", "4 B", "Number of elements"],
                [
                  "Value / offset",
                  "4 B",
                  "Inline when type width times count is 4 bytes or less, otherwise an offset from the file start",
                ],
                ["Next IFD", "4 B", "Offset of the next IFD; zero ends the chain"],
              ],
            },
            {
              type: "table",
              columns: ["Type code", "Name", "Bytes per element"],
              rows: [
                ["1", "BYTE", "1"],
                ["2", "ASCII", "1"],
                ["3", "SHORT", "2"],
                ["4", "LONG", "4"],
                ["5", "RATIONAL", "8"],
                ["6", "SBYTE", "1"],
                ["7", "UNDEFINED", "1"],
                ["8", "SSHORT", "2"],
                ["9", "SLONG", "4"],
                ["10", "SRATIONAL", "8"],
                ["11", "FLOAT", "4"],
                ["12", "DFLOAT", "8"],
                ["13", "IFD", "4"],
              ],
            },
            {
              type: "ul",
              items: [
                "0x8769 ExifIFD, 0x8825 GPS IFD and 0xA005 Interop IFD are sub-IFDs with their own nodes; they are expanded before the queue returns to the next page of the main chain.",
                "Strips pair 0x0111 offsets with 0x0117 byte counts; tiles pair 0x0144 with 0x0145. Both halves are required — with the count tag missing the length can only be reported as unknown.",
                "A type code outside 1–13 makes the total length impossible to compute, so only the four inline bytes are exposed and the node is marked truncated instead of reading on with a guessed width.",
                "Every visited IFD offset is remembered: a duplicate or a cycle yields a skipped node, so expansion never loops.",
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
              text: "Uploading a .tif gives a root level of one header node followed by the IFD chain. Each request returns one level of children, so opening a branch is what actually reads that part of the file.",
            },
            {
              type: "ul",
              items: [
                "TIFF Header: the eight header bytes as hex, described as little/big endian · TIFF 6.0, IFD0 @ 0x… .",
                "IFD0, IFD1, ExifIFD, GPS IFD, Interop IFD: descriptions read like 12 entries · 4000 × 3000 · JPEG · 8 strips, with width, height, compression and strip or tile counts computed from the entries at read time.",
                "Entries are labelled by tag, so `0x0100` reads ImageWidth: LONG ×1 = 4000; when the value does not fit inline the description adds `@ 0x…`, and an out-of-range pointer adds out of range.",
                "Expanding an entry yields two byte nodes, Tag and Value: Tag covers the first eight bytes of the entry, Value covers the value range. Tag 700 (XMP) is previewed as XML text; everything else stays hex.",
                "Strip offset entries grow Strip 0, Strip 1 … data nodes sized from the matching byte-count tag, and tiles behave the same way.",
                "Values are formatted per type: ASCII stripped of trailing NULs and quoted, SHORT and LONG as integers, RATIONAL as two decimals (a zero denominator is printed literally), UNDEFINED as uppercase hex. A preview stops after eight elements with an ellipsis, and the full value is fetched on demand.",
                "Enumerated tags gain a meaning (compression, orientation, flash and so on); GPS coordinates become degrees, minutes and seconds with the hemisphere reference, altitude gains a unit, EXIF dates are normalised to year-month-day hour:minute:second, and Windows XP* tags are decoded as UTF-16LE into title, subject, author, keywords and comments.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How TIFF differs from CR2, DNG, ARW and NEF",
          blocks: [
            {
              type: "p",
              text: "TIFF-derived RAW formats share the same IFD container: CR2 is Canon's TIFF extension, while DNG, ARW and NEF are Adobe's, Sony's and Nikon's private tags on that same container. The directory mechanics and entry layout are plain TIFF; only the tag meanings and the routing rules differ.",
            },
            {
              type: "table",
              columns: ["Format", "Container", "Header", "Structural unit"],
              rows: [
                [
                  "TIFF",
                  "TIFF 6.0",
                  "`II 2A 00` / `MM 00 2A` plus an IFD0 offset",
                  "IFD chain with 12-byte entries",
                ],
                [
                  { text: "CR2", page: "cr2" },
                  "TIFF 6.0 + CR2 extension",
                  "Same 8-byte layout as TIFF (IFD0 fixed at 0x10); `CR`, version and RAW IFD offset from offset 8",
                  "IFD chain plus a private RAW IFD",
                ],
                [
                  { text: "DNG", page: "dng" },
                  "TIFF 6.0 + DNG tags",
                  "Same first 8 bytes as TIFF, plus 0xC612 in IFD0",
                  "IFD chain plus SubIFDs",
                ],
                [
                  { text: "ARW", page: "arw" },
                  "TIFF 6.0 + Sony tags",
                  "Same first 8 bytes as TIFF, plus SONY in the IFD0 make",
                  "IFD chain plus SubIFDs, SR2 private data and MakerNote",
                ],
                [
                  { text: "NEF", page: "nef" },
                  "TIFF 6.0 + Nikon tags",
                  "Same first 8 bytes as TIFF, plus NIKON in the IFD0 make",
                  "IFD chain plus SubIFDs, MakerNote and lens data",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "The extension picks the adapter: .tif and .tiff go to TIFF, while .cr2, .dng, .arw and .nef go to their own adapters once content detection reports the TIFF family. Rename a .dng to .tif and the SubIFDs stop expanding, while the DNG version and unique model disappear from the header node.",
                "Each format is routed differently: TIFF and CR2 rely on extension plus signature (CR2 also needs `CR` at offset 8), DNG requires 0xC612 in IFD0, and ARW / NEF require SONY / NIKON in the make — so extension and content detection always work together.",
                "JPEG EXIF lives inside this exact structure: an APP1 segment opening with the six-byte Exif identifier is followed by a complete TIFF header and IFD, and the tool reuses this reader inside the segment boundary. PNG's eXIf chunk does the same, which is why one camera's metadata looks identical across JPEG, TIFF and PNG.",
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
                "BigTIFF (magic 43, 64-bit offsets) is recognised but not parsed, and says so instead of producing a broken tree.",
                "MakerNote (0x927C) appears as UNDEFINED hex; the tree does not walk per-vendor IFDs.",
                "Pixels are never decoded: strips and tiles give offsets, byte counts, range previews and hex, and no TIFF image is rendered.",
                "SubIFDs (0x014A) are listed as a plain LONG array and are not recursed into as child IFDs.",
                "To protect the first render, one level returns at most 100 children and the rest is paged; the request budget is 1.2 s with 80 ms per child. Entry previews stop at eight elements and full values at 200,000 characters.",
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
                { page: "tool", label: "Upload a TIFF and walk the IFDs and strips" },
                { page: "cr2", label: "CR2 structure: TIFF container and private IFD" },
                { page: "crw", label: "CRW structure: CIFF heap and directories" },
                { page: "jpeg", label: "JPEG structure: segment chain and EXIF in APP1" },
              ],
            },
          ],
        },
      ],
    },
    crw: {
      heading: "CRW file structure: CIFF heap and directories",
      lead: "CRW is the CIFF container Canon used for early RAW files, and it has nothing to do with TIFF: a 26-byte header, one heap block, and four bytes at the end of that block pointing at a directory whose 10-byte records each carry a tag, a length and an offset. The file behaves like a small archive rather than an index table.",
      sections: [
        {
          id: "heap",
          heading: "What it is: a heap with directories, not an index",
          blocks: [
            {
              type: "p",
              text: "CIFF cuts the file into a header and a heap. The header is a fixed 26 bytes: it declares CIFF and says where the heap begins. The heap has no global index — only the last four bytes, which hold the offset of the root directory relative to the heap start. A directory is a 2-byte record count followed by 10-byte records, and each record either points at a byte range in the heap or carries its value inline.",
            },
            {
              type: "p",
              text: "The difference from TIFF is not just byte order. TIFF entries are typed 12-byte records whose value offsets are absolute; CIFF records are 10 bytes, offsets are relative to the current heap block, and type information hides in the high bits of the tag. A subdirectory is another heap with its own four trailing bytes, so expanding a CRW means descending into heaps rather than following a single chain.",
            },
            {
              type: "p",
              text: "It earns a separate page because these records are more concrete than the TIFF tags of the same era: one 0x1810 record already holds image width, height, rotation and bit depths without a lookup table, and 0x2007 and 0x2008 are literally the embedded JPEG preview and thumbnail — which is how this site can show a picture at all.",
            },
          ],
        },
        {
          id: "header",
          heading: "The header fields (26 bytes)",
          blocks: [
            {
              type: "p",
              text: "The header length is written at offset 2 rather than assumed. The parser requires it to be at least 26 and smaller than the file; when either test fails it reports an invalid CIFF header length, because one wrong length turns every later offset into noise.",
            },
            {
              type: "table",
              columns: ["Field", "Offset", "Length", "Value / meaning"],
              rows: [
                ["Signature", "0", "2 B", "`49 49` (`II`), CIFF keeps TIFF's little-endian mark"],
                [
                  "Header length",
                  "2",
                  "4 B",
                  "Fixed 26 (`1A 00 00 00`), where the heap starts",
                ],
                [
                  "Container mark",
                  "6",
                  "8 B",
                  "`HEAPCCDR`, or `HEAPJPGM` for the JPEG variant",
                ],
                [
                  "Root directory pointer",
                  "end of the heap block",
                  "4 B",
                  "Directory offset relative to the heap start; the same rule covers the root heap and every sub-heap",
                ],
              ],
            },
            {
              type: "p",
              text: "Keeping the directory pointer at the end of the heap instead of in the header is precisely what makes recursion work: root heap or nested heap, the last four bytes say where that block's directory is. The tool takes the header length as the heap start for the root and a record's offset as the heap start for a subdirectory.",
            },
          ],
        },
        {
          id: "records",
          heading: "The structural unit: a directory of 10-byte records",
          blocks: [
            {
              type: "p",
              text: "Two bytes declare the record count, but they are not taken on trust: the number of entries that actually fit is heap end minus directory position minus two, divided by ten. A larger declared count is clamped and the parent node is marked truncated.",
            },
            {
              type: "table",
              columns: ["Field", "Offset", "Length", "Notes"],
              rows: [
                [
                  "Tag",
                  "0",
                  "2 B",
                  "Top bits are flags — 0x4000 inline value, 0x8000 corrupt record; the rest is the tag number, with type bits at (tag >> 8) & 0x38",
                ],
                ["Length", "2", "4 B", "Data byte count; for an inline record the value occupies the eight bytes of the length and offset fields"],
                ["Offset", "6", "4 B", "Offset relative to the current heap start"],
              ],
            },
            {
              type: "ul",
              items: [
                "A set 0x8000 bit means the record itself cannot be trusted (written badly or cut short), so a truncated node is emitted and nothing below it is read.",
                "A set 0x4000 bit means the value sits inside the directory entry, in the eight bytes after the tag; these are usually a few bytes wide, such as base ISO at 0x101C.",
                "Type bits 0x28 or 0x30 on a non-inline record mark a subdirectory: the offset points at a range that is itself a heap, with its own four trailing bytes.",
                "Every other type bit only produces a label: 0x00 eight-bit integer, 0x08 string, 0x10 16-bit integer, 0x18 32-bit integer, 0x20 undefined data.",
                "Known tags are named directly (0x080A camera make and model, 0x1810 image info, 0x1834 model ID, 0x2005 RAW data and so on); unknown ones stay as 0xXXXX.",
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
              text: "The root node is CRW, described as CIFF container · N records · expand on demand. One level below is the header, and after that come the records of the root directory.",
            },
            {
              type: "ul",
              items: [
                "CRW Header exposes four fields with offsets and values: the II · CIFF signature, the header length, `HEAPCCDR` or `HEAPJPGM`, and where the root directory sits.",
                "Records are labelled `0xXXXX` with flag bits stripped; the description starts with the record name and continues with a type or fields parsed: N, and data records also state their declared byte count.",
                "Records with field-level parsing gain a child level: 0x1810 becomes image width, height, pixel aspect ratio, rotation, component bit depth, colour bit depth and the colour/B&W flag; 0x1818 gives exposure compensation, shutter speed value and aperture value; 0x10A9 lists ten white-balance groups as RGGB quadruples.",
                "0x2007 and 0x2008 are declared as images when their first two bytes are `FF D8`, so the node panel shows the picture directly; the preview takes the larger of the two after validating SOI and EOI, and the container itself is never handed to the browser as an image.",
                "0x2005 RAW data gives only an offset and a byte count — sensor data that is neither decoded nor guessed at.",
                "An inline record (0x4000) points its byte range at the eight bytes inside the directory entry, so opening it shows a piece of the directory itself — the same idea as a TIFF value that fits inline.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How CRW differs from TIFF, CR2 and JPEG",
          blocks: [
            {
              type: "p",
              text: "CRW shares no container with the TIFF family: one is a heap plus directories, the other an index table plus offset chains. The first two bytes `49 49` suggest a common origin, and then bytes three and four part ways — TIFF has magic 42 there, CIFF has the header length 26.",
            },
            {
              type: "ul",
              items: [
                "Only the first two bytes overlap: the full CRW signature is `II` + header length 26 + `HEAPCCDR`, specific enough that the format registry never confuses it with `II 2A 00`.",
                "CR2 is the TIFF variant and writes a `CR` marker, a version and a private IFD offset from offset 8; CRW has `HEAPCCDR` from offset 6. Two generations of the same maker's RAW, two unrelated containers.",
                "The JPEG connection runs two ways: `HEAPJPGM` is CIFF's JPEG flavour, a container of the same shape holding JPEG data, while a CRW proper still embeds JPEG at 0x2007 and 0x2008 — that is where the preview comes from.",
                "The offset base is the practical trap: CRW offsets are relative to the current heap block, TIFF entry values are absolute, and applying one scheme to the other lands on unrelated bytes.",
                "Extensions decide the adapter — .crw for CIFF, .cr2 for the TIFF variant, .tif for plain TIFF. Renaming does not change the content, but it does change which levels the tree can offer.",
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
                "Only the container and the registered records are parsed field by field; other tags keep their number, a type label and hex.",
                "Recursion stops at depth 8 and at 2000 records per level, marked truncated; each level is also paged at 100 children.",
                "0x2005 RAW data and image payloads are not decoded — the node panel gives hex and the byte range only.",
                "There is no value tab: a CIFF value may be inline or scattered in the heap, so the node panel's hex is the single source and no misplaced number is ever reported.",
                "Corrupt records (tag bit 0x8000) and out-of-range offsets produce a readable note instead of failing the whole file.",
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
                { page: "tool", label: "Upload a CRW and expand the CIFF heap and directories" },
                { page: "tiff", label: "TIFF structure: IFD index and entries" },
                { page: "cr2", label: "CR2 structure: TIFF container and private IFD" },
                { page: "jpeg", label: "JPEG structure: segment chain and EXIF in APP1" },
              ],
            },
          ],
        },
      ],
    },
    dng: {
      heading: "DNG file structure: the TIFF/EP container and DNG tags",
      lead: "DNG is Adobe's public subset of TIFF/EP: the container layer is exactly TIFF 6.0, and every difference lives in the tags — IFD0 tag 0xC612 declares the DNG version, the 0x014A SubIFDs hold the sensor data and the preview, and the photometric interpretation reads CFA or LinearRaw. Reading a DNG is reading a TIFF plus those few conventions.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "A DNG starts with a TIFF header: `49 49 2A 00` (little endian) or `4D 4D 00 2A` (big endian), with the 32-bit integer at offset 4 pointing at the first IFD. There is no container layer after that header — the semantics are all in tags: IFD0 carries the DNG version (0xC612, four bytes such as 1.4.0.0), the unique camera model (0xC614) and make / model / software, while SubIFDs (0x014A) is an array of offsets leading to the sub-IFDs that hold the sensor data and the preview.",
            },
            {
              type: "p",
              text: "Whether a file is a DNG is decided by one thing: whether IFD0 has 0xC612. When the TIFF structure is valid but that tag is missing, this site does not parse it as a DNG and reports a readable error instead. That is also the only way to route DNG, TIFF, ARW and NEF — their first eight bytes are identical, so the signature alone cannot tell them apart.",
            },
            {
              type: "ul",
              items: [
                "IFD0 usually holds metadata and a thumbnail; the full-resolution RAW lives in a SubIFD, and the two can have completely different dimensions.",
                "The preview is an IFD with `NewSubfileType = 1` (reduced resolution) whose data is normally an embedded JPEG (0x0201 / 0x0202) or JPEG-compressed strips and tiles.",
                "What the sensor data means is written in the photometric interpretation (0x0106): CFA (32803) is a colour-filter array, LinearRaw (34892) is linear raw data, and RGB means the image is already processed.",
                "Pixel data never sits inside an IFD; tags only describe byte ranges elsewhere in the file.",
              ],
            },
          ],
        },
        {
          id: "header",
          heading: "The key fields",
          blocks: [
            {
              type: "p",
              text: "The first three rows have fixed offsets; the rest live inside IFD0 entries, where a value small enough is inlined in the last four bytes and anything larger points elsewhere — which is why no fixed position can be written for them. The header node reports the byte range where the value actually sits, using the same absolute offsets as the hex view.",
            },
            {
              type: "table",
              columns: ["Field", "Position", "Length", "Value / meaning"],
              rows: [
                ["Byte order", "offset 0", "2 B", "`49 49` (`II`, little endian) or `4D 4D` (`MM`, big endian)"],
                ["Magic", "offset 2", "2 B", "`2A 00` or `00 2A`, that is 42; 43 means BigTIFF, which is recognised but not parsed"],
                ["IFD0 offset", "offset 4", "4 B", "Absolute offset of the first IFD from the file start"],
                [
                  "DNG version (0xC612)",
                  "IFD0 entry value",
                  "4 B",
                  "Four bytes shown as `1.4.0.0`; when missing the file is not treated as a DNG",
                ],
                ["Unique camera model (0xC614)", "IFD0 entry value", "variable", "ASCII, such as `Canon EOS 300D`"],
                [
                  "Make / model / software (0x010F / 0x0110 / 0x0131)",
                  "IFD0 entry values",
                  "variable",
                  "ASCII; all three also appear in the header summary line",
                ],
              ],
            },
          ],
        },
        {
          id: "structure",
          heading: "The structural unit: IFDs, SubIFDs and the tags that matter",
          blocks: [
            {
              type: "p",
              text: "An IFD is TIFF's index unit: a 2-byte entry count, then 12 bytes per entry (2-byte tag, 2-byte type, 4-byte count, 4-byte value or offset), then four bytes pointing at the next IFD. A SubIFD is not a new container — it is just another IFD whose entry point is written in the parent's 0x014A tag.",
            },
            {
              type: "table",
              columns: ["Tag", "Name", "What it holds in this file"],
              rows: [
                [
                  "0x00FE",
                  "NewSubfileType",
                  "Bit flags: 0x1 reduced resolution (preview), 0x2 single page of a multi-page document, 0x4 transparency mask; none of them means full resolution",
                ],
                ["0x0100 / 0x0101", "ImageWidth / ImageLength", "Width and height of this IFD, one set for the preview and one for the RAW"],
                ["0x0102", "BitsPerSample", "Bit depth, commonly 12 / 14 / 16"],
                [
                  "0x0103",
                  "Compression",
                  "1 uncompressed, 6 / 7 JPEG; a vendor-private value is shown as the plain number (Sony ARW reports 32767)",
                ],
                [
                  "0x0106",
                  "PhotometricInterpretation",
                  "CFA (32803) / LinearRaw (34892) / RGB and so on — it decides how the data is interpreted",
                ],
                ["0x0111 + 0x0117", "StripOffsets / StripByteCounts", "Strip offsets and byte counts, always as a pair"],
                ["0x0144 + 0x0145", "TileOffsets / TileByteCounts", "The same pair for images split into tiles"],
                ["0x014A", "SubIFDs", "Array of sub-IFD offsets — the doorway to the preview and the RAW"],
                ["0x0201 / 0x0202", "JPEGInterchangeFormat / Length", "Offset and length of the embedded JPEG preview"],
                ["0xC612 / 0xC614", "DNGVersion / UniqueCameraModel", "DNG version and unique camera model"],
              ],
            },
            {
              type: "ul",
              items: [
                "The words full resolution, reduced resolution (preview) and transparency mask all come from bits of 0x00FE; the tool tests the bits and never guesses from a filename or a size.",
                "SubIFDs expand into ordinary IFD nodes with the same summary as the main chain, plus the RAW-side extras (bit depth, photometric interpretation, subfile type).",
                "Every visited IFD offset is remembered: a duplicate or a cycle yields a skipped node, so expansion never loops.",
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
              text: "Uploading a .dng gives a root level of `DNG Header` followed by the IFD chain and the SubIFDs hanging off it. For a Canon EOS 300D DNG the levels look like this:",
            },
            {
              type: "ul",
              items: [
                "DNG Header: described as DNG (TIFF/EP) container · big endian · TIFF 6.0 · IFD0 @ 0x8 · Canon EOS DIGITAL REBEL · SubIFDs: 1, with fields for byte order, magic, IFD0 offset, DNG version, unique model, make and model.",
                "IFD0: 34 entries · 256 × 171 · uncompressed · 1 strip · bits 8/8/8 · RGB · reduced resolution (preview) — that is the 256 × 171 thumbnail.",
                "SubIFD 0: 26 entries · 3088 × 2055 · JPEG · 104 tiles · bits 16 · CFA · full resolution, the doorway to the sensor data.",
                "Entries are labelled by tag, such as `0x0100`, reading ImageWidth: LONG ×1 = 3088; when the value does not fit inline the description adds `@ 0x…`, and an out-of-range pointer adds out of range.",
                "Expanding an entry yields Tag and Value byte nodes; strip and tile offset entries grow Strip 0 / Tile 0 data nodes sized from the matching byte-count tag.",
                "Values are formatted per type: SHORT and LONG as integers, RATIONAL as two decimals, ASCII trimmed of trailing NULs and quoted, UNDEFINED as uppercase hex, with enumerated tags (compression, photometric interpretation, orientation) resolved to their names.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How DNG differs from TIFF, ARW and NEF",
          blocks: [
            {
              type: "p",
              text: "TIFF-derived RAW formats share one container; the real difference is which tag has the final say and where the vendor-private data goes.",
            },
            {
              type: "table",
              columns: ["Format", "Container", "How it is routed", "Private part"],
              rows: [
                [{ text: "TIFF", page: "tiff" }, "TIFF 6.0", "extension .tif / .tiff", "none"],
                [
                  "DNG",
                  "TIFF 6.0 + DNG tags",
                  ".dng with content detected as the TIFF family; IFD0 must carry 0xC612",
                  "DNGVersion / UniqueCameraModel, SubIFD layout",
                ],
                [
                  { text: "ARW", page: "arw" },
                  "TIFF 6.0 + Sony tags",
                  ".arw whose IFD0 make contains SONY",
                  "SR2 private data, MakerNote",
                ],
                [
                  { text: "NEF", page: "nef" },
                  "TIFF 6.0 + Nikon tags",
                  ".nef whose IFD0 make contains NIKON",
                  "MakerNote, lens and noise-reduction data",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "All four share the same signature, so routing has to combine extension and content detection: renaming a file to .dng does not make it a DNG, and a missing 0xC612 produces a readable error.",
                "Rename a .dng to .tif and the TIFF adapter takes over: 0x014A is listed as a plain LONG array, the SubIFDs are never expanded, and the DNG version and unique model disappear from the header node.",
                "DNG has a published specification (Adobe's DNG 1.4 document) while ARW and NEF do not: their private IFDs and MakerNotes exist only as community documentation, so this site parses the container and the standard tags only.",
                "CR2 is a TIFF variant too, but it writes `CR` and a private RAW IFD offset at byte 8, which is a different routing rule from DNG's.",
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
                "Only TIFF 6.0 is parsed: BigTIFF (magic 43, 64-bit offsets) is recognised, explained and then left alone.",
                "Pixels are never decoded: strips and tiles give offsets, byte counts, ranges and hex, and no DNG image is rendered.",
                "MakerNote (0x927C) appears as UNDEFINED hex and is never walked as a per-vendor IFD.",
                "Previews come from embedded JPEG only (tags 0x0201 / 0x0202, or JPEG-compressed strips and tiles): an uncompressed thumbnail IFD such as a 256 × 171 RGB image is not transcoded, and such a file simply gets a readable note on the preview tab.",
                "SubIFDs recurse at most four levels and at most 64 per IFD; one level returns at most 100 children and the request budget is 1.2 s with 80 ms per child.",
                "Entry previews stop at eight elements and full values at 200,000 characters; anything longer is marked truncated.",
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
                { page: "tool", label: "Upload a DNG and walk its IFDs and SubIFDs" },
                { page: "tiff", label: "TIFF structure: IFD index and entries" },
                { page: "arw", label: "ARW structure: Sony RAW in a TIFF container" },
                { page: "raf", label: "RAF structure: Fujifilm header and CFA header" },
                { page: "signature", label: "File signature (magic number) reference" },
              ],
            },
          ],
        },
      ],
    },
    arw: {
      heading: "ARW file structure: Sony RAW in a TIFF container",
      lead: "An ARW is a TIFF 6.0 file: IFD0 records the make SONY, the model and an embedded JPEG preview, the sensor data hangs off SubIFDs, and Sony's own parameters go into the MakerNote and private data. Reading an ARW is reading a TIFF — only the tag meanings and one vendor check differ.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "Read the first eight bytes of an ARW and you get a standard TIFF header: `II 2A 00` or `MM 00 2A`, with offset 4 pointing at the first IFD. From there come the same 12-byte entry IFD chains, the same strip and tile tags and the same embedded JPEG tags — not one container structure is Sony-specific.",
            },
            {
              type: "p",
              text: "What Sony adds is content: the make in IFD0 reads `SONY`, the model reads something like `SLT-A35`, the full-resolution sensor data sits in SubIFDs (0x014A), and the shooting parameters, lens correction and SR2 private data live in the MakerNote (0x927C) and a set of private offsets that the TIFF specification does not define.",
            },
            {
              type: "p",
              text: "So this site adds one check for ARW: when the IFD0 make does not contain `SONY` it reports that the TIFF structure is valid but the make reads X rather than SONY, instead of forcing a Canon or Nikon RAW through the ARW path. A missing make tag is not blocked — the tree keeps expanding.",
            },
          ],
        },
        {
          id: "header",
          heading: "The key fields",
          blocks: [
            {
              type: "table",
              columns: ["Field", "Position", "Length", "Value / meaning"],
              rows: [
                ["Byte order", "offset 0", "2 B", "`49 49` (`II`, little endian) or `4D 4D` (`MM`, big endian)"],
                ["Magic", "offset 2", "2 B", "`2A 00` or `00 2A`, that is 42"],
                ["IFD0 offset", "offset 4", "4 B", "Absolute offset of the first IFD"],
                ["Make (0x010F)", "IFD0 entry value", "variable", "ASCII; always `SONY` in an ARW, and the basis of the vendor check"],
                ["Model (0x0110)", "IFD0 entry value", "variable", "ASCII, such as `SLT-A35`"],
                ["Software (0x0131)", "IFD0 entry value", "variable", "ASCII, such as `SLT-A35 v1.00`"],
                [
                  "Embedded JPEG (0x0201 / 0x0202)",
                  "IFD0 (or IFD1) entry values",
                  "4 B + 4 B",
                  "Offset and length of the preview image that the preview tab serves",
                ],
                ["SubIFDs (0x014A)", "IFD0 entry value", "4 B × N", "Array of sub-IFD offsets — the doorway to the RAW data"],
              ],
            },
            {
              type: "p",
              text: "Apart from the first three rows nothing has a fixed offset: these values sit in IFD0 entries, inline when small enough and pointing elsewhere otherwise. The header node reports the byte range where each value actually lives.",
            },
          ],
        },
        {
          id: "structure",
          heading: "The structural unit: IFD chains, SubIFDs and vendor values",
          blocks: [
            {
              type: "p",
              text: "ARW levels match TIFF exactly: IFD0 is the main directory, 0x0201 / 0x0202 give the preview JPEG, 0x014A gives the sub-IFD, and the sub-IFD holds the full-resolution sensor data with its bit depth, CFA photometric interpretation and paired strip or tile tags.",
            },
            {
              type: "ul",
              items: [
                "The preview IFD usually carries `NewSubfileType = 1` (reduced resolution) and the tree marks it as such; the full-resolution IFD is marked full resolution.",
                "When the compression is a vendor-private value the tool prints the number instead of inventing a name — a real SLT-A35 ARW reports 32767 in its SubIFD, shown as compression 32767.",
                "MakerNote (0x927C) is an UNDEFINED byte node: no preview and no per-vendor IFD breakdown, and Sony's SR2 private offsets appear only as entries.",
                "Encryption and compensation data (some models encrypt the MakerNote) are never decrypted here — that is a vendor protocol, not container structure.",
                "Visited IFD offsets are remembered, so a duplicate or a cycle produces a skipped node rather than an endless expansion.",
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
              text: "For a SONY SLT-A35 ARW the root level is `ARW Header`, followed by IFD0, ExifIFD, Interop IFD, IFD1 and SubIFD 0:",
            },
            {
              type: "ul",
              items: [
                "ARW Header: described as Sony ARW (TIFF container) · little endian · TIFF 6.0 · IFD0 @ 0x8 · SONY SLT-A35 · SubIFDs: 1, with fields for byte order, magic, IFD0 offset, make, model and software.",
                "IFD0: 18 entries · JPEG · reduced resolution (preview), carrying 0x0201 / 0x0202 for the preview JPEG.",
                "SubIFD 0: 21 entries · 4928 × 3280 · compression 32767 · 1 strip · bits 12 · CFA · full resolution.",
                "IFD1, ExifIFD and Interop IFD expand into entries as usual; entries are labelled `0xXXXX` and read ImageWidth: LONG ×1 = 4928.",
                "Strip offset entries grow their own strip data nodes, and expanding an entry gives Tag and Value byte nodes on the same absolute offsets as the hex view.",
                "The preview tab serves that 776,655-byte embedded JPEG; no sensor data is ever decoded into an image.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How ARW differs from TIFF, DNG and NEF",
          blocks: [
            {
              type: "table",
              columns: ["Format", "Container", "How it is routed", "Private part"],
              rows: [
                [{ text: "TIFF", page: "tiff" }, "TIFF 6.0", "extension .tif / .tiff", "none"],
                [
                  { text: "DNG", page: "dng" },
                  "TIFF 6.0 + DNG tags",
                  ".dng whose IFD0 carries 0xC612",
                  "DNGVersion / UniqueCameraModel, SubIFD layout",
                ],
                [
                  "ARW",
                  "TIFF 6.0 + Sony tags",
                  ".arw whose IFD0 make contains SONY",
                  "SR2 private data, MakerNote",
                ],
                [
                  { text: "NEF", page: "nef" },
                  "TIFF 6.0 + Nikon tags",
                  ".nef whose IFD0 make contains NIKON",
                  "MakerNote, lens and noise-reduction data",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "Versus TIFF: the container is identical and only the SubIFD expansion differs. Rename an .arw to .tif and the TIFF adapter takes over, 0x014A becomes a plain LONG array and the RAW level disappears from the tree.",
                "Versus DNG: a DNG proves itself with 0xC612 while an ARW depends on the make string, and only DNG's SubIFD layout has a published specification.",
                "Versus NEF: same TIFF container, same SubIFD placement for the RAW — only the make string and the private data differ, which is why both share the same parsing core here.",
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
                "Only TIFF 6.0 is parsed: BigTIFF (magic 43) is not, and Sony RAW variants that are not TIFF containers get no structure tree — only hex and hashes.",
                "The vendor check is a single substring test: an IFD0 make without SONY is rejected, a missing make is not.",
                "MakerNote and SR2 private data appear as byte ranges and hex only; nothing is decrypted and no vendor tag is broken out.",
                "Pixels are never decoded: strips and tiles give offsets, byte counts and hex.",
                "Previews come from the embedded JPEG only; without one the preview tab reports a readable note rather than rendering sensor data as a picture.",
                "One level returns at most 100 children with a 1.2 s request budget (80 ms per child); entry previews stop at eight elements and full values at 200,000 characters.",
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
                { page: "tool", label: "Upload an ARW and walk its IFDs and SubIFDs" },
                { page: "tiff", label: "TIFF structure: IFD index and entries" },
                { page: "dng", label: "DNG structure: TIFF/EP container and DNG tags" },
                { page: "nef", label: "NEF structure: Nikon RAW in a TIFF container" },
                { page: "signature", label: "File signature (magic number) reference" },
              ],
            },
          ],
        },
      ],
    },
    nef: {
      heading: "NEF file structure: Nikon RAW in a TIFF container",
      lead: "A NEF is a TIFF 6.0 file too: IFD0 records the make NIKON CORPORATION, the model and an embedded JPEG preview, the full-resolution sensor data hangs off a SubIFD, and Nikon's shooting parameters, lens data and noise reduction sit in the MakerNote. The container adds nothing new — the private part is the whole point of NEF.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "A NEF opens with a standard TIFF header (`II 2A 00` or `MM 00 2A`) whose offset 4 points at IFD0, followed by the familiar 12-byte entry IFD chain and strip and tile tags. Any tool that can read TIFF can already list a NEF directory; only the tag meanings are missing.",
            },
            {
              type: "p",
              text: "Nikon adds more than Sony does on top of that container: the MakerNote (0x927C) carries shooting mode, lens information, noise reduction and white balance detail, and on some models that block is encrypted. The RAW sensor data lives in a SubIFD (0x014A), with a compression scheme and bit depth that vary by model.",
            },
            {
              type: "p",
              text: "This site therefore adds one check for NEF too: when the IFD0 make does not contain `NIKON` it reports that the TIFF structure is valid but the make reads X rather than NIKON, and when the make tag is missing it keeps expanding as TIFF.",
            },
          ],
        },
        {
          id: "header",
          heading: "The key fields",
          blocks: [
            {
              type: "table",
              columns: ["Field", "Position", "Length", "Value / meaning"],
              rows: [
                ["Byte order", "offset 0", "2 B", "`49 49` (`II`, little endian) or `4D 4D` (`MM`, big endian)"],
                ["Magic", "offset 2", "2 B", "`2A 00` or `00 2A`, that is 42"],
                ["IFD0 offset", "offset 4", "4 B", "Absolute offset of the first IFD"],
                [
                  "Make (0x010F)",
                  "IFD0 entry value",
                  "variable",
                  "ASCII; `NIKON CORPORATION` in a NEF, and the basis of the vendor check",
                ],
                ["Model (0x0110)", "IFD0 entry value", "variable", "ASCII, such as `NIKON D850`"],
                ["Software (0x0131)", "IFD0 entry value", "variable", "ASCII"],
                [
                  "Embedded JPEG (0x0201 / 0x0202)",
                  "IFD0 entry values",
                  "4 B + 4 B",
                  "Offset and length of the preview image",
                ],
                ["SubIFDs (0x014A)", "IFD0 entry value", "4 B × N", "Array of sub-IFD offsets — the doorway to the RAW data"],
              ],
            },
            {
              type: "p",
              text: "The last six rows have no fixed offset: they sit in IFD0 entries, inline when the value fits in four bytes and pointing elsewhere otherwise, and the header node reports the byte range where each value actually lives.",
            },
          ],
        },
        {
          id: "structure",
          heading: "The structural unit: IFD chains, SubIFDs and the MakerNote",
          blocks: [
            {
              type: "p",
              text: "The levels match TIFF: IFD0 is the main directory (preview JPEG, camera information, SubIFD offset), ExifIFD holds shooting parameters and the SubIFD holds the full-resolution data. What is genuinely Nikon is the MakerNote and its private tag space.",
            },
            {
              type: "ul",
              items: [
                "The preview IFD carries `NewSubfileType = 1` (reduced resolution) and is labelled as such, while the RAW IFD is marked full resolution.",
                "SubIFD summaries gain the RAW-side extras, for example bits 14 · CFA · full resolution.",
                "MakerNote (0x927C) is an UNDEFINED byte node: the whole block as hex, never broken into Nikon's private IFD.",
                "Some models encrypt the MakerNote; this site does not decrypt it — that is not part of the container structure.",
                "0x0111 / 0x0117 or 0x0144 / 0x0145 pair up strip and tile offsets with byte counts; with one half missing the length can only be reported as unknown.",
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
                "NEF Header: described as Nikon NEF (TIFF container) · little/big endian · TIFF 6.0 · IFD0 @ 0x… · model · SubIFDs: N.",
                "Header fields: byte order, magic, IFD0 offset, make, model and software, each of which can be opened on its own to inspect the hex.",
                "IFD0, ExifIFD, GPS IFD, Interop IFD and SubIFD n each become nodes whose summaries carry entry counts, dimensions, compression, strip or tile counts and the RAW-side extras.",
                "Entries are labelled `0xXXXX` and read ImageWidth: LONG ×1 = 8256; when the value does not fit inline the description adds `@ 0x…`, and an out-of-range pointer adds out of range.",
                "Expanding an entry yields Tag and Value byte nodes, and strip or tile offset entries grow their own Strip and Tile data nodes.",
                "The preview tab serves the embedded JPEG (0x0201 / 0x0202, or JPEG-compressed strips and tiles) and never decodes sensor data.",
              ],
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How NEF differs from TIFF, DNG and ARW",
          blocks: [
            {
              type: "table",
              columns: ["Format", "Container", "How it is routed", "Private part"],
              rows: [
                [{ text: "TIFF", page: "tiff" }, "TIFF 6.0", "extension .tif / .tiff", "none"],
                [
                  { text: "DNG", page: "dng" },
                  "TIFF 6.0 + DNG tags",
                  ".dng whose IFD0 carries 0xC612",
                  "DNGVersion / UniqueCameraModel, SubIFD layout",
                ],
                [
                  { text: "ARW", page: "arw" },
                  "TIFF 6.0 + Sony tags",
                  ".arw whose IFD0 make contains SONY",
                  "SR2 private data, MakerNote",
                ],
                [
                  "NEF",
                  "TIFF 6.0 + Nikon tags",
                  ".nef whose IFD0 make contains NIKON",
                  "MakerNote, lens and noise-reduction data",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "Versus TIFF: same container. Rename a .nef to .tif and the TIFF adapter takes over, SubIFDs stop expanding, the RAW level vanishes and the MakerNote stays hex.",
                "Versus DNG: a DNG proves itself with 0xC612 and its SubIFD layout is specified publicly, while a NEF is identified by its make string and its private part has no published specification.",
                "Versus ARW: the same TIFF container with different vendor data, so both share one parsing core here and differ only in the vendor check and the wording of nodes.",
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
                "Only TIFF 6.0 is parsed: BigTIFF (magic 43) is recognised but not parsed.",
                "The MakerNote is hex only: Nikon's private tag list, encrypted blocks and lens correction curves are never expanded in the tree.",
                "Pixels are never decoded: strips and tiles give offsets, byte counts and hex.",
                "Previews come from the embedded JPEG; without one the preview tab reports a readable note.",
                "The vendor check is just whether 0x010F contains NIKON: a mismatch is an error, a missing make keeps parsing as TIFF.",
                "One level returns at most 100 children with a 1.2 s request budget (80 ms per child); entry previews stop at eight elements and full values at 200,000 characters.",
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
                { page: "tool", label: "Upload a NEF and walk its IFDs and SubIFDs" },
                { page: "tiff", label: "TIFF structure: IFD index and entries" },
                { page: "dng", label: "DNG structure: TIFF/EP container and DNG tags" },
                { page: "arw", label: "ARW structure: Sony RAW in a TIFF container" },
                { page: "signature", label: "File signature (magic number) reference" },
              ],
            },
          ],
        },
      ],
    },
    raf: {
      heading: "RAF file structure: the Fujifilm header and CFA header",
      lead: "A RAF is neither TIFF nor CIFF: it opens with a big-endian fixed-length header whose magic is `FUJIFILMCCD-RAW`, and six u32 values point at the embedded JPEG, the CFA header and the CFA raw data. Once that offset table is clear, the whole file becomes three byte ranges that never overlap.",
      sections: [
        {
          id: "what",
          heading: "What it is",
          blocks: [
            {
              type: "p",
              text: "The RAF header is a fixed-length table rather than an index chain: 0x00 holds the 16-byte magic `FUJIFILMCCD-RAW ` (the sixteenth byte is a space), 0x10 holds a 4-byte format version such as `0201`, 0x14 an 8-byte camera ID, 0x1C a 32-byte model string, 0x3C a 4-byte directory version, and from 0x40 there are 20 bytes Fujifilm has never documented.",
            },
            {
              type: "p",
              text: "The last 24 bytes of the header are what matter: 0x54 / 0x58 give the embedded JPEG offset and length, 0x5C / 0x60 give the CFA header offset and length, and 0x64 / 0x68 give the CFA data offset and length. In real files those three ranges abut without overlapping, so the preview and the RAW parameter table are located by pure offset arithmetic.",
            },
            {
              type: "p",
              text: "Every one of those integers is big endian. Getting the byte order wrong fails in a very concrete way: in an X-T2 RAF the four bytes at 0x54 are `00 00 00 94`, which is 148 read as big endian — exactly where the JPEG starts — and about 2.5 billion read as little endian, out of the file, breaking both the preview and the parameter table.",
            },
            {
              type: "ul",
              items: [
                "There is no directory table, no IFD chain and no TIFF header in the head: RAF metadata does not live in a TIFF container.",
                "The CFA header is a big-endian record array: a 4-byte record count, then a 2-byte tag, a 2-byte length and that many bytes per record.",
                "CFA data is the raw sensor readout; this site reports the range and never decodes it.",
                "EXIF shooting data sits in the APP1 segment of the embedded JPEG, which is a separate parsing path.",
              ],
            },
          ],
        },
        {
          id: "header",
          heading: "The header fields (up to 0x6C)",
          blocks: [
            {
              type: "p",
              text: "The tool requires at least 108 bytes (0x6C) because the last field it reads sits at 0x68. In an X-T2 RAF the embedded JPEG starts at byte 148, so the header node covers the whole range from 0 to 148.",
            },
            {
              type: "table",
              columns: ["Field", "Offset", "Length", "Value / meaning"],
              rows: [
                ["Magic", "0x00", "16 B", "`FUJIFILMCCD-RAW` (15 bytes) plus one space"],
                ["Format version", "0x10", "4 B", "ASCII, such as `0201`"],
                ["Camera ID", "0x14", "8 B", "ASCII, such as `FF129502`"],
                ["Camera model", "0x1C", "32 B", "ASCII, NUL-terminated, such as `X-T2`"],
                ["Directory version", "0x3C", "4 B", "ASCII, such as `0430` or `0100`"],
                ["Reserved bytes", "0x40", "20 B", "Not publicly documented; shown as hex"],
                ["Embedded JPEG offset", "0x54", "4 B", "Big-endian u32; the target is checked for JPEG's `FF D8` on the spot"],
                ["Embedded JPEG length", "0x58", "4 B", "Larger than the remaining file marks the field length out of range, truncated"],
                ["CFA header offset", "0x5C", "4 B", "Big-endian u32; the record count is checked to lie in 1..255"],
                ["CFA header length", "0x60", "4 B", "Byte count of the parameter table"],
                ["CFA data offset", "0x64", "4 B", "Where the raw sensor data begins"],
                ["CFA data length", "0x68", "4 B", "Byte count of the raw data, usually most of the file"],
              ],
            },
          ],
        },
        {
          id: "structure",
          heading: "The structural unit: the CFA header",
          blocks: [
            {
              type: "p",
              text: "The parameter table opens with a 4-byte record count, and every record after it is a 2-byte tag, a 2-byte length and that many bytes of data. Because each record carries its own length, the whole table can be walked in order without a directory or an offset table — which is why it can be listed record by record just like a TIFF IFD.",
            },
            {
              type: "table",
              columns: ["Tag", "Length", "Meaning"],
              rows: [
                [
                  "0x0100",
                  "4 B",
                  "Raw dimensions: two big-endian u16 values, height first, then width (4032 × 6160 in the X-T2 sample)",
                ],
                [
                  "0x0111",
                  "4 B",
                  "Output dimensions: two big-endian u16 values, height first, then width (4000 × 6000 in the same sample)",
                ],
                [
                  "Other tags",
                  "varies",
                  "Not publicly documented: 0x0110, 0x0112, 0x0113, 0x0115, 0x0130, 0x0131, 0x0141, 0x9650, 0xC000 and others are listed with tag and byte count only",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "A record count above 255 is treated as implausible (LibRaw's `parse_fuji` uses the same bound) and reported as such instead of reading on with a wrong count.",
                "At most 256 records are expanded per request; the rest marks the parent as record count clamped to 256.",
                "A record that runs past the end of the table is marked truncated and nothing after it is emitted.",
                "Only 0x0100 and 0x0111 are rendered as height × width; every other tag gets its byte range and nothing more — a wrong dimension is worse than a missing one.",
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
              text: "The root node is `RAF`, described as Fujifilm RAW container · model · expand on demand. One level down are four nodes: the header, the embedded JPEG, the CFA header and the CFA raw data.",
            },
            {
              type: "ul",
              items: [
                "RAF header: twelve fields with offset, length and value; the offset fields carry the result of an on-the-spot check — points at a JPEG image, target is not a JPEG, offset out of range, points at the CFA header, record count is implausible.",
                "Embedded JPEG preview: the node panel renders it directly, and the preview tab serves the same range (835,669 bytes in the X-T2 sample).",
                "CFA header: described as records: 11 and expanding into nodes such as `0x0100` reading raw dimensions (height × width) · 4032 × 6160 · 4 B.",
                "CFA raw data: offset, length and undecoded sensor data only, with hex in the node panel.",
                "Out-of-range offsets and lengths mark a node truncated with a readable note while the rest of the file still expands.",
              ],
            },
            {
              type: "p",
              text: "When the header's JPEG length cannot be trusted (zero, out of range, or not a JPEG), the preview falls back to finding the first `FF D8` from the given offset and cutting at the last EOI — inside a 32 MB window, so one preview never pulls an entire RAW into memory.",
            },
          ],
        },
        {
          id: "neighbors",
          heading: "How RAF differs from TIFF-derived RAW and CRW",
          blocks: [
            {
              type: "p",
              text: "Among the mainstream RAW formats only RAF avoids the TIFF container: DNG, ARW and NEF all start with a TIFF header, while RAF starts with the 15 bytes `FUJIFILMCCD-RAW` — impossible to confuse.",
            },
            {
              type: "table",
              columns: ["Format", "Container", "Header", "Structural unit"],
              rows: [
                [
                  { text: "TIFF", page: "tiff" },
                  "TIFF 6.0",
                  "`II 2A 00` / `MM 00 2A` plus an IFD0 offset",
                  "IFD chain with 12-byte entries",
                ],
                [
                  { text: "DNG", page: "dng" },
                  "TIFF 6.0 + DNG tags",
                  "Same as TIFF, with 0xC612 in IFD0",
                  "IFD chain plus SubIFDs",
                ],
                [
                  { text: "CRW", page: "crw" },
                  "CIFF",
                  "`II` + header length 26 + `HEAPCCDR`",
                  "Heap plus directories (2-byte record count, 10 bytes per record)",
                ],
                [
                  "RAF",
                  "Fujifilm private",
                  "Big endian, 16-byte `FUJIFILMCCD-RAW` magic",
                  "Fixed header, three offset-addressed ranges and CFA header records",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "Versus TIFF: container, byte order and indexing all differ; RAF offsets are absolute file offsets and there is no TIFF rule about inlining small values.",
                "Versus CRW: both are vendor-private containers that keep the metadata entry point outside the data, but CRW is a heap plus directory records while RAF is a fixed header plus a record table, and neither offsets nor tags transfer.",
                "Versus the embedded JPEG: the RAF preview is a complete JPEG whose APP1 segment carries the EXIF, but this tree treats the JPEG as one byte range and never expands that EXIF.",
                "Extension and content: `.raf` and the `FUJIFILMCCD-RAW` signature both match, and detection reports a type such as `image/RAF`, so the routing never depends on the extension alone.",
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
                "The 20 undocumented bytes from 0x40 are shown as hex and never interpreted.",
                "CFA header tags other than 0x0100 / 0x0111 are listed by tag and length only, with no meaning attached.",
                "CFA raw data is never decoded, demosaiced or otherwise processed.",
                "EXIF and XMP inside the embedded JPEG are not parsed; shooting data has to be read from that JPEG, or from an ExifIFD in the TIFF-derived formats.",
                "Previews are JPEG only: when the header range is not a JPEG the parser falls back to `FF D8` / EOI, and still reports a readable note instead of a broken image.",
                "Files shorter than 108 bytes report a truncated RAF header, and a wrong signature reports that this is not a valid RAF file.",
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
                { page: "tool", label: "Upload a RAF and expand the header, preview and CFA header" },
                { page: "tiff", label: "TIFF structure: IFD index and entries" },
                { page: "dng", label: "DNG structure: TIFF/EP container and DNG tags" },
                { page: "crw", label: "CRW structure: CIFF heap and directories" },
                { page: "signature", label: "File signature (magic number) reference" },
              ],
            },
          ],
        },
      ],
    },
  },
}

