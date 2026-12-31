// 数据节点框 E2E：EPUB（内嵌 jpg / xhtml / 目录章节）与 PNG / JPEG 上的节点框表现与布局稳定性。
// 用法：先启动后端（127.0.0.1:8000）与 vite preview（4173），再
//   cd frontend && npm run e2e:node-box -- http://localhost:4173/filelancet/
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
const FIXTURES_DIR = path.join(TMP_ROOT, 'fixtures', 'node-box')
// 截图只是临时产物：落在 .tmp/shots（每轮清理），不进版本库
const SHOTS_DIR = path.join(TMP_ROOT, 'shots')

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
// fixture 构造：最小 ZIP / PNG / JPEG，避免引入额外依赖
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

/** 极简 ZIP 写入：mimetype 用存储，其余用 deflate，足以覆盖压缩条目的两条路径 */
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

function buildPng() {
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(1, 0)
  ihdr.writeUInt32BE(1, 4)
  ihdr[8] = 8
  ihdr[9] = 2
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    pngChunk('IHDR', ihdr),
    pngChunk('IDAT', zlib.deflateSync(Buffer.from([0, 255, 255, 255]))),
    pngChunk('IEND', Buffer.alloc(0)),
  ])
}

// 1×1 白点 JPEG（浏览器可真正解码，用于验证预览 Tab 实际出图）
const JPEG_1PX = Buffer.from(
  '/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a' +
    'HBwcJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPDs0NDT/wAALCAABAAEBAREA/8QAFAABAAAAAAAA' +
    'AAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AVN//2Q==',
  'base64'
)

const EPUB_CONTAINER = `<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
`

const EPUB_OPF = `<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>节点框测试书</dc:title>
  </metadata>
  <manifest>
    <item id="ch1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="img" href="images/cover.jpg" media-type="image/jpeg"/>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
  </manifest>
  <spine toc="ncx"><itemref idref="ch1"/></spine>
  <guide>
    <reference type="cover" href="chapter1.xhtml" title="封面"/>
  </guide>
</package>
`

const EPUB_NAV = `<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
  <head><title>导航</title></head>
  <body>
    <nav epub:type="toc"><h1>目录</h1><ol><li><a href="chapter1.xhtml">第一章</a></li></ol></nav>
    <p><img src="images/cover.jpg" alt="导航图片"/></p>
  </body>
</html>
`

const EPUB_CHAPTER = `<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml">
  <head><title>第一章</title></head>
  <body><h1>第一章</h1>${Array.from(
    { length: 40 },
    (_, index) => `<p>第 ${index} 段：节点框解压结构测试。</p>`
  ).join('')}
    <p><img src="images/cover.jpg" alt="同级图片"/></p>
    <p><img src="../shared/parent.png" alt="上级图片"/></p>
    <p><img src="images/%E5%B0%81%E9%9D%A2%20%E5%9B%BE.png" alt="编码中文空格"/></p>
    <p><img src="images/缺失图片.png" alt="缺失图片"/></p>
    <p><img src="https://example.invalid/remote.png" alt="外链图片"/></p>
  </body>
</html>
`

const EPUB_NCX = `<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <navMap>
    <navPoint id="np1" playOrder="1">
      <navLabel><text>第一章</text></navLabel>
      <content src="chapter1.xhtml"/>
    </navPoint>
  </navMap>
</ncx>
`

function writeFixtures() {
  const png = buildPng()
  const epub = buildZip([
    { name: 'mimetype', data: 'application/epub+zip', method: 0 },
    { name: 'META-INF/container.xml', data: EPUB_CONTAINER },
    { name: 'OEBPS/content.opf', data: EPUB_OPF },
    { name: 'OEBPS/chapter1.xhtml', data: EPUB_CHAPTER },
    { name: 'OEBPS/images/cover.jpg', data: JPEG_1PX },
    { name: 'OEBPS/images/封面 图.png', data: png },
    { name: 'shared/parent.png', data: png },
    { name: 'OEBPS/toc.ncx', data: EPUB_NCX },
    { name: 'OEBPS/nav.xhtml', data: EPUB_NAV },
  ])
  const files = {
    'node-box.epub': epub,
    'node-box.png': png,
    'node-box.jpg': JPEG_1PX,
    'node-box.zip': buildZip([
      { name: 'hello.txt', data: 'FileLancet ZIP 文本条目内容' },
      { name: 'data.json', data: '{"name":"FileLancet"}' },
    ]),
  }
  const paths = {}
  for (const [name, buffer] of Object.entries(files)) {
    const target = path.join(FIXTURES_DIR, name)
    fs.writeFileSync(target, buffer)
    paths[name] = target
  }
  return paths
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

function near(a, b, tolerance = 1) {
  return Math.abs(a - b) <= tolerance
}

async function rect(locator) {
  const box = await locator.boundingBox()
  if (!box) throw new Error('元素不可见，无法测量')
  return box
}

const fixtures = writeFixtures()
const pw = await import(
  `file:///${path.join(HERE, '..', 'node_modules', 'playwright', 'index.js').replace(/\\/g, '/')}`
)
const { chromium } = pw.default ?? pw
const context = await chromium.launchPersistentContext(PROFILE_DIR, {
  headless: true,
  locale: 'zh-CN',
  viewport: { width: 1440, height: 1000 },
})

const structureCard = (page) =>
  page.locator('div.rounded-2xl.border', { has: page.getByText('规范定义：') }).first()
const nodePanel = (page) =>
  page.locator('div.rounded-2xl.border', { has: page.getByTitle('收起节点框') })
const TAB_RE = /^(预览|解压结构|Hex)$/

async function upload(page, filePath) {
  await page.setInputFiles('#file-upload', filePath)
  await page.getByText('规范定义：').waitFor({ state: 'attached', timeout: 30000 })
  // EPUB 有书籍预览标签且默认停在预览，切到「结构」再测结构树与节点框
  const structureTab = page.getByRole('button', { name: '结构', exact: true })
  if ((await structureTab.count()) > 0) {
    await structureTab.first().click()
  }
  await page.getByText('规范定义：').waitFor({ timeout: 30000 })
  await page.waitForTimeout(200)
}

/** 结构框里的某一行（按名称列的 title 定位，避免点到节点框里的同名文本） */
const structureRows = (page, title) =>
  structureCard(page).getByTitle(title, { exact: true })
const structureRow = (page, title) => structureRows(page, title).first()

/** 只点箭头展开子项（与点行开节点框互不影响） */
async function expandRow(page, title) {
  await structureRow(page, title).evaluate((label) => {
    const chevron = [...label.parentElement.querySelectorAll('span[title]')].find(
      (node) => node.getAttribute('title') === '展开子项'
    )
    if (!chevron) throw new Error('该行没有展开箭头')
    chevron.click()
  })
  await page.waitForTimeout(300)
}

/** 收起某一行（中央目录里的条目可能与语义节点同名，先收起避免混淆） */
async function collapseRow(page, title) {
  const chevronTitle = await structureRow(page, title).evaluate((label) => {
    const chevron = [...label.parentElement.querySelectorAll('span[title]')].find(
      (node) => ['展开子项', '收起子项'].includes(node.getAttribute('title'))
    )
    return chevron ? chevron.getAttribute('title') : null
  })
  if (chevronTitle !== '收起子项') return
  await structureRow(page, title).click()
  await page.waitForTimeout(300)
}

/** 结构框里的行数（名称列 span，排除箭头） */
const rowCount = (page) =>
  structureCard(page).evaluate((root) =>
    [...root.querySelectorAll('span[title]')].filter(
      (el) =>
        el.parentElement?.parentElement?.className.includes('py-0.5') &&
        !['展开子项', '收起子项'].includes(el.getAttribute('title'))
    ).length
  )

async function openNodeFromRow(page, title) {
  // 名称列 span 带 title，类型列只有文字：用 title 精准点行
  await structureRow(page, title).click()
  await page.getByTitle('收起节点框').waitFor({ timeout: 10000 })
  const panel = nodePanel(page)
  await panel.first().waitFor({ state: 'visible' })
  // 等 /node 能力返回后再判断 Tab（否则只看到 Hex）
  await page.waitForTimeout(400)
  return panel
}

async function tabTexts(panel) {
  return (await panel.getByRole('button').filter({ hasText: TAB_RE }).allInnerTexts())
    .map((text) => text.trim())
    .filter(Boolean)
}

async function isActive(panel, name) {
  return panel
    .getByRole('button', { name, exact: true })
    .evaluate((el) => el.className.includes('border-primary'))
}

/** 读结构树某一行的偏移单元格（行容器的 class 带 py-0.5，可与标题行区分） */
async function rowOffset(panel, label) {
  return panel.first().evaluate((root, text) => {
    const match = [...root.querySelectorAll('span[title]')].find(
      (el) =>
        el.getAttribute('title') === text &&
        el.parentElement?.parentElement?.className.includes('py-0.5')
    )
    if (!match) return null
    const cells = [...match.parentElement.parentElement.children].filter(
      (el) => el.tagName === 'SPAN'
    )
    return {
      type: cells[0]?.textContent.trim() ?? '',
      offset: cells[1]?.textContent.trim() ?? '',
      size: cells[2]?.textContent.trim() ?? '',
    }
  }, label)
}

/** 结构树第一行的偏移（解压内容相对偏移为 0 的节点，应等于节点基准） */
async function firstRowOffset(panel) {
  return panel.first().evaluate((root) => {
    const rows = [...root.querySelectorAll('span[title]')].filter((el) =>
      el.parentElement?.parentElement?.className.includes('py-0.5')
    )
    if (!rows.length) return null
    const cells = [...rows[0].parentElement.parentElement.children].filter(
      (el) => el.tagName === 'SPAN'
    )
    return {
      label: rows[0].getAttribute('title'),
      offset: cells[1]?.textContent.trim() ?? '',
    }
  })
}

/** 节点框标题行里的节点数据起点（与 Hex 的「文件偏移」基准一致） */
async function nodeBase(panel) {
  const text = await panel.first().innerText()
  const matched = text.match(/0x[0-9a-f]{8}/)
  return matched ? matched[0] : null
}

/** Hex 页脚显示的「文件偏移」基准 */
async function hexBase(panel) {
  const text = await panel.first().innerText()
  const matched = text.match(/文件偏移\s*(0x[0-9a-f]{8})/)
  return matched ? matched[1] : null
}

const pageMetrics = (page) =>
  page.evaluate(() => ({
    scrollHeight: document.documentElement.scrollHeight,
    overflowX:
      document.documentElement.scrollWidth - document.documentElement.clientWidth,
    // 用文档坐标，避免点击元素时浏览器滚动改变视口相对位置
    footerTop:
      (document.querySelector('footer')?.getBoundingClientRect().top ?? 0) +
      window.scrollY,
  }))

try {
  const page = context.pages()[0] ?? (await context.newPage())
  const response = await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded' })
  if (!response || !response.ok()) throw new Error(`页面打开失败：${TARGET_URL}`)

  // ---------------- EPUB：内嵌 jpg ----------------
  console.log('[1] EPUB 内嵌 jpg：结构框不缩小、节点框同高、默认预览')
  await upload(page, fixtures['node-box.epub'])
  check((await page.getByTitle('收起节点框').count()) === 0, '初始没有节点框')

  const before = await pageMetrics(page)
  const structureBefore = await rect(structureCard(page))

  await page.getByTitle('中央目录', { exact: true }).click()
  await page.getByTitle('OEBPS/images/cover.jpg', { exact: true }).click()
  const panel = await openNodeFromRow(page, '数据')

  const structureAfter = await rect(structureCard(page))
  const panelRect = await rect(panel.first())
  check(near(structureAfter.height, structureBefore.height), '打开节点框后结构框高度不变')
  check(near(panelRect.height, structureBefore.height), '节点框高度与结构框一致')
  check(near(panelRect.width, structureBefore.width), '节点框宽度与结构框一致（无横向挤压）')

  const opened = await pageMetrics(page)
  check(opened.footerTop > before.footerTop, '节点框向下生长，页脚随页面下移（结构框不动）')
  check(opened.scrollHeight > before.scrollHeight, '打开节点框后页面高度增加，内容不被裁切')
  check(opened.overflowX <= 1, '打开节点框后无横向滚动')

  const texts = await tabTexts(panel)
  check(texts.join(',') === '预览,解压结构,Hex', `Tab 顺序为 预览/解压结构/Hex：${texts.join(',')}`)
  check(await isActive(panel, '预览'), '默认选中预览 Tab')

  await panel.first().locator('img').waitFor({ timeout: 10000 })
  check(
    await panel.first().locator('img').evaluate((img) => img.complete && img.naturalWidth > 0),
    '预览 Tab 默认渲染出可显示的内嵌 jpg'
  )

  // Hex：每页 16 行且整页可见（节点框内部不出现纵向滚动）
  await panel.getByRole('button', { name: 'Hex', exact: true }).click()
  await panel.first().locator('div.whitespace-pre').first().waitFor({ timeout: 10000 })
  const hexRows = await panel.first().locator('div.whitespace-pre').count()
  check(hexRows === 16 || hexRows === 17, `Hex 页内行数为 16(+未对齐首行)：${hexRows}`)
  const hexFits = await panel
    .first()
    .locator('div.min-h-0.flex-1.overflow-auto')
    .first()
    .evaluate((el) => el.scrollHeight - el.clientHeight)
  check(hexFits <= 1, 'Hex 16 行在节点框高度内完整显示（无内部纵向滚动）')
  const hexState = await pageMetrics(page)
  check(near(hexState.footerTop, opened.footerTop), '切到 Hex Tab 页面其他区域不位移')
  check(near((await rect(panel.first())).height, panelRect.height), '切到 Hex Tab 节点框高度不变')

  await panel.getByRole('button', { name: '解压结构', exact: true }).click()
  await panel.first().getByText('名称 / 索引').waitFor({ timeout: 10000 })
  check(
    (await panel.first().getByText('SOI', { exact: true }).count()) >= 1,
    '解压结构 Tab 用同一套结构树渲染解压后的 jpg'
  )
  // jpg 的 SOI 在解压内容里相对偏移为 0：地址应等于节点数据的文件起点
  const jpgBase = await nodeBase(panel)
  const soi = await rowOffset(panel, 'SOI')
  check(
    jpgBase !== null && soi?.offset === jpgBase,
    `解压结构地址以节点文件偏移为基准：SOI ${soi?.offset} / 基准 ${jpgBase}`
  )
  check(/^0x[0-9a-f]{8}$/.test(soi?.offset ?? ''), '解压结构地址为 8 位小写十六进制')
  const structureState = await pageMetrics(page)
  check(near(structureState.footerTop, opened.footerTop), '切到解压结构 Tab 页面其他区域不位移')
  check(near((await rect(panel.first())).height, panelRect.height), '切到解压结构 Tab 节点框高度不变')
  check(structureState.overflowX <= 1, '解压结构页无横向滚动')

  // 收起 / 再次打开：不得叠加重复内容
  await page.getByTitle('收起节点框').click()
  await page.waitForTimeout(200)
  const closed = await pageMetrics(page)
  check((await page.getByTitle('收起节点框').count()) === 0, '关闭按钮可收起节点框')
  check(near(closed.scrollHeight, before.scrollHeight), '收起后页面回到原高度')
  check(near(closed.footerTop, before.footerTop), '收起后页脚回位')

  await page.getByTitle('数据', { exact: true }).first().click()
  await page.getByTitle('收起节点框').waitFor({ timeout: 10000 })
  check((await page.getByTitle('收起节点框').count()) === 1, '再次点击只打开一个节点框（不叠加）')
  await page.screenshot({ path: path.join(SHOTS_DIR, 'node-box-epub.png'), fullPage: false })

  // ---------------- EPUB：内嵌 xhtml ----------------
  console.log('[2] EPUB 内嵌 xhtml：默认预览 + 解压结构')
  await upload(page, fixtures['node-box.epub'])
  check((await page.getByTitle('收起节点框').count()) === 0, '重新上传后节点框已清空')
  await page.getByTitle('中央目录', { exact: true }).click()
  await page.getByTitle('OEBPS/chapter1.xhtml', { exact: true }).click()
  await page.waitForTimeout(500)
  // 文本条目不再在树里内联「解压文本」：子项只有本地文件头与数据
  const entryText = await structureCard(page).innerText()
  check(!entryText.includes('解压文本'), '文本条目不再内联「解压文本」节点')
  check(entryText.includes('本地文件头'), '文本条目仍保留本地文件头与数据节点')
  check(!entryText.includes('第 0 段'), '结构树不渲染解压后的文本内容')
  const htmlPanel = await openNodeFromRow(page, '数据')

  check(
    (await tabTexts(htmlPanel)).join(',') === '预览,解压结构,Hex',
    'xhtml 数据节点 Tab 顺序正确'
  )
  check(await isActive(htmlPanel, '预览'), 'xhtml 数据节点默认选中预览')
  await htmlPanel.first().locator('iframe').waitFor({ timeout: 10000 })
  const srcDoc = await htmlPanel.first().locator('iframe').getAttribute('srcdoc')
  check(srcDoc !== null && srcDoc.includes('第一章'), 'xhtml 预览以沙箱 iframe 渲染 HTML')
  check(
    (await htmlPanel.first().locator('iframe').getAttribute('sandbox')) === '',
    '预览 iframe 禁用脚本（sandbox 为空）'
  )

  // 相对路径图片：同级 / ../ / URL 编码中文空格 → 资源接口；缺失与外链给占位
  const htmlFrame = htmlPanel.first().frameLocator('iframe')
  for (const alt of ['同级图片', '上级图片', '编码中文空格']) {
    const img = htmlFrame.locator(`img[alt="${alt}"]`)
    await img.waitFor({ timeout: 10000 })
    await img.evaluate(
      (node) =>
        new Promise((resolve) => {
          if (node.complete) return resolve()
          node.addEventListener('load', () => resolve(), { once: true })
          node.addEventListener('error', () => resolve(), { once: true })
        })
    )
    check(
      await img.evaluate((node) => node.complete && node.naturalWidth > 0),
      `${alt}在节点框预览中正常显示`
    )
  }
  check(
    (await htmlFrame.locator('img').count()) === 3,
    '只有解析到包内条目的图片才渲染 <img>（外链不产生请求）'
  )
  check(
    (await htmlFrame.getByText('资源不存在：images/缺失图片.png').count()) === 1,
    '缺失图片给明确占位（不是浏览器默认断链图标）'
  )
  check(
    (await htmlFrame.getByText(/外链图片不加载/).count()) === 1,
    '外链图片按净化策略给占位，不发起外部请求'
  )
  check(
    await htmlFrame
      .locator('body')
      .evaluate((el) => el.scrollWidth - el.clientWidth <= 1),
    '含图片的 xhtml 预览在 iframe 内无横向滚动'
  )
  check((await pageMetrics(page)).overflowX <= 1, '含图片的 xhtml 预览页面无横向滚动')

  // 标题行显示的就是节点数据在文件里的起点，作为解压结构的地址基准
  const base = await nodeBase(htmlPanel)
  await htmlPanel.getByRole('button', { name: 'Hex', exact: true }).click()
  await htmlPanel.first().locator('div.whitespace-pre').first().waitFor({ timeout: 10000 })
  check((await hexBase(htmlPanel)) === base, 'Hex 首行地址以节点数据起点为基准')
  const firstLine = await htmlPanel.first().locator('div.whitespace-pre').first().innerText()
  const beforePaging = await pageMetrics(page)
  const panelBeforePaging = await rect(htmlPanel.first())
  await htmlPanel.first().getByTitle('下一页').click()
  await page.waitForTimeout(400)
  const secondLine = await htmlPanel.first().locator('div.whitespace-pre').first().innerText()
  check(firstLine !== secondLine, 'Hex 翻页取到节点区间内的下一页')
  check(near((await pageMetrics(page)).footerTop, beforePaging.footerTop), 'Hex 翻页不移动页面其他区域')
  check(near((await rect(htmlPanel.first())).height, panelBeforePaging.height), 'Hex 翻页节点框高度不变')
  check((await pageMetrics(page)).overflowX <= 1, 'Hex 翻页无横向滚动')

  await htmlPanel.getByRole('button', { name: '解压结构', exact: true }).click()
  await htmlPanel.first().getByText('名称 / 索引').waitFor({ timeout: 10000 })
  check(
    (await htmlPanel.first().getByText('html', { exact: true }).count()) >= 1,
    '解压结构显示 xhtml 的元素树'
  )
  // 地址基准与 Hex 一致：首行相对偏移 0 → 等于 Hex 页脚的文件偏移；html 元素在其后
  const firstRow = await firstRowOffset(htmlPanel)
  const htmlRow = await rowOffset(htmlPanel, 'html')
  check(
    base !== null && firstRow?.offset === base,
    `解压结构首行地址 ${firstRow?.label} ${firstRow?.offset} 与 Hex 基准 ${base} 一致`
  )
  check(
    base !== null &&
      htmlRow !== null &&
      parseInt(htmlRow.offset, 16) > parseInt(base, 16),
    `解压结构地址 = 节点基准 + 解压内容相对偏移（html ${htmlRow?.offset} > ${base}）`
  )
  check(
    /^0x[0-9a-f]{8}$/.test(htmlRow?.offset ?? ''),
    '解压结构地址为 8 位小写十六进制'
  )
  await page.screenshot({ path: path.join(SHOTS_DIR, 'node-box-xhtml.png'), fullPage: false })

  // ---------------- EPUB：书籍结构里的语义文档节点 ----------------
  console.log('[3] EPUB 书籍结构：container.xml / OPF / 清单 nav / 指南 / 目录 都能打开节点框')
  await structureRow(page, '书籍结构').click()
  await page.waitForTimeout(300)
  // 中央目录已展开时条目行也叫 OEBPS/content.opf，先收起，确保语义节点行唯一
  await collapseRow(page, '中央目录')

  // container.xml：行点击开节点框，箭头单独展开子项，同一份数据不重复渲染
  const rowsBefore = await rowCount(page)
  const containerPanel = await openNodeFromRow(page, 'container.xml')
  check((await rowCount(page)) === rowsBefore, '打开节点框不改变结构树行数（同一份数据不重复渲染）')
  check(
    (await tabTexts(containerPanel)).join(',') === '预览,解压结构,Hex',
    'container.xml 节点提供 预览/解压结构/Hex 三个 Tab'
  )
  check(await isActive(containerPanel, '预览'), 'container.xml 默认选中预览')
  check(
    (await containerPanel.first().innerText()).includes('rootfiles'),
    'container.xml 预览按文本渲染原始 XML'
  )
  const containerOpenState = await pageMetrics(page)
  await containerPanel.getByRole('button', { name: 'Hex', exact: true }).click()
  await containerPanel.first().locator('div.whitespace-pre').first().waitFor({ timeout: 10000 })
  const containerBase = await nodeBase(containerPanel)
  check(
    containerBase !== null && (await hexBase(containerPanel)) === containerBase,
    `container.xml 的 Hex 以节点数据起点为基准（${containerBase}）`
  )
  await containerPanel.getByRole('button', { name: '解压结构', exact: true }).click()
  await containerPanel.first().getByText('名称 / 索引').waitFor({ timeout: 10000 })
  check(
    (await containerPanel.first().getByText('container', { exact: true }).count()) >= 1,
    'container.xml 的解压结构是 XML 元素树'
  )
  const containerFirst = await firstRowOffset(containerPanel)
  check(
    containerBase !== null && containerFirst?.offset === containerBase,
    `container.xml 解压结构地址以节点起点为基准（${containerFirst?.offset} / ${containerBase}）`
  )
  check(
    near((await pageMetrics(page)).footerTop, containerOpenState.footerTop),
    'container.xml 切 Tab 页面其他区域不位移'
  )
  check((await pageMetrics(page)).overflowX <= 1, 'container.xml 节点框无横向滚动')
  await page.getByTitle('收起节点框').click()
  await page.waitForTimeout(200)

  await expandRow(page, 'container.xml')
  check(
    (await structureRows(page, 'OEBPS/content.opf').count()) === 1,
    '点箭头展开 container.xml 的 OPF 引用子项（与点行开节点框分开）'
  )

  // OPF：rootfile 行 → 节点框（文本预览 + XML 解压结构）
  const opfPanel = await openNodeFromRow(page, 'OEBPS/content.opf')
  check((await tabTexts(opfPanel)).join(',') === '预览,解压结构,Hex', 'OPF 节点提供三个 Tab')
  check(
    (await opfPanel.first().innerText()).includes('package'),
    'OPF 预览按文本渲染原始 XML'
  )
  await opfPanel.getByRole('button', { name: '解压结构', exact: true }).click()
  await opfPanel.first().getByText('名称 / 索引').waitFor({ timeout: 10000 })
  check(
    (await opfPanel.first().getByText('package', { exact: true }).count()) >= 1,
    'OPF 的解压结构是 XML 元素树'
  )
  const opfBase = await nodeBase(opfPanel)
  const opfFirst = await firstRowOffset(opfPanel)
  check(
    opfBase !== null && opfFirst?.offset === opfBase,
    `OPF 解压结构地址以节点起点为基准（${opfFirst?.offset} / ${opfBase}）`
  )
  await page.getByTitle('收起节点框').click()
  await page.waitForTimeout(200)

  // 清单里的 nav.xhtml：导航文档本身也能进节点框
  await structureRow(page, '清单').click()
  await page.waitForTimeout(300)
  const navPanel = await openNodeFromRow(page, 'nav')
  check(
    (await tabTexts(navPanel)).join(',') === '预览,解压结构,Hex',
    '清单 nav.xhtml 节点提供三个 Tab'
  )
  await navPanel.first().locator('iframe').waitFor({ timeout: 10000 })
  const navDoc = await navPanel.first().locator('iframe').getAttribute('srcdoc')
  check(navDoc !== null && navDoc.includes('第一章'), 'nav.xhtml 默认预览渲染导航文档 HTML')
  check(navDoc !== null && !navDoc.includes('<a '), 'nav.xhtml 的相对链接按净化策略降级（不产生跳转）')
  const navFrame = navPanel.first().frameLocator('iframe')
  const navImg = navFrame.locator('img[alt="导航图片"]')
  await navImg.waitFor({ timeout: 10000 })
  await navImg.evaluate(
    (node) =>
      new Promise((resolve) => {
        if (node.complete) return resolve()
        node.addEventListener('load', () => resolve(), { once: true })
        node.addEventListener('error', () => resolve(), { once: true })
      })
  )
  check(
    await navImg.evaluate((node) => node.complete && node.naturalWidth > 0),
    'nav.xhtml 的相对图片同样按条目目录解析显示'
  )
  await navPanel.getByRole('button', { name: '解压结构', exact: true }).click()
  await navPanel.first().getByText('名称 / 索引').waitFor({ timeout: 10000 })
  check(
    (await navPanel.first().getByText('html', { exact: true }).count()) >= 1,
    'nav.xhtml 的解压结构是 HTML 元素树'
  )
  await page.getByTitle('收起节点框').click()
  await page.waitForTimeout(200)

  // 指南 reference：与 jpg / xhtml 条目并列的语义节点同样可开
  await structureRow(page, '指南').click()
  await page.waitForTimeout(300)
  const guidePanel = await openNodeFromRow(page, 'cover')
  await guidePanel.first().locator('iframe').waitFor({ timeout: 10000 })
  const guideDoc = await guidePanel.first().locator('iframe').getAttribute('srcdoc')
  check(
    guideDoc !== null && guideDoc.includes('第一章'),
    '指南 reference 默认预览渲染被引用的 xhtml'
  )
  await page.getByTitle('收起节点框').click()
  await page.waitForTimeout(200)

  // 目录：文档自身进节点框，章节仍可就地展开
  const tocDocPanel = await openNodeFromRow(page, '目录')
  check(
    (await tabTexts(tocDocPanel)).join(',') === '预览,解压结构,Hex',
    '目录（toc.ncx）文档节点提供三个 Tab'
  )
  check(
    (await tocDocPanel.first().innerText()).includes('navMap'),
    '目录预览按文本渲染 toc.ncx'
  )
  await tocDocPanel.getByRole('button', { name: '解压结构', exact: true }).click()
  await tocDocPanel.first().getByText('名称 / 索引').waitFor({ timeout: 10000 })
  check(
    (await tocDocPanel.first().getByText('ncx', { exact: true }).count()) >= 1,
    '目录的解压结构是 ncx XML 元素树'
  )
  await page.getByTitle('收起节点框').click()
  await page.waitForTimeout(200)

  await expandRow(page, '目录')
  const tocPanel = await openNodeFromRow(page, '第一章')
  check((await tabTexts(tocPanel)).join(',') === '预览,解压结构,Hex', '目录章节节点提供三个 Tab')
  await tocPanel.first().locator('iframe').waitFor({ timeout: 10000 })
  const tocDoc = await tocPanel.first().locator('iframe').getAttribute('srcdoc')
  check(tocDoc !== null && tocDoc.includes('第一章'), '目录章节默认预览渲染内嵌 xhtml')
  await tocPanel.getByRole('button', { name: '解压结构', exact: true }).click()
  await tocPanel.first().getByText('名称 / 索引').waitFor({ timeout: 10000 })
  check(
    (await tocPanel.first().getByText('html', { exact: true }).count()) >= 1,
    '目录章节的解压结构为 xhtml 元素树'
  )
  const tocBase = await nodeBase(tocPanel)
  const tocFirst = await firstRowOffset(tocPanel)
  check(
    tocBase !== null && tocFirst?.offset === tocBase,
    `目录章节解压结构地址同样以节点起点为基准（${tocFirst?.offset} / ${tocBase}）`
  )
  await page.screenshot({ path: path.join(SHOTS_DIR, 'node-box-toc.png'), fullPage: false })

  // ---------------- PNG：数据节点只有 Hex ----------------
  console.log('[4] PNG：非压缩数据只给 Hex')
  await upload(page, fixtures['node-box.png'])
  check((await page.getByTitle('收起节点框').count()) === 0, '切换文件后节点框自动清空')
  await page.getByTitle('IDAT', { exact: true }).first().click()
  await page.waitForFunction(
    () => document.querySelectorAll('span[title="IDAT"]').length >= 2,
    undefined,
    { timeout: 10000 }
  )
  await page.getByTitle('IDAT', { exact: true }).nth(1).click()
  const pngPanel = await openNodeFromRow(page, 'Data')
  check((await tabTexts(pngPanel)).join(',') === 'Hex', 'PNG 数据节点只有 Hex Tab')

  // ---------------- JPEG：SOS 数据节点只有 Hex ----------------
  console.log('[5] JPEG：扫描数据只给 Hex')
  await upload(page, fixtures['node-box.jpg'])
  await page.getByTitle('SOS', { exact: true }).click()
  const jpegPanel = await openNodeFromRow(page, 'Data')
  check((await tabTexts(jpegPanel)).join(',') === 'Hex', 'JPEG 数据节点只有 Hex Tab')
  await page.screenshot({ path: path.join(SHOTS_DIR, 'node-box-jpeg.png'), fullPage: false })

  // ---------------- ZIP：文本条目只在节点框里看内容 ----------------
  console.log('[6] ZIP 文本条目：树里无内联解压文本，内容走节点框')
  await upload(page, fixtures['node-box.zip'])
  await structureRow(page, '中央目录').click()
  await page.waitForTimeout(300)
  await structureRow(page, 'hello.txt').click()
  await page.waitForTimeout(500)
  const zipText = await structureCard(page).innerText()
  check(!zipText.includes('解压文本'), 'ZIP 文本条目不再内联「解压文本」节点')
  check(
    !zipText.includes('FileLancet ZIP 文本条目内容'),
    'ZIP 结构树不渲染解压后的文本内容'
  )
  const zipPanel = await openNodeFromRow(page, '数据')
  check(
    (await tabTexts(zipPanel)).join(',') === '预览,Hex',
    `ZIP 文本条目节点框提供预览与 Hex：${(await tabTexts(zipPanel)).join(',')}`
  )
  check(
    (await zipPanel.first().innerText()).includes('FileLancet ZIP 文本条目内容'),
    'ZIP 文本内容在节点框预览里可见'
  )
  const zipState = await pageMetrics(page)
  check(zipState.overflowX <= 1, 'ZIP 节点框无横向滚动')
  check(near((await rect(zipPanel.first())).height, (await rect(structureCard(page))).height), 'ZIP 节点框与结构框同高')
  await page.screenshot({ path: path.join(SHOTS_DIR, 'node-box-zip.png'), fullPage: false })
} finally {
  await context.close()
}

if (failures.length > 0) {
  throw new Error(`节点框 E2E 失败 ${failures.length} 项：\n- ${failures.join('\n- ')}`)
}
console.log('[e2e] PASS 节点框 E2E 全部断言通过')
