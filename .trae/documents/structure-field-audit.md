# 结构树「字段级解析」排查清单

对照对象：CRW（CIFF）刚完成的字段级解析——记录名 + 字段拆解 + 数值含义（参照 ExifTool）。
本清单先调研、后按此表落地：完成后在 0.1 记录实现范围与用例，逐格式表格保留立项时的现状。

涉及代码：

- 节点模型：[model.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/model.py#L29-L48)（`label` / `label_en` / `description` / `description_en` / `extra`）
- 通用字段节点与数据节点：[lazy_common.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/lazy_common.py#L556-L566)（`field_descriptor`）、[data_descriptor](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/lazy_common.py#L466-L494)
- 节点框（Hex / 预览 / 解压结构）：[node_view.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/node_view.py#L275-L381)
- CRW 字段级解析范例：[crw.py `_add_field`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/crw.py#L431-L446)、[`_parse_*` 系列](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/crw.py#L475-L840)
- 双语文案表：[i18n.py `Catalog`](file:///D:/Projects/FileLancetWeb/backend/app/i18n.py#L88-L100)，一致性测试：[test_i18n.py](file:///D:/Projects/FileLancetWeb/backend/tests/test_i18n.py#L134-L150)
- 前端按语言取值回退：[LazyStructureTree.tsx](file:///D:/Projects/FileLancetWeb/frontend/src/components/LazyStructureTree.tsx#L338-L359)

## 0. 结论摘要

> 本清单的「高价值」项已全部落地（见 0.1）；下表第三列记录的是立项时的空白，
> 括号内为本轮处理结果。

| 格式 | 字段级解析现状 | 最大空白（高价值） |
| --- | --- | --- |
| PNG | IHDR 已字段化；其余辅助块仅一行摘要 | `eXIf`（未接 TIFF）、`tRNS` / `sBIT` / `bKGD`、`gAMA` / `cHRM` / `pHYs` 未拆字段 → **已补齐** |
| GIF | 三段（LSD / 图像描述符 / GCE）只有摘要，无字段节点 | 逻辑屏幕描述符、图像描述符、图形控制块的位域 → **已补齐** |
| BMP | DIB 头字段很完整（含 V4/V5 部分） | `BI_JPEG` / `BI_PNG` 内嵌图、V4 CIEXYZ 端点 → **已补齐** |
| JPEG | 段链、EXIF、DQT/DHT 有解析 | **SOFn 帧头完全未解析**、DHT 细节、JFIF 密度 → **已补齐** |
| TIFF/EXIF | 标签名 + 按类型列值 | `TAG_MEANINGS` 已存在但只用于 IFD 摘要；GPS 坐标、日期、XP* 文本未处理 → **已补齐** |
| PSD | 头/图层记录已解析；资源只给名称 | 资源 1005/1009/1016/1019/1057、缩略图预览、图层附加块 `luni`/`lyid`/`lsct` → **已补齐** |
| ZIP | 中央目录字段齐全 | 本地文件头只有 Hex、扩展字段全部忽略、EOCD 只有摘要 → **已补齐** |
| EPUB | 语义层已完整 | 只剩 `refines` / landmarks 等细节（低价值）→ 未动 |
| PDF | 对象/字典/字符串/xref/页面树已解析 | `/Info` 日期与字段名、`/Rotate`、图像 XObject 关键项 → **已补齐** |
| AI | PDF 兼容部分全复用；PS 版只有整行 DSC 文本 | DSC 值拆字段（BoundingBox / CreationDate / Fonts）→ **已补齐** |
| CDR | 头部/版本/记录命名/cmpr 解压已做 | `ppdt` / `font` / `txsm` 等记录载荷（需对照 libcdr）→ **ppdt / font 已补齐，txsm 保留 Hex** |
| 字节序 / 文本 | BOM、编码、行分页、XML/HTML/CSS/JSON 都已解析 | 基本无字节级语义空白 |

### 0.1 本轮完成状态（已落地）

| 格式 | 落地内容 | 用例 |
| --- | --- | --- |
| PNG | `eXIf` 直接接 `tiff.context` + `iter_children`（展开即 TIFF Header / IFD0 / GPS，条目取值复用 TIFF）；`tRNS` 按颜色类型给透明色或逐项 Alpha（索引色顺带查 PLTE）、`sBIT` 给每通道有效位数与色阶、`bKGD` 给建议背景色（含 PLTE 反查）；`gAMA` / `cHRM` / `pHYs` 升级为字段（伽马值、白点与三原色 x/y、X/Y 密度 + dpi、单位） | `test_png_gif_structure.PngFieldChunkTest`（7 组） |
| GIF | 逻辑屏幕描述符 8 字段、图像描述符 7 字段、图形控制扩展 5 字段 | `test_png_gif_structure.GifStructureTest`（3 组） |
| BMP | `BI_JPEG` / `BI_PNG` 校验 SOI / PNG 签名后声明 `preview="image"` + mime；V4/V5 补 9 个 CIEXYZ 端点（s15Fixed16） | `test_bmp_psd_structure`（4 组） |
| JPEG | SOF0–SOF15 帧头（精度 / 宽高 / 分量数 / 每分量采样与量化表）、DHT 按表切分类别与码字总数、JFIF 版本 / 单位 / 密度 / 缩略图尺寸 | `test_jpeg_structure`（5 组） |
| TIFF/EXIF | 枚举含义查表（含英文侧）、GPS 度分秒 + 参考 + 海拔单位 + GPS 时间、EXIF 日期归一、XP* UTF-16LE 解码；GPS 专用编号在 Image/Exif IFD 不误标 | `test_tiff_structure.TiffSemanticsTest`（6 组） |
| PSD | 资源 1005 分辨率、1009 CMYK 背景色、1016 版权、1019/1049 角度、1057 版本信息拆字段；1015/1028/1036/1058 缩略图 28 字节头 + JPEG 预览；图层附加块 `luni` / `lyid` / `lsct` 拆字段 | `test_bmp_psd_structure.PsdResourceFieldTest`（7 组） |
| ZIP | 本地头 11 字段（含标志位译义）、扩展字段 0x5455 / 0x7875 / 0x7075 / 0x9901（未知保留字节）、EOCD 8 字段含注释 | `test_zip_structure.ZipFieldTest`（4 组） |
| PDF | `/Info` 本地化字段名 + 日期串换算（PDF 兼容版 AI 共用）、页面 `/Rotate` 与旋转后尺寸、图像 XObject 关键项补单位与含义 | `test_pdf_structure.PdfFieldTest`（4 组） |
| AI | DSC 值拆字段：BoundingBox 四边 + 尺寸、CreationDate 归一、ProcSets 成对、Fonts 逐项、其余给「值」字段 | `test_ai_cdr_structure.AiDscFieldTest`（4 组） |
| CDR | 按 libcdr 核实：`ppdt` 是封套点（u16 点数 + 4B 保留 + 坐标对 + 结点，v<600 为 s16÷1000、v≥600 为 s32÷254000）；`font` 为 ID + 字符集编码 + 名称（v≥1200 走 UTF-16LE）；`txsm` 帧结构随版本分叉，保留 Hex 并说明 | `test_ai_cdr_structure.CdrPayloadTest`（5 组） |

未做且维持「不值得」判断：PNG 反滤波、GIF LZW、BMP 像素解码、JPEG 熵编码扫描、
PSD 文字引擎/图层效果、PDF 内容流解释器、PostScript 解释、CDR 图形几何、AI PGF 数据。


**不建议投入**：PNG IDAT 解压反滤波、GIF LZW 解码、BMP 像素解码、JPEG 熵编码扫描、TIFF MakerNote 逐厂商展开、PSD 文字引擎/矢量蒙版/图层效果、PDF 内容流解释器、PostScript 语言解释、CDR 图形几何、AI PGF 私有数据。

## 1. 现有接入方式（新字段直接照这个来）

1. **字段子节点**：新增字段一律通过 `field_descriptor(data, label, pos, length, text)` 生成 `type="field"` 子节点，`value` 指向自身字节区间，前端点击即在节点框按区间读 Hex。
2. **父节点开容器**：记录 / 块节点改为 `container=True`、`has_children=True`、`child=("fields", fields)`，描述里补一句 `_M("已解析 {} 个字段", len(fields))`，与 CRW 的 [记录描述](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/crw.py#L964-L980) 一致。
3. **数值含义写进 `description`**：形如 `f"{value} (JPEG)"`、`"顺时针 90°"`、`72.0 dpi`；`description` 只放「值 + 含义」，字段名放 `label`。
4. **双语**：所有新文案必须进模块的 `_M = i18n.Catalog({...})`，中英各一份；`i18n.split` 自动填 `label_en` / `description_en`，前端 `pick(zh, en)` 回退。`test_i18n` 会拦截英文为空或残留中文。
5. **节点框能力**：内嵌图片 / XML / 文本资源在 `data_descriptor(..., preview="image"|"text"|"html", mime=...)` 里显式声明，`node_view` 据此给「预览」Tab（[判据](file:///D:/Projects/FileLancetWeb/backend/app/structure/node_view.py#L275-L318)）；未声明的字节节点只有 Hex。
6. **可复用解析器**：`tiff.context/iter_children`（EXIF）、`psd._resource_blocks`（8BIM 资源）、`meta_detail._icc_detail`（ICC 摘要）、`exif_tags.TAG_MEANINGS`、`lazy_common.palette_descriptors`。
7. **预算**：字段节点也走 100 条 / 页与探测预算；大块仍只给数据节点，不在树里内联 hexdump。

最小写法（PNG `gAMA` 字段化示意）：

```python
fields.append(field_descriptor(data, _M("伽马"), start, 4, f"{value / 100000:.5f}"))
```

## 2. 逐格式清单

### 2.1 PNG（[png.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/png.py)）

**已解析**

- 签名、块链、块长越界与 CRC 校验（[`_crc_note`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/png.py#L229-L244)）。
- IHDR 五个字段已拆成 field 子节点：宽度 / 高度 / 位深 / 颜色类型 / 压缩 / 滤波 / 隔行（[`_ihdr_fields`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/png.py#L247-L302)）。
- PLTE 逐色 `#RRGGBB`（[调色板项](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/png.py#L393-L410)）。
- tEXt / zTXt / iTXt 关键字 + 文本值 + 完整值按需取（[`_parse_text`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/png.py#L174-L221)）。
- IDAT 连续块聚合、逐块列出；IEND、未知块的 Data/CRC 字节节点。
- tIME / gAMA / cHRM / iCCP / sRGB / pHYs 目前**只有一行摘要**（[`_describe_chunk`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/png.py#L305-L334)）——算「半解析」，不要重复统计。

**可解析未解析**

> **本轮已补齐**：`eXIf`（复用 TIFF）、`tRNS` / `sBIT` / `bKGD`、`gAMA` / `cHRM` / `pHYs`；
> 表格保留立项时的现状描述。`tIME` / `sRGB` / `iCCP` / APNG / `hIST` 等仍按原判断不做。

| 块 | 现状 | 规范结构 | 能解析出的含义 | 依据 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- |
| `eXIf` | 未识别，仅 Data/CRC | 完整 TIFF/EXIF 头 + IFD | 相机/曝光/GPS 整棵 IFD（复用 `tiff.context` + `iter_children`，与 JPEG APP1 同一实现） | PNG 3rd ed. 11.3.4.4；EXIF 2.3 | 小 | 高 |
| `tRNS` | 未识别 | 按颜色类型：灰度 2B、真彩 3×2B、索引每项 1B Alpha | 透明色 / 逐色调色板 Alpha | PNG 3rd ed. 11.3.2 | 小 | 高 |
| `sBIT` | 未识别 | 每通道 1B | 各通道有效位数（如 RGB 5/6/5） | 11.3.1 | 小 | 中 |
| `bKGD` | 未识别 | 索引 1B / 灰度 2B / 真彩 6B | 建议背景色 | 11.3.4 | 小 | 中 |
| `gAMA` / `cHRM` / `pHYs` / `sRGB` | 摘要已有，无字段节点 | u32 定点；8×u32 色度；2×u32 + 单位；1B 意图 | 伽马 0.45455、白点与三原色 x/y、DPI、渲染意图 | 11.3.5 / 11.3.6 | 小 | 中 |
| `iCCP` | 只给配置名 | 名称 + 压缩方法 + zlib 剖面 | 方法字节、剖面大小；剖面语义可复用 `meta_detail._icc_detail` | ICC.1 | 中 | 低 |
| `acTL` / `fcTL` | 未识别（当普通块） | u32 帧数/循环；序列号、宽高、x/y、延迟分子分母、dispose/blend | 动画帧数、每帧时长与处置 | APNG 规范 | 小 | 中 |
| `hIST` / `sPLT` / `oFFs` / `pCAL` / `sCAL` | 未识别 | 频次数组 / 建议调色板 / 偏移 / 物理单位 | 频次、单位换算 | 11.3.x | 小 | 低 |

**不值得解析**：IDAT 解压 + 反滤波（预览已覆盖）、iDOT / vpAg / 私有块、tEXt 系列（已完整）。

### 2.2 GIF（[gif.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/gif.py)）

**已解析**：头、LSD 一行摘要（[`_iter_blocks`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/gif.py#L476-L492)）、全局/局部调色板逐色、图像数据 LZW 最小码长与子块、注释文本、NETSCAPE 循环次数、GCE 摘要、Plain Text 网格尺寸。

**可解析未解析**

> **本轮已补齐**：逻辑屏幕描述符、图像描述符、图形控制扩展三段位域。

| 节点 | 现状 | 规范结构 | 能解析出的含义 | 依据 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- |
| 逻辑屏幕描述符（6..12） | 只有摘要，无字段节点 | u16 宽 / 高 + 1B packed（GCT 标志、色深 bits4-6、排序、GCT 大小）+ 背景索引 + 像素纵横比 | 画布尺寸、调色板规模（2..256）、色深 1..8 位、像素纵横比 | GIF89a §18 | 小 | 高 |
| 图像描述符（0x2C） | 摘要 `left,top · w × h` | u16 ×4 + 1B packed（LCT 标志 / 隔行 / 排序 / 保留 / LCT 大小） | 帧位置与尺寸、是否隔行、LCT 大小 | §20 | 小 | 高 |
| 图形控制扩展（0xF9） | 摘要文本 | packed（保留 3b / 处置 3b / 用户输入 / 透明标志）+ u16 延迟 + 透明索引 | 帧延迟 0.1s、处置方式、透明色索引 | §23 | 小 | 高 |
| Plain Text（0x01） | 只有网格尺寸 | 12B：网格 left/top/w/h、cell w/h、前景/背景色索引 | 文本网格与颜色 | §25 | 小 | 低 |
| 应用扩展（0xFF） | identifier/auth + 循环 | 8B 标识 + 3B 认证码 + 子块 | `XMP DataXMP` 给 XML 文本预览、`ICCRGBG1.0` 给 ICC 剖面 | GIF89a §26 / ExifTool | 小 | 中 |

**不值得解析**：LZW 解码像素、子块逐个再拆字节。

### 2.3 BMP（[bmp.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/bmp.py)）

**已解析**

- 文件头 5 字段（类型 / 文件大小 / 两个保留 / 像素偏移）。
- DIB 头按 12 / 16 / 40 / 52 / 56 / 64 / 108 / 124 分支解析：头长度与版本名、宽高（含自上而下）、面数、位深、压缩方式、图像大小、X/Y 分辨率、调色板项数、重要色数、V4 色彩空间与三 Gamma、V5 渲染意图与 ICC 位置（[`_layout`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/bmp.py#L322-L462)）。
- 位域掩码含位移/位宽（[`_mask_text`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/bmp.py#L212-L222)）、调色板逐色、像素区行对齐校验、尾部数据。

**可解析未解析**

> **本轮已补齐**：`BI_JPEG` / `BI_PNG` 内嵌图预览、V4/V5 的 9 个 CIEXYZ 端点。

| 节点 | 现状 | 规范结构 | 能解析出的含义 | 依据 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- |
| BI_JPEG / BI_PNG（压缩 4 / 5） | 像素区只给 Hex | 像素区是完整 JPEG / PNG 文件 | 节点框直接预览内嵌图（`data_descriptor(..., preview="image", mime=...)`） | MS Learn Bitmap Storage；bmpsuite | 小 | 高 |
| V4 CIEXYZ 端点（DIB +60..95） | 未读（读完 +56 色彩空间后直接跳 +96 Gamma） | 3×CIEXYZ，每项 3×s15Fixed16 | 红/绿/蓝三原色的 XYZ 色度端点 | BITMAPV4HEADER | 小 | 中 |
| OS/2 64B 头剩余字段（halftone 等） | 未解析 | OS22XBITMAPHEADER | 半色调/打印参数（样本极少） | bmpsuite | 小 | 低 |
| 32 位调色板第 4 字节 | 显示为 RGB | 保留字节 | 无规范含义，**不要标成 Alpha** | Windows GDI | — | 不值得 |

**不值得解析**：RLE8 / RLE4 解码、像素数据解码。

### 2.4 JPEG（[jpeg.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/jpeg.py)）

**已解析**：标记链与段长容错、APP0 JFIF 版本与单位、APP1 EXIF → TIFF IFD、XMP 文本预览、APP 命名、DQT 表切分（精度/编号/表数据）、DHT 存在与 DATA 节点、COM 文本、DRI 重启间隔、SOS 分量数与扫描数据长度、RST / TEM / EOI。

**可解析未解析**

> **本轮已补齐**：SOF0–SOF15 帧头、DHT 表类别/表号/码字总数、JFIF 版本与密度。

| 段 | 现状 | 规范结构 | 能解析出的含义 | 依据 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- |
| SOF0/1/2/…（0xC0–0xCF） | 描述只有 `FF C0`，子项只有 Data | 1B 精度 + u16 高 + u16 宽 + 1B 分量数 + 每分量（id、H/V 采样、量化表号） | 图像尺寸、8/12 位精度、分量数、色度采样 4:2:0、所用量化表 | ITU-T T.81 B.2.2 | 小 | 高 |
| DHT（0xC4） | 只有「霍夫曼表」+ Data | 1B 表类别/编号 + 16B 码数 + 符号表 | DC/AC 表、表号、码字总数 | T.81 B.2.4.2 | 小 | 中 |
| APP0 JFIF | 只给版本 + dpi/dpcm | 版本 + 单位 + u16 X/Y 密度 + 缩略图 w×h + 24 位 RGB | 实际 72×72 dpi、内嵌缩略图尺寸 | JFIF 1.02 | 小 | 中 |
| APP2 ICC_PROFILE | 只给名称 | `ICC_PROFILE\0` + 1B 序号 + 1B 总数 + 分片 | 分片序号/总数（判断剖面完整性） | ICC 嵌入规范 | 小 | 低 |
| APP13 Photoshop IRB | 只给名称 + Data | `Photoshop 3.0\0` + 8BIM 资源块 | 复用 `psd._resource_blocks` 列出 8BIM 资源 | Adobe Image Resource Block | 中 | 低 |
| SOS 头 | 只给分量数 | 分量数 + 每分量（id、DC/AC 表号）+ Ss/Se/Ah/Al | 渐进式光谱选择与逐次逼近 | T.81 B.2.3 | 小 | 低 |

**不值得解析**：熵编码扫描数据、量化表 64 个系数逐个列出（Hex 足够）。

### 2.5 TIFF / EXIF（[tiff.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/tiff.py)）

**已解析**：字节序与头、IFD 链与 Exif/GPS/Interop 子 IFD、条目 12B 头、按类型格式化值（ASCII / SHORT / LONG / RATIONAL / UNDEFINED，[`_format_value`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/tiff.py#L189-L245)）、条带/瓦片数据切分、IFD 摘要（宽高 / 压缩 / 条带数）、XMP 文本预览。

**可解析未解析**

> **本轮已补齐**：枚举含义接入条目（含英文侧）、GPS 度分秒/参考/海拔/时间、
> EXIF 日期归一、XP* UTF-16LE。`SubIFDs` 与 MakerNote 仍按原判断保留。

| 项 | 现状 | 规范结构 | 能解析出的含义 | 依据 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- |
| 枚举型标签值 | 只列数字，无含义（`TAG_MEANINGS` 只在 IFD 摘要用过 Compression，[调用](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/tiff.py#L402-L405)） | 已有 20+ 组映射表 | `Compression=6 (JPEG)`、`Orientation=6 (顺时针90°)`、`Flash=0x19`、`MeteringMode`、`ResolutionUnit` … | EXIF 2.3 / TIFF 6.0 / [exif_tags.TAG_MEANINGS](file:///D:/Projects/FileLancetWeb/backend/app/services/exif_tags.py#L135-L230) | 小 | 高 |
| GPS 坐标 | `RATIONAL ×3` 原样 | 度/分/秒 + N/S/E/W + 高度参考 | `31°14'12.3"N`、正负海拔 | EXIF 2.3 §4.6.6 | 小 | 高 |
| 日期类 ASCII | 原样 `2024:01:02 03:04:05` | EXIF 日期串 | 统一成 `2024-01-02 03:04:05` 并标注时区未知 | EXIF 2.3 | 小 | 中 |
| XP* 标签（0x9C9B–0x9C9F） | BYTE 列表 | UTF-16LE 文本 | 标题 / 主题 / 作者 / 关键词 / 注释 | Microsoft XPExt | 小 | 中 |
| SubIFDs（0x014A） | 当普通 LONG 数组 | 子 IFD 偏移数组 | DNG/TIFF-EP 的预览、RAW 子 IFD 可展开 | TIFF-EP / DNG | 中 | 中 |
| MakerNote（0x927C） | UNDEFINED + Hex | 厂商私有 IFD | 属性面板已实现（[`_maker_note_detail`](file:///D:/Projects/FileLancetWeb/backend/app/services/meta_detail.py#L983-L1041)），结构树可复用但收益有限 | ExifTool | 中 | 低 |

**不值得解析**：条带/瓦片像素、缩略图 JPEG 字节（节点框已能预览）、MakerNote 全厂商覆盖。

### 2.6 PSD / PSB（[psd.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/psd.py)）

**已解析**：26B 文件头全字段、颜色模式数据段、资源块扫描（`8BIM` + ID + Pascal 名称 + 长度）与 100+ 个 ID 名称（[`_RESOURCE_IDS`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/psd.py#L348-L404)）、XMP 文本预览（[资源描述](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/psd.py#L651-L675)）、图层记录（边界 / 混合模式 / 不透明度 / 剪贴 / 名称 / 通道）、通道压缩方式、图像数据压缩与 RLE 行字节表。

**可解析未解析**（资源内容目前一律是「名称 + 裸字节」）

> **本轮已补齐**：1005 / 1009 / 1016 / 1019（含 1049）/ 1057 资源字段、
> 1015/1028/1036/1058 缩略图头 + JPEG 预览、图层附加块 `luni` / `lyid` / `lsct`。

| 资源 / 块 | 现状 | 规范结构 | 能解析出的含义 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- |
| 1005 分辨率信息 | 只有名称 | 4×s15Fixed16 + 2×u16 单位（16B） | `72 dpi` / `300 ppi` 及单位 | 小 | 高 |
| 1013 / 1064 像素纵横比 | 只有名称 | 4B / 8B double | 非方形像素比例 | 小 | 中 |
| 1009 背景色 | 只有名称 | 4×u16 | CMYK 背景色 | 小 | 中 |
| 1016 版权标志 | 只有名称 | 1B（0/1） | 是否声明版权 | 小 | 中 |
| 1019 / 1049 全局光角度 / 高度 | 只有名称 | i32 度 | 图层效果光源方向 | 小 | 低 |
| 1010 / 1011 打印标志 | 只有名称 | 1B 位标志 | 反相 / 缩放 / 裁剪标记 | 小 | 低 |
| 1057 版本信息 | 只有名称 | u32 + 1B + 两段 Unicode 字符串 | 写入/读取该文件的 Photoshop 版本 | 小 | 中 |
| 1015 / 1028 / 1036 / 1058 缩略图 | 只有名称 | JPEG / BMP / Kodak 缩略图 | 节点框直接预览缩略图（`preview="image"`） | 小 | 高 |
| 1006 / 1044 Alpha 通道名 | 只有名称 | Pascal / Unicode 字符串序列 | 通道名列表 | 小 | 低 |
| 图层附加块 `luni` / `lyid` / `lsct` / `lclr` | 只有名称 + 裸字节（[`_EXTRA_KEYS`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/psd.py#L407-L426)） | UTF-16 名称 / u32 ID / 分节类型（组起止）/ 4×u16 颜色 | 图层真实名称（中文）、图层 ID、组/结束标记、图层颜色 | 中 | 高 |
| 图层蒙版数据 | 直接跳过（[记录解析](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/psd.py#L746-L752)） | 4×i32 边界 + 默认色 + 标志 + 参数 | 蒙版尺寸 / 默认色 / 是否启用 | 中 | 中 |

**不值得解析**：`Txt2` / `TySh` 文字引擎、`vmsk` / `vsms` 矢量蒙版、`lfx2` 图层效果、`pths` 路径数据（体量大、私有细节多）。

### 2.7 ZIP（[zip_tree.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/zip_tree.py)）

**已解析**：签名、EOCD 定位（含 Zip64 定位记录与 EOCD 记录）、中央目录条目（名称 / 方法 / 压缩与原始大小 / CRC / 本地头偏移 / DOS 时间 / 加密 / Zip64）、存储条目 CRC 校验、条目数据按需解压预览与解压结构。

**可解析未解析**

> **本轮已补齐**：本地文件头和通用标志位、扩展字段 0x5455 / 0x7875 / 0x7075 / 0x9901、
> EOCD 字段与注释。版本与外部属性、Zip64 扩展字段保留字节。

| 项 | 现状 | 规范结构 | 能解析出的含义 | 依据 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- |
| 本地文件头 | 整段 Hex，仅一行长度说明（[`_entry_children`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/zip_tree.py#L586-L622)） | 4B 签名 + 2B 版本需求 + 2B 标志 + 2B 方法 + 2B 时间 + 2B 日期 + 4B CRC + 4B 压缩大小 + 4B 原始大小 + 2B 名长 + 2B 扩展长 + 名称 + 扩展 | 与中央目录交叉校验、数据描述符标记、名长/扩展长 | APPNOTE 4.3.7 | 中 | 高 |
| 通用标志位 | 仅提示「加密」 | 16 位：bit0 加密 / bit3 数据描述符 / bit11 UTF-8 名称 | 解释本地头大小为何为 0、文件名编码 | APPNOTE 4.4.4 | 小 | 中 |
| 扩展字段 0x5455（UT） | 完全忽略 | 1B 标志 + 3×u32 Unix 时间 | 比 DOS 时间精确的修改/访问/创建时间 | Info-ZIP 扩展 | 小 | 中 |
| 扩展字段 0x7075（up） | 忽略 | 版本 + CRC32 + UTF-8 路径 | 非 ASCII 文件名的正确名称 | Info-ZIP | 小 | 中 |
| 扩展字段 0x7875（ux） | 忽略 | 版本 + UID / GID 变长整数 | 原始属主 | Info-ZIP | 小 | 低 |
| 扩展字段 0x9901（AES） | 忽略（方法 99 只给名称） | 版本 / 厂商 / 强度 / 真实方法 | AES-256 + deflate 等 | AE-2 | 小 | 低 |
| 版本与外部属性 | 未显示 | 2B 版本（高字节宿主 OS、低字节规范版本）+ 4B 外部属性 | 创建系统（Unix/FAT/NTFS）、Unix 权限位 | APPNOTE 4.4.2 / 4.4.15 | 小 | 中 |
| EOCD 字段与注释 | 整段 Hex + 摘要 | 磁盘号 / 本盘条目 / 总条目 / 目录大小与偏移 / 注释长度 / 注释 | 注释文本、分卷信息 | APPNOTE 4.3.16 | 小 | 中 |

**不值得解析**：压缩数据本体、数据描述符内容（中央目录已给权威值）。

### 2.8 EPUB（[epub.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/epub.py)）

**已解析**：`mimetype` 校验（媒体类型 / 是否首个 / 是否存储）、container.xml → OPF → 元数据 / 清单 / 阅读顺序 / 指南、NCX 与 nav.xhtml 的章节树、资源节点接到节点框（[`_resource_attach`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/epub.py#L201-L231)）。

**可解析未解析**（均低价值）

| 项 | 现状 | 说明 | 量级 | 优先级 |
| --- | --- | --- | --- | --- |
| OPF `<meta property>` 的 `refines` 关系 | 只显示 property 与文本 | EPUB 3 可表达主标题/副标题/角色 | 小 | 低 |
| NCX `pageList` / nav `landmarks` | 只取 navMap / `nav[type=toc]` | 页码表与地标 | 小 | 低 |
| 条目级 ZIP 字段 | 复用 ZIP | 跟随 ZIP 的改进 | — | 跟随 ZIP |

**不值得解析**：章节正文二次解析（书籍预览已覆盖）。

### 2.9 PDF（[pdf.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/pdf.py)）

**已解析**：对象解析（字典 / 数组 / 名字 / 数字 / 字符串按 UTF-16BE/LE/UTF-8/Latin-1 解码）、xref 表与 xref 流、trailer、对象流内部对象、页面树与 MediaBox、流解码（Flate / JPEG / JPX）、xref 行语义、加密标记。

**可解析未解析**

> **本轮已补齐**：`/Info` 字段名与日期串、页面 `/Rotate` 与旋转后尺寸、
> 图像 XObject 关键项的单位与含义。内容流解释器维持「不值得」。

| 项 | 现状 | 规范结构 | 能解析出的含义 | 依据 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- |
| `/Info` 日期 | 字符串已解码但保留 `D:20240102030405+08'00'` | PDF 日期串 | 本地时间、时区偏移 | ISO 32000-1 §7.9.4 | 小 | 高 |
| `/Info` 字段名 | 键原样（Title / Author …） | 文档信息字典 | 标题 / 作者 / 主题 / 关键词 / 生成程序 的中文名 | §14.3.3 | 小 | 高 |
| 页面 `/Rotate` | 页面描述只给 MediaBox 与 /Contents | 0/90/180/270 | 页面显示旋转、实际可视尺寸 | §7.7.3.3 | 小 | 中 |
| 字典名字值（`/Type` `/Subtype` `/Filter` `/ColorSpace`） | 原样 `/Page`、`/FlateDecode` | Name 对象 | 对象用途、过滤器全称与缩写对应 | §7.9.6 / §7.4 | 小 | 中 |
| 图像 XObject 关键项（`/Width` `/Height` `/BitsPerComponent` `/ColorSpace` `/Decode`） | 字段节点原样值 | Image XObject | 嵌图尺寸、位深、色彩空间、反相 | §8.9.5 | 小 | 中 |
| 加密字典（`/V` `/R` `/Length` `/P`） | 只提示已加密 | 标准安全处理器 | 加密算法版本与密钥长度 | §7.6.1 | 小 | 低 |
| 内容流操作符 | 只当文本 / Flate 流 | 内容流语法 | 需解释器，收益低 | §8.2 | 大 | 不值得 |

**结构限制备注**：字典字段节点的 `start/end` 恒为 0（[`_field_descriptor`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/pdf.py#L1073-L1104)），所以字段无法跳 Hex——这不是字段语义问题，但做「字段级解析」时会被一起问到。

### 2.10 AI（[ai.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/ai.py)）

**已解析**：容器形态判定（PDF 兼容 / PostScript）、PDF 部分全复用 PDF 适配器、`/AIPrivateData` 标记定位（不解码）、DSC 头注释逐行、`%%Page` 标记、正文文本预览、`%%EOF`。

**可解析未解析**

> **本轮已补齐**：BoundingBox 四边 + 尺寸、CreationDate 归一、ProcSets 成对、
> Fonts 逐项、其余 `%%Key: value` 给「值」字段。PGF 与 PostScript 解释维持不做。

| 项 | 现状 | 规范结构 | 能解析出的含义 | 依据 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- | --- |
| `%%BoundingBox` / `%%HiResBoundingBox` | 整行文本 | DSC 注释，4 个数 | `0 0 595 842` → A4 @72dpi；画布尺寸 | Adobe DSC 3.0 | 小 | 中 |
| `%%CreationDate` / `%%Title` / `%%DocumentFonts` / `%%Pages` | 整行文本 | DSC | 创建时间、字体清单、页数（与 `%%Page` 交叉校验） | DSC 3.0 | 小 | 中 |
| AI 私有（PGF）数据 | 只给标记偏移 | 未公开格式 | — | ExifTool 社区文档 | 大 | 不值得 |
| PostScript 正文 | 一个文本数据节点 | PostScript 语言 | 需解释器 | PLRM | 大 | 不值得 |

### 2.11 CDR（[cdr.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/cdr.py)）

**已解析**：RIFF 头 / 声明长度 / 表单类型与版本换算、`vrsn` / `fver` 版本块、记录与 LIST 命名（40 个 FOURCC）、嵌套展开与上限、`cmpr` 解压 + 块长度表 + 记录流再解析（[`decode_cmpr`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/cdr.py#L431-L481)）。

**可解析未解析**（记录载荷目前一律是「名称 + 裸字节」）

> **本轮已补齐**：`ppdt`、`font`。核实结论：`ppdt` **不是页面尺寸**，而是封套点
> （u16 点数 + 4 B 保留 + 坐标对 + 结点；v<600 为 s16÷1000、v≥600 为 s32÷254000）；
> `font` 为 u16 ID + 字符集编码（v≥500）+ 名称（v≥1200 UTF-16LE）；`txsm` 的帧结构
> 随版本分 5/6/16 三套，保持 Hex 并在描述里说明。

| 记录 | 现状 | 规范结构（需对照 libcdr） | 能解析出的含义 | 量级 | 优先级 |
| --- | --- | --- | --- | --- | --- |
| `ppdt`（封套点，**非页面尺寸**） | 只有名称 | `readPpdt`：u16 点数 + 跳过 4 B + 坐标对（16/32 位精度）+ u32 结点；页面尺寸来自 `loda` 的 `0x4aba` 参数 | 封套控制点与结点（英寸） | 小 | 中 |
| `font` | 只有名称 | 字体名 / 样式记录 | 文档字体清单 | 中 | 低 |
| `txsm` 文本 | 只有名称 | 文本内容记录 | 文档中的文字 | 中 | 低 |
| `doc ` | 只有名称 | 文档信息 | 文档级设置 | 中 | 低 |
| 记录名表 | 覆盖 40 个标识 | libcdr FOURCC 全表 | 更多记录可命名 | 小 | 中 |
| `fill` / `fild` / `outl` | 只有名称 | 填充 / 轮廓参数 | 颜色与线宽 | 大 | 低 |

**不值得解析**：图形对象几何（libcdr 级别）、OLE 内嵌对象、ICC 剖面内容。

### 2.12 字节序 / 文本类（[markup_tree.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/markup_tree.py)、[json_tree.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/json_tree.py)、[css_tree.py](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/css_tree.py)）

**已解析**：UTF-8 BOM 独立节点（[`bom_descriptor`](file:///D:/Projects/FileLancetWeb/backend/app/structure/adapters/lazy_common.py#L689-L704)）、编码检测与切换（[`detect_encoding`](file:///D:/Projects/FileLancetWeb/backend/app/services/text_service.py#L24-L45)）、文本按行分页、XML/HTML 标签 / 属性 / 文本节点、CSS 规则、JSON 路径展开。

**可解析未解析**：基本没有字节级语义空白。可选增强项（低价值）：JSON 标量标注类型、XML 命名空间前缀与 URI 展开、CSS 颜色 / 长度单位换算。

**不值得解析**：把文本内容再拆成「字节含义」。

## 3. 建议第一批（全部为「小」、规范明确、可复用现有解析器）

> 状态：以下 1–6 与第二批列出的项均已完成（见 0.1），本节目录保留作为验收口径。

1. **PNG**：`eXIf` 接 TIFF（复用 `tiff.context` + `iter_children`）；`tRNS` / `sBIT` / `bKGD` 按颜色类型解析；`gAMA` / `cHRM` / `pHYs` 从摘要升级为字段节点。
2. **JPEG**：SOF0/1/2 帧头字段（精度 / 高 / 宽 / 分量 / 采样 / 量化表）+ DHT 表类别与码数 + JFIF 密度。
3. **TIFF/EXIF**：把 `exif_tags.TAG_MEANINGS` 接入条目描述（与 IFD 摘要口径统一）；GPS 度分秒换算；EXIF 日期格式化；`XP*` 按 UTF-16LE 解码。
4. **GIF**：LSD / 图像描述符 / GCE 三段位域拆成字段节点（定长、无压缩，风险最低）。
5. **PSD**：资源 1005 分辨率、1009 背景色、1016 版权、1019 角度、1057 版本；缩略图资源（1015/1028/1036/1058）声明 `preview="image"`。
6. **BMP**：`BI_JPEG` / `BI_PNG` 像素区声明图片预览；补 V4 CIEXYZ 端点。

第二批：ZIP 本地头 / 标志位 / 扩展字段 / EOCD；PDF `/Info` 日期与字段名、页面 `/Rotate`；PSD 图层附加块 `luni` / `lyid` / `lsct`；AI DSC 值拆解；CDR `ppdt` / `font` / `txsm`。

理由：这批项都能直接落在「字段子节点 + 描述写含义」的既有框架里，不引入新解码器，也不会打破 100 条/页与探测预算；风险集中在 TIFF 枚举值映射的覆盖率与 PSD 资源长度校验。

## 4. 落地时的注意事项

- 先看既有回归样例：[test_cr2_crw_structure.py](file:///D:/Projects/FileLancetWeb/backend/tests/test_cr2_crw_structure.py) 里对 `label_en` / 字段数量的断言方式，照此补各格式用例。
- 文案表由 [test_i18n](file:///D:/Projects/FileLancetWeb/backend/tests/test_i18n.py#L134-L150) 强制中英齐全，新增 `_M("…")` 必须同时给英文，否则测试失败。
- 字段区间必须夹在「记录/块」边界内（CRW 的 `_add_field` 已给出范式），避免截断文件读到相邻数据。
- 内嵌图片/文本只有显式声明 `preview` 才会出现「预览」Tab；不要按字节内容嗅探（[node_view 判据](file:///D:/Projects/FileLancetWeb/backend/app/structure/node_view.py#L275-L318)）。
- 未知/超出规范的取值保持十六进制原样并标注 `未知`，不要猜测含义（与 CRW 的 `_IMAGE_FORMATS.get(code, 未知格式 0x…)` 一致）。
