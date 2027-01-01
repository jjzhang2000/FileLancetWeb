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
          heading: "与 CR2、CRW、JPEG 的差别",
          blocks: [
            {
              type: "p",
              text: "这三种常被一起说成「RAW 类」，实际只有两族：TIFF 与 CR2 共用 IFD 容器，CRW 是佳能自己的 CIFF 堆与目录，两者在索引方式上没有一处相同。",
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
                  "CR2",
                  "TIFF 6.0 + CR2 扩展",
                  "前 8 字节的布局同 TIFF（IFD0 固定在 0x10）；偏移 8 起是 `CR`、版本与 RAW IFD 偏移",
                  "IFD 链 + 私有 RAW IFD",
                ],
                [
                  "CRW",
                  "CIFF",
                  "`II` + 头长度 26 + `HEAPCCDR`（JPEG 变体 `HEAPJPGM`）",
                  "堆区 + 目录（2 字节记录数 + 每条 10 字节）",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "扩展名决定走哪条适配器：.tif / .tiff 走 TIFF，.cr2 且内容检测为 TIFF 或 Canon CR2 时走 CR2。把 .cr2 改名成 .tif，私有的 RAW IFD 与 CR2 版本标记就一起从结构树里消失。",
                "内容检测对两者都给同一族系的类型（image/tiff 与 image/x-canon-cr2）；签名表里 TIFF 只认前 4 个字节（`II 2A 00` / `MM 00 2A`），CR2 在同样的开头之后还要求偏移 8 处是 `CR`，所以分流必须靠扩展名加内容检测一起看。",
                "JPEG 的 EXIF 就住在这套结构里：APP1 段以 Exif 六字节标识开头，之后是一份完整的 TIFF 头与 IFD，工具在段边界内直接复用同一个读取器；PNG 的 eXIf 块同理。所以同一台相机的元数据在 JPEG、TIFF、PNG 里长得一模一样。",
                "CRW 的偏移相对堆起点、条目没有类型宽度表，只靠标签高位区分内联值与子目录；两套偏移不能互相套用，套上去只会指到无关字节。",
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
          heading: "How TIFF differs from CR2, CRW and JPEG",
          blocks: [
            {
              type: "p",
              text: "These three are routinely lumped together as RAW-like, yet there are only two families: TIFF and CR2 share the IFD container, while CRW is Canon's CIFF heap with directories and has nothing in common at the index level.",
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
                  "CR2",
                  "TIFF 6.0 + CR2 extension",
                  "Same 8-byte layout as TIFF (IFD0 fixed at 0x10); `CR`, version and RAW IFD offset from offset 8",
                  "IFD chain plus a private RAW IFD",
                ],
                [
                  "CRW",
                  "CIFF",
                  "`II` + header length 26 + `HEAPCCDR` (`HEAPJPGM` for the JPEG variant)",
                  "Heap plus directories (2-byte record count, 10 bytes per record)",
                ],
              ],
            },
            {
              type: "ul",
              items: [
                "The extension picks the adapter: .tif and .tiff go to TIFF, while .cr2 goes to CR2 when content detection reports TIFF or Canon CR2. Rename a .cr2 to .tif and the private RAW IFD disappears from the tree together with the version marker.",
                "Content detection reports both as the same family (image/tiff and image/x-canon-cr2); the TIFF signature covers only the first four bytes (`II 2A 00` / `MM 00 2A`), while CR2 additionally requires `CR` at offset 8, so routing has to combine extension and detection.",
                "JPEG EXIF lives inside this exact structure: an APP1 segment opening with the six-byte Exif identifier is followed by a complete TIFF header and IFD, and the tool reuses this reader inside the segment boundary. PNG's eXIf chunk does the same, which is why one camera's metadata looks identical across JPEG, TIFF and PNG.",
                "CRW offsets are relative to its heap start and its records carry no width table, only high-bit flags for inline values and subdirectories; mixing the two offset schemes lands on unrelated bytes.",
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
  },
}
