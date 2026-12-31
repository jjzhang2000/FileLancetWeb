// EPUB 书籍预览 E2E：多章 + 内嵌图片 + nav.xhtml/ncx 目录的真实电子书。
// 用法：先启动后端（127.0.0.1:8000）与 vite preview（4173），再
//   cd frontend && npm run e2e:epub-preview -- http://localhost:4173/filelancet/
// 浏览器、临时目录与 profile 全部固定在项目 .tmp 下（见 .trae/agents.md）。
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(HERE, '..', '..')
const TMP_ROOT = path.join(REPO_ROOT, '.tmp')
const TMP_DIR = path.join(TMP_ROOT, 'tmp')
const BROWSERS_PATH = path.join(TMP_ROOT, 'browsers')
const PROFILE_DIR = path.join(TMP_ROOT, 'browser', 'profile')
const FIXTURES_DIR = path.join(TMP_ROOT, 'fixtures', 'epub-preview')
// 截图只是临时产物：落在 .tmp/shots（每轮清理），不进版本库
const SHOTS_DIR = path.join(TMP_ROOT, 'shots')
const PAGE_SHOTS_DIR = path.join(SHOTS_DIR, 'epub-pages')

const argv = process.argv.slice(2)
// 持久 profile 会残留手选语言：用 ?lang=zh 固定中文，避免默认语言变化让中文选择器失效
const BASE_URL =
  argv.find((arg) => !arg.startsWith('--')) ?? 'http://localhost:4173/filelancet/'
const TARGET_URL = withLang(BASE_URL, 'zh')

function withLang(url, lang) {
  const parsed = new URL(url)
  parsed.searchParams.set('lang', lang)
  return parsed.toString()
}

for (const dir of [TMP_DIR, BROWSERS_PATH, PROFILE_DIR, FIXTURES_DIR, SHOTS_DIR]) {
  fs.mkdirSync(dir, { recursive: true })
}
process.env.TMP = TMP_DIR
process.env.TEMP = TMP_DIR
process.env.PLAYWRIGHT_BROWSERS_PATH = BROWSERS_PATH

const browsers = fs.readdirSync(BROWSERS_PATH).filter((name) => name.startsWith('chromium'))
if (browsers.length === 0) {
  throw new Error('未发现已安装浏览器，请先执行 npm run e2e:install（只装一次）')
}

// ---------------------------------------------------------------------------
// fixture：极简 ZIP 写入 + 多章电子书
// ---------------------------------------------------------------------------

const CRC_TABLE = (() => {
  const table = new Int32Array(256)
  for (let n = 0; n < 256; n += 1) {
    let c = n
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    table[n] = c
  }
  return table
})()

function crc32(buffer) {
  let crc = -1
  for (const byte of buffer) crc = CRC_TABLE[(crc ^ byte) & 0xff] ^ (crc >>> 8)
  return (crc ^ -1) >>> 0
}

function buildZip(entries) {
  const chunks = []
  const central = []
  let offset = 0
  for (const entry of entries) {
    const name = Buffer.from(entry.name, 'utf8')
    const raw = Buffer.isBuffer(entry.data) ? entry.data : Buffer.from(entry.data, 'utf8')
    const method = entry.method ?? 8
    const body = method === 8 ? zlib.deflateRawSync(raw) : raw
    const crc = crc32(raw)

    const local = Buffer.alloc(30)
    local.writeUInt32LE(0x04034b50, 0)
    local.writeUInt16LE(20, 4)
    local.writeUInt16LE(0, 6)
    local.writeUInt16LE(method, 8)
    local.writeUInt16LE(0, 10)
    local.writeUInt16LE(0x5a21, 12)
    local.writeUInt32LE(crc, 14)
    local.writeUInt32LE(body.length, 18)
    local.writeUInt32LE(raw.length, 22)
    local.writeUInt16LE(name.length, 26)
    local.writeUInt16LE(0, 28)
    chunks.push(local, name, body)

    const cd = Buffer.alloc(46)
    cd.writeUInt32LE(0x02014b50, 0)
    cd.writeUInt16LE(20, 4)
    cd.writeUInt16LE(20, 6)
    cd.writeUInt16LE(0, 8)
    cd.writeUInt16LE(method, 10)
    cd.writeUInt16LE(0, 12)
    cd.writeUInt16LE(0x5a21, 14)
    cd.writeUInt32LE(crc, 16)
    cd.writeUInt32LE(body.length, 20)
    cd.writeUInt32LE(raw.length, 24)
    cd.writeUInt16LE(name.length, 28)
    cd.writeUInt16LE(0, 30)
    cd.writeUInt16LE(0, 32)
    cd.writeUInt16LE(0, 34)
    cd.writeUInt16LE(0, 36)
    cd.writeUInt32LE(0, 38)
    cd.writeUInt32LE(offset, 42)
    central.push(cd, name)

    offset += local.length + name.length + body.length
  }
  const cdBuffer = Buffer.concat(central)
  const eocd = Buffer.alloc(22)
  eocd.writeUInt32LE(0x06054b50, 0)
  eocd.writeUInt16LE(entries.length, 8)
  eocd.writeUInt16LE(entries.length, 10)
  eocd.writeUInt32LE(cdBuffer.length, 12)
  eocd.writeUInt32LE(offset, 16)
  return Buffer.concat([...chunks, cdBuffer, eocd])
}

function pngChunk(type, payload) {
  const head = Buffer.alloc(8)
  head.writeUInt32BE(payload.length, 0)
  head.write(type, 4, 'ascii')
  const crc = Buffer.alloc(4)
  crc.writeUInt32BE(crc32(Buffer.concat([head.subarray(4), payload])), 0)
  return Buffer.concat([head, payload, crc])
}

/** 纯色 PNG：大图用来验证「单张图超过一页时等比缩到一页内」 */
function buildPng(width, height) {
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(width, 0)
  ihdr.writeUInt32BE(height, 4)
  ihdr[8] = 8
  ihdr[9] = 2
  const row = Buffer.alloc(1 + width * 3)
  for (let x = 0; x < width; x += 1) {
    row[1 + x * 3] = 240
    row[2 + x * 3] = 139
    row[3 + x * 3] = 177
  }
  const rows = []
  for (let y = 0; y < height; y += 1) rows.push(row)
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    pngChunk('IHDR', ihdr),
    pngChunk('IDAT', zlib.deflateSync(Buffer.concat(rows))),
    pngChunk('IEND', Buffer.alloc(0)),
  ])
}

const CONTAINER = `<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
`

const OPF = `<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="BookId">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>分页预览测试书</dc:title>
    <dc:language>zh-CN</dc:language>
  </metadata>
  <manifest>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="cover" href="images/cover.png" media-type="image/png"/>
    <item id="pic2" href="images/pic2.png" media-type="image/png"/>
    <item id="pic3" href="images/pic3.png" media-type="image/png"/>
    <item id="ch1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="chapter2.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch3" href="chapter3.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine toc="ncx">
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
    <itemref idref="ch3"/>
  </spine>
</package>
`

const NCX = `<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <navMap>
    <navPoint id="np1" playOrder="1">
      <navLabel><text>第一章 起</text></navLabel><content src="chapter1.xhtml"/>
    </navPoint>
    <navPoint id="np2" playOrder="2">
      <navLabel><text>第二章 承</text></navLabel><content src="chapter2.xhtml"/>
    </navPoint>
    <navPoint id="np3" playOrder="3">
      <navLabel><text>第三章 结</text></navLabel><content src="chapter3.xhtml"/>
    </navPoint>
  </navMap>
</ncx>
`

const NAV = `<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
  <head><title>目录</title></head>
  <body>
    <nav epub:type="toc"><ol>
      <li><a href="chapter1.xhtml">第一章 起</a></li>
      <li><a href="chapter2.xhtml">第二章 承</a></li>
      <li><a href="chapter3.xhtml">第三章 结</a></li>
    </ol></nav>
  </body>
</html>
`

function paragraphs(count, prefix) {
  return Array.from(
    { length: count },
    (_, index) =>
      `<p>${prefix}第 ${index + 1} 段：这一段用于验证整页分页与「段落不跨页」，长度足够折成多行，` +
      `折行之后仍然整段留在同一页里。</p>`
  ).join('')
}

/** 单段超过一页高度的超长段落：验证按行续排的降级 */
const LONG_PARAGRAPH = `<p>超长段落开始。${'这一段没有换行也没有分块，专门用来验证单段超过一页高度时按行分页。'.repeat(60)}超长段落结束。</p>`

function xhtml(title, body) {
  return `<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>${title}</title></head>
  <body>${body}</body>
</html>
`
}

const CHAPTER1 = xhtml(
  '第一章 起',
  `<h1>第一章 起</h1>
   <img src="images/cover.png" alt="封面大图"/>
   ${paragraphs(8, '起始段')}
   <h2>小节标题</h2>
   ${paragraphs(6, '正文段')}
   <ul>
     <li>列表项一：验证列表项不被劈开</li>
     <li>列表项二：验证列表项不被劈开</li>
     <li>列表项三：验证列表项不被劈开</li>
     <li>列表项四：验证列表项不被劈开</li>
     <li>列表项五：验证列表项不被劈开</li>
     <li>列表项六：验证列表项不被劈开</li>
   </ul>
   ${paragraphs(6, '续排段')}
   ${LONG_PARAGRAPH}
   ${paragraphs(4, '收尾段')}`
)

const CHAPTER2 = xhtml(
  '第二章 承',
  `<h1>第二章 承</h1>
   <p>这一段含<strong>加粗强调</strong>、<em>斜体强调</em>、<b>粗体标签</b>、<i>斜体标签</i>、
      <u>下划线</u>、<s>删除线</s>，以及行内代码 <code>npm run build</code>，用来验证行内语义没有丢。</p>
   <h2>二级标题</h2>
   <p>二级标题下的正文，用于比较字号与上下间距。</p>
   <h3>三级标题</h3>
   <p>三级标题下的正文。</p>
   <h4>四级标题</h4>
   <p>四级标题下的正文。</p>
   <p class="title1">class 驱动的章标题</p>
   <p class="normaltext">class 驱动的正文段落，应保持段落。</p>
   <p><b>整段加粗的小标题</b></p>
   <p class="tz">图 2：class 驱动的图注</p>
   <ul>
     <li>无序列表项一</li>
     <li>无序列表项二</li>
   </ul>
   <ol>
     <li>有序列表项一</li>
     <li>有序列表项二</li>
   </ol>
   <blockquote><p>引用段落：左侧应有竖线，文字色弱化。</p></blockquote>
   <pre><code>const a = 1
const b = 2</code></pre>
   <table>
     <caption>表格标题</caption>
     <thead><tr><th>表头一</th><th>表头二</th></tr></thead>
     <tbody><tr><td>单元格一</td><td>单元格二</td></tr></tbody>
   </table>
   <figure>
     <img src="images/pic2.png" alt="插图二"/>
     <figcaption>图 1：图文混排的图注</figcaption>
   </figure>
   <hr/>
   ${paragraphs(10, '第二章段')}
   <img src="images/pic3.png" alt="插图三"/>
   ${paragraphs(8, '第二章末段')}`
)

const CHAPTER3 = xhtml(
  '第三章 结',
  `<h1>第三章 结</h1>${paragraphs(2, '结尾段')}`
)

function writeFixture() {
  const epub = buildZip([
    { name: 'mimetype', data: 'application/epub+zip', method: 0 },
    { name: 'META-INF/container.xml', data: CONTAINER },
    { name: 'OEBPS/content.opf', data: OPF },
    { name: 'OEBPS/toc.ncx', data: NCX },
    { name: 'OEBPS/nav.xhtml', data: NAV },
    { name: 'OEBPS/images/cover.png', data: buildPng(600, 800) },
    { name: 'OEBPS/images/pic2.png', data: buildPng(320, 180) },
    { name: 'OEBPS/images/pic3.png', data: buildPng(240, 320) },
    { name: 'OEBPS/chapter1.xhtml', data: CHAPTER1 },
    { name: 'OEBPS/chapter2.xhtml', data: CHAPTER2 },
    { name: 'OEBPS/chapter3.xhtml', data: CHAPTER3 },
  ])
  const target = path.join(FIXTURES_DIR, 'epub-preview.epub')
  fs.writeFileSync(target, epub)
  return target
}

// ---------------------------------------------------------------------------
// 断言工具
// ---------------------------------------------------------------------------

const failures = []
function check(condition, message) {
  if (condition) {
    console.log(`  PASS ${message}`)
  } else {
    failures.push(message)
    console.log(`  FAIL ${message}`)
  }
}

function near(a, b, tolerance = 1.5) {
  return Math.abs(a - b) <= tolerance
}

const fixture = writeFixture()
const pw = await import(
  `file:///${path.join(HERE, '..', 'node_modules', 'playwright', 'index.js').replace(/\\/g, '/')}`
)
const { chromium } = pw.default ?? pw
const context = await chromium.launchPersistentContext(PROFILE_DIR, {
  headless: true,
  locale: 'zh-CN',
  viewport: { width: 1440, height: 1000 },
})

/** 预览卡片：内容区里带 epub-flow 的圆角卡片 */
const cardOf = (page) =>
  page.locator('div.rounded-2xl.border', { has: page.locator('.epub-flow') }).first()
const tabButton = (page, name) => page.getByRole('button', { name, exact: true })

async function upload(page, filePath) {
  await page.setInputFiles('#file-upload', filePath)
  // EPUB 默认停在预览 Tab：等标签栏出现即可（结构框此时是隐藏挂载）
  await page.getByRole('button', { name: '结构', exact: true }).waitFor({ timeout: 30000 })
  await page.waitForTimeout(200)
}

/** 等首章渲染完成并完成一次分页标定 */
async function waitReady(page) {
  const card = cardOf(page)
  await card.locator('.epub-paged').waitFor({ state: 'visible', timeout: 30000 })
  await page.waitForFunction(
    () => /第 \d+ \/ \d+ 页/.test(document.body.innerText),
    undefined,
    { timeout: 30000 }
  )
  await page.waitForTimeout(350)
}

async function barText(card) {
  const text = await card
    .locator('div.shrink-0.flex.items-center.gap-2')
    .first()
    .innerText()
  return text.replace(/\s+/g, ' ').trim()
}

/** 从翻页栏读出「第 x / y 页 · 第 i / n 章」 */
async function paging(card) {
  const text = await barText(card)
  const matched = text.match(/第 (\d+) \/ (\d+) 页 · 第 (\d+) \/ (\d+) 章/)
  if (!matched) throw new Error(`翻页栏文本无法解析：${text}`)
  return {
    page: Number(matched[1]),
    pageCount: Number(matched[2]),
    chapter: Number(matched[3]),
    chapterCount: Number(matched[4]),
    text,
  }
}

/** 正文当前的横向位移（页序号 × 页宽）与内容框实测尺寸 */
async function metrics(card) {
  return card.locator('.epub-paged').evaluate((flow) => {
    const clip = flow.parentElement
    const matched = /translateX\((-?[\d.]+)px\)/.exec(flow.style.transform || '')
    return {
      offsetX: matched ? Number(matched[1]) : 0,
      pageWidth: clip.clientWidth,
      pageHeight: clip.clientHeight,
      clipOverflowX: getComputedStyle(clip).overflowX,
    }
  })
}

/**
 * 分页体检：逐元素检查「不可分割单元」是否被跨页劈开。
 * - 段落/标题/列表项/图片：clientRects 必须只有 1 段（超长段落除外，它按行续排）；
 * - 任何行盒都不能跨列（无半行）、也不能超出页高；
 * - 每一列都必须有内容（无空白页）；大图必须缩到一页内且保持比例。
 */
async function paginationReport(card) {
  return card.locator('.epub-paged').evaluate((flow) => {
    const clip = flow.parentElement
    const pageW = clip.clientWidth
    const pageH = clip.clientHeight
    const flowBox = flow.getBoundingClientRect()
    const origin = flowBox.left
    const top = flowBox.top
    const unitSelector = 'p, h1, h2, h3, li, img, figure, pre, blockquote, tr'
    const fragmented = []
    const crossColumn = []
    const outOfPage = []
    const columns = new Set()
    let maxRight = 0

    for (const element of flow.querySelectorAll(unitSelector)) {
      const rects = [...element.getClientRects()]
      if (rects.length === 0) continue
      const text = (element.textContent || '').trim().slice(0, 10)
      const isLongParagraph = text.startsWith('超长段落开始')
      if (rects.length > 1 && !isLongParagraph) {
        fragmented.push(`${element.tagName}:${text}(${rects.length})`)
      }
      for (const rect of rects) {
        const left = rect.left - origin
        const column = Math.floor((left + 0.5) / pageW)
        columns.add(column)
        maxRight = Math.max(maxRight, rect.right - origin)
        if (rect.right - origin - column * pageW > pageW + 1.5) {
          crossColumn.push(`${element.tagName}:${text}`)
        }
        if (rect.top < top - 1.5 || rect.bottom > top + pageH + 1.5) {
          outOfPage.push(`${element.tagName}:${text}`)
        }
      }
    }

    const lineBreaks = []
    for (const element of flow.querySelectorAll('p, h1, h2, h3, li')) {
      const range = document.createRange()
      range.selectNodeContents(element)
      for (const rect of range.getClientRects()) {
        const column = Math.floor((rect.left - origin + 0.5) / pageW)
        if (rect.right - origin - column * pageW > pageW + 1.5) {
          lineBreaks.push(`跨列:${(element.textContent || '').trim().slice(0, 10)}`)
        }
        if (rect.bottom > top + pageH + 1.5) {
          lineBreaks.push('行超出页高')
        }
      }
    }

    const pageCount = Math.max(1, Math.ceil(maxRight / pageW - 0.01))
    const blankPages = []
    for (let index = 0; index < pageCount; index += 1) {
      if (!columns.has(index)) blankPages.push(index + 1)
    }

    const images = [...flow.querySelectorAll('img')].map((img) => {
      const rect = img.getBoundingClientRect()
      return {
        naturalWidth: img.naturalWidth,
        width: Math.round(rect.width),
        height: Math.round(rect.height),
      }
    })

    return {
      pageW,
      pageH,
      pageCount,
      fragmented,
      crossColumn,
      outOfPage,
      lineBreaks,
      blankPages,
      images,
    }
  })
}

async function rectOf(locator) {
  return locator.evaluate((el) => {
    const box = el.getBoundingClientRect()
    return { top: box.top + window.scrollY, height: box.height, width: box.width }
  })
}

const pageMetrics = (page) =>
  page.evaluate(() => ({
    scrollHeight: document.documentElement.scrollHeight,
    overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    footerTop:
      (document.querySelector('footer')?.getBoundingClientRect().top ?? 0) + window.scrollY,
  }))

async function clickNext(page, card, wait = 260) {
  await card.getByTitle('下一页').click()
  await page.waitForTimeout(wait)
}

try {
  const page = context.pages()[0] ?? (await context.newPage())
  const response = await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded' })
  if (!response || !response.ok()) throw new Error(`页面打开失败：${TARGET_URL}`)

  console.log('[1] 标签栏：预览置首并默认选中')
  await upload(page, fixture)
  await waitReady(page)
  const card = cardOf(page)
  const tabTexts = (
    await page.getByRole('button').filter({ hasText: /^(预览|结构|源文|Hex)$/ }).allInnerTexts()
  ).map((text) => text.trim())
  check(tabTexts.join(',') === '预览,结构,Hex', `EPUB 标签顺序为 预览/结构/Hex：${tabTexts.join(',')}`)
  check(
    await tabButton(page, '预览').evaluate((el) => el.className.includes('border-primary')),
    '默认选中预览 Tab'
  )
  check((await page.locator('.epub-paged').count()) === 1, '预览只渲染一份书籍正文')

  console.log('[2] 首屏：按内容框宽高排版、图片出图、无内部与横向滚动')
  const first = await paging(card)
  const size1440 = await metrics(card)
  check(first.page === 1 && first.chapter === 1, `首屏停在第 1 页第 1 章：${first.text}`)
  check(first.pageCount > 1, `第一章按内容框高度切成多页：${first.pageCount} 页`)
  check(first.chapterCount === 3, `章节数取自 OPF spine：${first.chapterCount} 章`)
  check(near(size1440.offsetX, 0), '首屏正文未被位移')
  check(size1440.pageWidth > 300 && size1440.pageHeight > 200, `页宽页高取内容框实测值：${size1440.pageWidth}×${size1440.pageHeight}`)
  check(size1440.clipOverflowX === 'hidden', '内容框裁切溢出：一页一屏、无内部滚动条')

  await card.locator('img[data-epub-path]').first().waitFor({ timeout: 10000 })
  check(
    await card
      .locator('img')
      .first()
      .evaluate((img) => img.complete && img.naturalWidth > 0),
    '内嵌图片按包内相对路径解析并渲染成功'
  )
  check((await pageMetrics(page)).overflowX <= 1, '预览页无横向滚动')

  const structureCard = page
    .locator('div.rounded-2xl.border', { has: page.getByText('规范定义：') })
    .first()
  const cardRect = await rectOf(card)
  const structureRect = await rectOf(structureCard)
  check(near(cardRect.height, structureRect.height), '预览卡片与结构卡片同高（沿用同一内容框高度）')

  console.log('[3] 翻页栏：下一页/上一页按页翻，位移整页宽')
  await clickNext(page, card)
  const second = await paging(card)
  check(second.page === 2 && second.chapter === 1, `下一页翻到第 2 页：${second.text}`)
  const afterNext = await metrics(card)
  check(near(afterNext.offsetX, -afterNext.pageWidth, 2), `正文正好左移一页宽：${afterNext.offsetX} / ${-afterNext.pageWidth}`)

  await card.getByTitle('上一页').click()
  await page.waitForTimeout(260)
  const back = await paging(card)
  check(back.page === 1 && near((await metrics(card)).offsetX, 0), '上一页回到第 1 页且位移归零')

  console.log('[4] 滚轮：一次手势只翻一页')
  await card.hover()
  await page.mouse.wheel(0, 400)
  await page.waitForTimeout(180)
  const wheelOne = await paging(card)
  check(wheelOne.page === 2, `滚轮下滚一次只翻一页：${wheelOne.text}`)
  await page.mouse.wheel(0, 400)
  await page.waitForTimeout(120)
  const wheelStuck = await paging(card)
  check(wheelStuck.page === 2, '同一次手势内的后续滚轮事件不连翻')
  await page.waitForTimeout(350)
  await page.mouse.wheel(0, 400)
  await page.waitForTimeout(180)
  const wheelTwo = await paging(card)
  check(wheelTwo.page === 3, `间隔后的新手势再翻一页：${wheelTwo.text}`)

  console.log('[5] 跨章续页：本章末页继续翻到下一章第一页')
  let guard = 0
  let state = await paging(card)
  while (state.chapter === 1 && guard < 40) {
    await clickNext(page, card)
    state = await paging(card)
    guard += 1
  }
  check(state.chapter === 2 && state.page === 1, `第一章末页继续翻进入第二章第 1 页：${state.text}`)
  check(state.text.includes('第二章 承'), '翻页栏显示当前章节标题')
  check(near((await metrics(card)).offsetX, 0), '跨章后正文从该章第一页开始')

  await card.getByTitle('上一页').click()
  await page.waitForTimeout(600)
  const prevChapter = await paging(card)
  check(
    prevChapter.chapter === 1 && prevChapter.page === prevChapter.pageCount,
    `上一页从第二章第 1 页回到第一章末页：${prevChapter.text}`
  )
  await clickNext(page, card)
  const forwardAgain = await paging(card)
  check(forwardAgain.chapter === 2 && forwardAgain.page === 1, '再次下一页回到第二章第 1 页')

  console.log('[5.5] 正文排版层级：标题/强调/列表/引用/代码/表格/图注')
  const typo = await card.locator('.epub-paged').evaluate((flow) => {
    const pick = (selector) => {
      const element = flow.querySelector(selector)
      if (!element) return null
      const style = getComputedStyle(element)
      return {
        fontSize: parseFloat(style.fontSize),
        fontWeight: Number(style.fontWeight),
        fontStyle: style.fontStyle,
        color: style.color,
        marginTop: parseFloat(style.marginTop),
        marginBottom: parseFloat(style.marginBottom),
        listStyle: style.listStyleType,
        decoration: style.textDecorationLine,
        borderLeft: parseFloat(style.borderLeftWidth),
        borderTop: parseFloat(style.borderTopWidth),
        fontFamily: style.fontFamily,
        background: style.backgroundColor,
        textAlign: style.textAlign,
        paddingLeft: parseFloat(style.paddingLeft),
        maxWidth: style.maxWidth,
      }
    }
    return {
      p: pick('p'),
      h1: pick('h1'),
      h2: pick('h2'),
      h3: pick('h3'),
      h4: pick('h4'),
      strong: pick('strong'),
      em: pick('em'),
      b: pick('b'),
      i: pick('i'),
      u: pick('u'),
      s: pick('s'),
      code: pick('p code'),
      ul: pick('ul'),
      ol: pick('ol'),
      blockquote: pick('blockquote'),
      pre: pick('pre'),
      th: pick('th'),
      td: pick('td'),
      figcaption: pick('figcaption'),
      img: pick('figure img'),
      hr: pick('hr'),
      counts: {
        strong: flow.querySelectorAll('strong').length,
        em: flow.querySelectorAll('em').length,
        b: flow.querySelectorAll('b').length,
        i: flow.querySelectorAll('i').length,
        u: flow.querySelectorAll('u').length,
        s: flow.querySelectorAll('s').length,
        code: flow.querySelectorAll('code').length,
        table: flow.querySelectorAll('table').length,
        figure: flow.querySelectorAll('figure').length,
        blockquote: flow.querySelectorAll('blockquote').length,
      },
    }
  })
  check(
    ['strong', 'em', 'b', 'i', 'u', 's', 'code', 'table', 'figure', 'blockquote'].every(
      (name) => typo.counts[name] > 0
    ),
    `行内语义与结构标签都保留在 DOM：${Object.entries(typo.counts).map(([name, count]) => `${name}=${count}`).join(' ')}`
  )
  check(
    typo.h1.fontSize > typo.h2.fontSize &&
      typo.h2.fontSize > typo.h3.fontSize &&
      typo.h3.fontSize > typo.h4.fontSize &&
      typo.h4.fontSize > typo.p.fontSize,
    `标题字号逐级递减且都大于正文：h1 ${typo.h1.fontSize} > h2 ${typo.h2.fontSize} > h3 ${typo.h3.fontSize} > h4 ${typo.h4.fontSize} > 正文 ${typo.p.fontSize}`
  )
  check(
    typo.h1.fontSize >= typo.p.fontSize * 1.5,
    `一级标题明显大于正文：${(typo.h1.fontSize / typo.p.fontSize).toFixed(2)} 倍`
  )
  check(
    [typo.h1, typo.h2, typo.h3, typo.h4].every((heading) => heading.fontWeight >= 600),
    `各级标题字重 ≥ 600：${[typo.h1, typo.h2, typo.h3, typo.h4].map((h) => h.fontWeight).join('/')}`
  )
  check(
    typo.h2.marginTop > 0 && typo.h2.marginBottom > 0 && typo.p.marginBottom > 0,
    `标题与段落都有上下间距：h2 ${typo.h2.marginTop}/${typo.h2.marginBottom}px，p ${typo.p.marginBottom}px`
  )
  check(
    typo.strong.fontWeight > typo.p.fontWeight && typo.b.fontWeight > typo.p.fontWeight,
    `加粗生效：strong ${typo.strong.fontWeight} / b ${typo.b.fontWeight} > 正文 ${typo.p.fontWeight}`
  )
  check(
    typo.em.fontStyle === 'italic' && typo.i.fontStyle === 'italic',
    `斜体生效：em ${typo.em.fontStyle} / i ${typo.i.fontStyle}`
  )
  check(
    typo.u.decoration.includes('underline') && typo.s.decoration.includes('line-through'),
    `下划线与删除线生效：${typo.u.decoration} / ${typo.s.decoration}`
  )
  check(
    typo.ul.listStyle === 'disc' && typo.ol.listStyle === 'decimal' && typo.ul.paddingLeft > 0,
    `列表符号与缩进：ul=${typo.ul.listStyle} ol=${typo.ol.listStyle} 缩进 ${typo.ul.paddingLeft}px`
  )
  check(
    typo.blockquote.borderLeft >= 2 && typo.blockquote.color !== typo.p.color,
    `引用有左侧竖线与弱化文字色：${typo.blockquote.borderLeft}px`
  )
  check(
    /monospace|Mono|Menlo|Consolas/i.test(typo.pre.fontFamily) &&
      typo.pre.background !== 'rgba(0, 0, 0, 0)',
    `代码块等宽 + 底色：${typo.pre.fontFamily.slice(0, 24)}…`
  )
  check(
    /monospace|Mono|Menlo|Consolas/i.test(typo.code.fontFamily) &&
      typo.code.background !== 'rgba(0, 0, 0, 0)',
    '行内代码等宽 + 底色'
  )
  check(
    typo.th.borderTop >= 1 && typo.td.borderTop >= 1,
    `表格有边框：th ${typo.th.borderTop}px / td ${typo.td.borderTop}px`
  )
  check(
    typo.figcaption.textAlign === 'center' && typo.figcaption.fontSize < typo.p.fontSize,
    `图注居中且弱化：${typo.figcaption.fontSize}px / ${typo.figcaption.textAlign}`
  )
  check(typo.img.maxWidth === '100%', '图片最大宽度夹在版心内')
  check(typo.hr.borderTop >= 1, `分隔线可见：${typo.hr.borderTop}px`)
  check(
    await card.locator('.epub-paged').evaluate((flow) => {
      const promoted = [...flow.querySelectorAll('h2')].some((el) =>
        el.textContent.includes('class 驱动的章标题')
      )
      const boldLead = [...flow.querySelectorAll('h4')].some((el) =>
        el.textContent.includes('整段加粗的小标题')
      )
      const caption = flow.querySelector('p.epub-caption')
      const style = caption ? getComputedStyle(caption) : null
      const body = flow.querySelector('p')
      return (
        promoted &&
        boldLead &&
        !!style &&
        !!body &&
        parseFloat(style.fontSize) < parseFloat(getComputedStyle(body).fontSize) &&
        style.textAlign === 'center'
      )
    }),
    'class 驱动层级与整段加粗段落被识别为标题，图注换成站内图注样式'
  )
  // 排版样张逐页截图：标题层级、强调、列表、引用、代码、表格、图注都能人工复核
  for (const index of [1, 2]) {
    await card.screenshot({ path: path.join(SHOTS_DIR, `epub-typography-${index}.png`) })
    await clickNext(page, card, 240)
  }

  console.log('[6] 翻页栏边界：首页/末页与首末页禁用')
  await card.getByTitle('首页').click()
  await page.waitForTimeout(600)
  const home = await paging(card)
  check(home.chapter === 1 && home.page === 1, `首页回到第 1 章第 1 页：${home.text}`)
  check(await card.getByTitle('上一页').isDisabled(), '第 1 页时上一页禁用')
  check(await card.getByTitle('首页').isDisabled(), '第 1 页时首页禁用')

  await card.getByTitle('末页').click()
  await page.waitForTimeout(700)
  const last = await paging(card)
  check(last.chapter === 3 && last.page === last.pageCount, `末页跳到第 3 章末页：${last.text}`)
  check(await card.getByTitle('下一页').isDisabled(), '末页时下一页禁用')
  check(await card.getByTitle('末页').isDisabled(), '末页时末页按钮禁用')
  const lastMetrics = await metrics(card)
  check(
    near(lastMetrics.offsetX, -(last.pageCount - 1) * lastMetrics.pageWidth, 2),
    '末页正文位移到最后一页'
  )

  console.log('[7] 多视口：不可分割单元分页、无跨页/空白页、页数随尺寸变化')
  // 内容区最大宽度 800px：只有视口窄于它时页宽才会变，从而验证「页数随尺寸变化」
  const VIEWPORTS = [
    { width: 1440, height: 1000, label: '1440x1000' },
    { width: 1024, height: 820, label: '1024x820' },
    { width: 760, height: 720, label: '760x720' },
  ]
  const counts = []
  for (const viewport of VIEWPORTS) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height })
    await page.waitForTimeout(450)
    await card.getByTitle('首页').click()
    await page.waitForTimeout(500)
    const report = await paginationReport(card)
    const info = await paging(card)
    counts.push({ label: viewport.label, pages: info.pageCount, width: report.pageW, height: report.pageH })

    check(report.pageW > 0 && report.pageH > 0, `${viewport.label} 页宽页高取内容框实测值：${report.pageW}×${report.pageH}`)
    check(report.fragmented.length === 0, `${viewport.label} 无被劈开的段落/标题/列表项/图片${report.fragmented.length ? '：' + report.fragmented.join(' / ') : ''}`)
    check(report.crossColumn.length === 0, `${viewport.label} 无元素跨越列边界${report.crossColumn.length ? '：' + report.crossColumn.join(' / ') : ''}`)
    check(report.lineBreaks.length === 0, `${viewport.label} 无跨列的半行、无超出页高的行${report.lineBreaks.length ? '：' + report.lineBreaks.join(' / ') : ''}`)
    check(report.outOfPage.length === 0, `${viewport.label} 所有单元都在页高之内${report.outOfPage.length ? '：' + report.outOfPage.join(' / ') : ''}`)
    check(report.blankPages.length === 0, `${viewport.label} 没有空白页${report.blankPages.length ? '：第 ' + report.blankPages.join(',') + ' 页' : ''}`)
    check(info.pageCount === report.pageCount, `${viewport.label} 翻页栏页数与实际列数一致：${info.pageCount} / ${report.pageCount}`)

    const cover = report.images.find((image) => image.naturalWidth >= 300)
    check(
      cover && cover.height <= report.pageH,
      `${viewport.label} 超大图等比缩到一页内：${cover ? cover.width + '×' + cover.height : '未找到'}（页高 ${report.pageH}）`
    )
    check(
      cover ? Math.abs(cover.width / cover.height - 0.75) < 0.08 : false,
      `${viewport.label} 缩图保持原始比例 3:4`
    )

    // 逐页截图（第一章前 8 页）供人工复核，同时确认每页都有可见内容
    const shotsDir = path.join(PAGE_SHOTS_DIR, viewport.label)
    fs.mkdirSync(shotsDir, { recursive: true })
    for (let index = 0; index < Math.min(info.pageCount, 8); index += 1) {
      const current = await paging(card)
      if (current.page !== index + 1) break
      await card.screenshot({
        path: path.join(shotsDir, `page-${String(index + 1).padStart(2, '0')}.png`),
      })
      const visible = await card.locator('.epub-paged').evaluate((flow) => {
        const clip = flow.parentElement
        const pageW = clip.clientWidth
        const origin = flow.getBoundingClientRect().left
        const current = Math.round(Math.abs(Number(/translateX\((-?[\d.]+)px\)/.exec(flow.style.transform || '')?.[1] ?? 0)) / pageW)
        return [...flow.querySelectorAll('p, h1, h2, h3, li, img')].some((el) => {
          for (const rect of el.getClientRects()) {
            const column = Math.floor((rect.left - origin + 0.5) / pageW)
            if (column === current) return true
          }
          return false
        })
      })
      check(visible, `${viewport.label} 第 ${index + 1} 页有可见内容`)
      await clickNext(page, card, 200)
    }
  }
  check(
    counts[2].width < counts[0].width && counts[2].pages > counts[0].pages,
    `视口变窄后页宽变小、页数增加：${counts.map((item) => `${item.label}=${item.pages}页(${item.width}×${item.height})`).join(' · ')}`
  )

  console.log('[8] 切 Tab 不位移')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.waitForTimeout(400)
  const beforeSwitch = await pageMetrics(page)
  const cardBefore = await rectOf(card)
  await tabButton(page, '结构').click()
  await page.getByText('规范定义：').waitFor({ timeout: 15000 })
  await page.waitForTimeout(400)
  const onStructure = await pageMetrics(page)
  check(near(onStructure.footerTop, beforeSwitch.footerTop), '切到结构 Tab 页脚不位移')
  await tabButton(page, '预览').click()
  await page.waitForTimeout(700)
  const afterSwitch = await pageMetrics(page)
  const cardAfter = await rectOf(card)
  check(near(afterSwitch.footerTop, beforeSwitch.footerTop), '切回预览 Tab 页脚不位移')
  check(near(afterSwitch.scrollHeight, beforeSwitch.scrollHeight), '切 Tab 后页面总高度不变')
  check(near(cardAfter.height, cardBefore.height), '切 Tab 后预览卡片高度不变')
  check(afterSwitch.overflowX <= 1, '切 Tab 后仍无横向滚动')

  await page.screenshot({ path: path.join(SHOTS_DIR, 'epub-preview.png'), fullPage: false })
} finally {
  await context.close()
}

if (failures.length > 0) {
  throw new Error(`EPUB 预览 E2E 失败 ${failures.length} 项：\n- ${failures.join('\n- ')}`)
}
console.log('[e2e] PASS EPUB 预览 E2E 全部断言通过')
