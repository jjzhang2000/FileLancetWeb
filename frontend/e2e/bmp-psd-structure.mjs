// BMP / PSD 结构 E2E：结构 Tab 默认选中、逐层展开、无横向滚动、切 Tab 不位移。
// 用法：先启动后端（127.0.0.1:8000）与 vite preview（4173），再
//   cd frontend && npm run e2e:bmp-psd -- http://localhost:4173/filelancet/
// 浏览器、临时目录与 profile 全部固定在项目 .tmp 下（见 .trae/agents.md）。
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(HERE, '..', '..')
const TMP_ROOT = path.join(REPO_ROOT, '.tmp')
const TMP_DIR = path.join(TMP_ROOT, 'tmp')
const BROWSERS_PATH = path.join(TMP_ROOT, 'browsers')
const PROFILE_DIR = path.join(TMP_ROOT, 'browser', 'profile')
const FIXTURES_DIR = path.join(TMP_ROOT, 'fixtures', 'bmp-psd')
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
// fixture 构造：8 位带调色板的 BMP 与带资源/图层的 PSD
// ---------------------------------------------------------------------------

/** 8 位 BMP：4 色调色板（clrUsed = 4）+ 4×4 像素数据 */
function buildBmp() {
  const width = 4
  const height = 4
  const paletteEntries = 4
  const paletteUnit = 4
  const palette = Buffer.alloc(paletteEntries * paletteUnit)
  const colors = [
    [0x00, 0x00, 0x00],
    [0xff, 0x00, 0x00],
    [0x00, 0xff, 0x00],
    [0x00, 0x00, 0xff],
  ]
  colors.forEach((rgb, index) => {
    palette[index * 4] = rgb[2] // BGRA
    palette[index * 4 + 1] = rgb[1]
    palette[index * 4 + 2] = rgb[0]
  })

  const stride = Math.ceil((width * 8) / 32) * 4
  const pixel = Buffer.alloc(stride * height)
  for (let row = 0; row < height; row += 1) {
    for (let col = 0; col < width; col += 1) {
      pixel[row * stride + col] = (row + col) % paletteEntries
    }
  }

  const dibSize = 40
  const dib = Buffer.alloc(dibSize)
  dib.writeUInt32LE(dibSize, 0)
  dib.writeInt32LE(width, 4)
  dib.writeInt32LE(height, 8)
  dib.writeUInt16LE(1, 12)
  dib.writeUInt16LE(8, 14)
  dib.writeUInt32LE(0, 16) // BI_RGB
  dib.writeUInt32LE(pixel.length, 20)
  dib.writeInt32LE(2835, 24)
  dib.writeInt32LE(2835, 28)
  dib.writeUInt32LE(paletteEntries, 32)
  dib.writeUInt32LE(0, 36)

  const offsetBits = 14 + dibSize + palette.length
  const total = offsetBits + pixel.length
  const header = Buffer.alloc(14)
  header.write('BM', 0, 'ascii')
  header.writeUInt32LE(total, 2)
  header.writeUInt32LE(offsetBits, 10)

  return Buffer.concat([header, dib, palette, pixel])
}

function pascal(value, pad) {
  const bytes = Buffer.isBuffer(value) ? value : Buffer.from(value, 'latin1')
  const raw = Buffer.concat([Buffer.from([bytes.length]), bytes])
  const padded = Math.ceil(raw.length / pad) * pad
  return Buffer.concat([raw, Buffer.alloc(padded - raw.length)])
}

function resourceBlock(id, data, name = '') {
  const head = Buffer.alloc(6)
  head.write('8BIM', 0, 'ascii')
  head.writeUInt16BE(id, 4)
  const size = Buffer.alloc(4)
  size.writeUInt32BE(data.length, 0)
  const pad = data.length % 2 === 1 ? Buffer.alloc(1) : Buffer.alloc(0)
  return Buffer.concat([head, pascal(name, 2), size, data, pad])
}

/** 一条图层记录 + 它对应的通道数据（3 通道，每通道 2 字节压缩码 + 1 字节数据） */
function layerRecord(name, bounds) {
  const payload = Buffer.from([0x00, 0x00, 0xaa])
  const [top, left, bottom, right] = bounds
  const head = Buffer.alloc(16)
  head.writeInt32BE(top, 0)
  head.writeInt32BE(left, 4)
  head.writeInt32BE(bottom, 8)
  head.writeInt32BE(right, 12)

  const channelCount = Buffer.alloc(2)
  channelCount.writeUInt16BE(3, 0)
  const channels = Buffer.alloc(18)
  for (let index = 0; index < 3; index += 1) {
    channels.writeInt16BE(index, index * 6)
    channels.writeUInt32BE(payload.length, index * 6 + 2)
  }

  const blend = Buffer.concat([
    Buffer.from('8BIM', 'ascii'),
    Buffer.from('norm', 'ascii'),
    Buffer.from([255, 0, 0, 0]),
  ])
  const extra = Buffer.concat([
    Buffer.alloc(4), // 图层蒙版数据长度
    Buffer.alloc(4), // 混合范围长度
    pascal(Buffer.from(name, 'latin1'), 4),
  ])
  const extraLen = Buffer.alloc(4)
  extraLen.writeUInt32BE(extra.length, 0)

  const record = Buffer.concat([head, channelCount, channels, blend, extraLen, extra])
  return { record, payloads: [payload, payload, payload] }
}

/** PSD：26 字节头 + 颜色模式（空）+ 2 个资源 + 1 个图层 + 原始图像数据 */
function buildPsd() {
  const width = 8
  const height = 6
  const channels = 3
  const header = Buffer.alloc(26)
  header.write('8BPS', 0, 'ascii')
  header.writeUInt16BE(1, 4)
  header.writeUInt16BE(channels, 12)
  header.writeUInt32BE(height, 14)
  header.writeUInt32BE(width, 18)
  header.writeUInt16BE(8, 22)
  header.writeUInt16BE(3, 24) // RGB

  const colorMode = Buffer.alloc(4) // 长度为 0

  const resources = Buffer.concat([
    resourceBlock(1005, Buffer.alloc(16, 0x00)), // 分辨率信息
    resourceBlock(1036, Buffer.from([0xff, 0xd8, 0xff, 0xd9])), // 缩略图
  ])
  const resLen = Buffer.alloc(4)
  resLen.writeUInt32BE(resources.length, 0)

  const layer = layerRecord('Layer A', [0, 0, height, width])
  const layerInfoContent = Buffer.concat([
    Buffer.from([0x00, 0x01]), // 图层数 1
    layer.record,
    ...layer.payloads,
  ])
  const layerInfoLen = Buffer.alloc(4)
  layerInfoLen.writeUInt32BE(layerInfoContent.length, 0)
  const globalMask = Buffer.alloc(4) // 全局蒙版长度 0
  const layerMask = Buffer.concat([layerInfoLen, layerInfoContent, globalMask])
  const layerMaskLen = Buffer.alloc(4)
  layerMaskLen.writeUInt32BE(layerMask.length, 0)

  const imageData = Buffer.concat([
    Buffer.from([0x00, 0x00]), // 原始数据
    Buffer.alloc(width * height * channels, 0x7f),
  ])

  return Buffer.concat([
    header,
    colorMode,
    resLen,
    resources,
    layerMaskLen,
    layerMask,
    imageData,
  ])
}

function writeFixtures() {
  const files = {
    'structure.bmp': buildBmp(),
    'structure.psd': buildPsd(),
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
const structureRows = (page, title) =>
  structureCard(page).getByTitle(title, { exact: true })
const structureRow = (page, title) => structureRows(page, title).first()

/** 整行文本（名称 + 类型 + 偏移 + 大小 + 值列），用于断言说明列 */
const rowText = (page, title) =>
  structureRow(page, title).evaluate(
    (label) => label.parentElement?.parentElement?.textContent ?? ''
  )

const pageMetrics = (page) =>
  page.evaluate(() => ({
    scrollHeight: document.documentElement.scrollHeight,
    overflowX:
      document.documentElement.scrollWidth - document.documentElement.clientWidth,
    footerTop:
      (document.querySelector('footer')?.getBoundingClientRect().top ?? 0) +
      window.scrollY,
  }))

/** 结构框内部滚动容器是否出现横向滚动 */
const cardOverflowX = (page) =>
  page.evaluate(() => {
    const cards = [...document.querySelectorAll('div.rounded-2xl.border')]
    const card = cards.find((el) => el.textContent?.includes('规范定义：'))
    if (!card) return null
    const scroller = [...card.querySelectorAll('div')].find(
      (el) => getComputedStyle(el).overflowY === 'auto'
    )
    if (!scroller) return null
    return scroller.scrollWidth - scroller.clientWidth
  })

/** 只点箭头展开（点行会打开数据节点框，两者互不影响） */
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

async function upload(page, filePath) {
  await page.setInputFiles('#file-upload', filePath)
  await page.getByText('规范定义：').waitFor({ timeout: 30000 })
  await page.getByText('名称 / 索引').waitFor({ timeout: 30000 })
  await page.waitForTimeout(200)
}

/** 页面标签栏（本脚本不打开节点框，第一个匹配的就是预览区标签栏） */
const tabBar = (page) =>
  page.locator('div.flex.shrink-0.items-center.border-b').first()

async function tabIsActive(page, name) {
  return tabBar(page)
    .getByRole('button', { name, exact: true })
    .first()
    .evaluate((el) => el.className.includes('border-primary'))
}

async function tabTexts(page) {
  return (await tabBar(page).getByRole('button').allInnerTexts())
    .map((text) => text.trim())
    .filter(Boolean)
}

/** 结构树行数与某行是否存在 */
async function rowCount(page) {
  return structureCard(page).evaluate(
    (root) =>
      [...root.querySelectorAll('span[title]')].filter(
        (el) =>
          el.parentElement?.parentElement?.className.includes('py-0.5') &&
          !['展开子项', '收起子项'].includes(el.getAttribute('title'))
      ).length
  )
}

try {
  const page = context.pages()[0] ?? (await context.newPage())
  const response = await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded' })
  if (!response || !response.ok()) throw new Error(`页面打开失败：${TARGET_URL}`)

  // ---------------- BMP ----------------
  console.log('[1] BMP：结构 Tab 默认选中')
  await upload(page, fixtures['structure.bmp'])

  const bmpTabs = await tabTexts(page)
  check(bmpTabs.join(',') === '结构,预览,Hex', `BMP Tab 顺序为 结构/预览/Hex：${bmpTabs.join(',')}`)
  check(await tabIsActive(page, '结构'), 'BMP 默认选中结构 Tab')

  check((await structureRows(page, 'File Header').count()) === 1, '根层出现 File Header')
  check((await structureRows(page, 'DIB Header').count()) === 1, '根层出现 DIB Header')
  check((await structureRows(page, 'Color Table').count()) === 1, '根层出现 Color Table')
  check((await structureRows(page, 'Pixel Data').count()) === 1, '根层出现 Pixel Data')
  check(
    (await structureCard(page).innerText()).includes('像素数据'),
    '类型列按中文显示（像素数据）'
  )

  const bmpBefore = await pageMetrics(page)
  const bmpCardBefore = await rect(structureCard(page))
  check(bmpBefore.overflowX <= 1, 'BMP 结构页无横向滚动')

  console.log('[2] BMP：逐层展开')
  await expandRow(page, 'File Header')
  for (const label of ['Type', 'File Size', 'Reserved 1', 'Reserved 2', 'Data Offset']) {
    check(
      (await structureRows(page, label).count()) === 1,
      `File Header 展开出「${label}」`
    )
  }
  check((await rowText(page, 'Type')).includes('BM'), 'Type 字段给出 BM 说明')

  await expandRow(page, 'DIB Header')
  for (const label of ['宽度', '高度', '位深', '压缩方式']) {
    check(
      (await structureRows(page, label).count()) === 1,
      `DIB Header 展开出「${label}」`
    )
  }
  check(
    (await rowText(page, '位深')).includes('8 位'),
    '位深字段给出「8 位」说明'
  )

  await expandRow(page, 'Color Table')
  check((await structureRows(page, '颜色 0').count()) === 1, 'Color Table 展开出颜色项')
  check(
    (await rowText(page, '颜色 1')).includes('#FF0000'),
    '颜色项给出 #RRGGBB'
  )

  const bmpExpanded = await pageMetrics(page)
  check(bmpExpanded.overflowX <= 1, 'BMP 展开多层后仍无横向滚动')
  check((await cardOverflowX(page)) <= 1, 'BMP 结构框内部无横向滚动')
  check(near((await rect(structureCard(page))).height, bmpCardBefore.height), 'BMP 展开不改变结构框高度')

  console.log('[3] BMP：切 Tab 不位移')
  await tabBar(page).getByRole('button', { name: '预览', exact: true }).click()
  await page.waitForTimeout(300)
  const bmpPreview = await pageMetrics(page)
  check(near(bmpPreview.footerTop, bmpExpanded.footerTop), 'BMP 切到预览 Tab 页脚不位移')
  check(near(bmpPreview.scrollHeight, bmpExpanded.scrollHeight), 'BMP 切到预览 Tab 页面高度不变')

  await tabBar(page).getByRole('button', { name: '结构', exact: true }).click()
  await page.waitForTimeout(300)
  const bmpBack = await pageMetrics(page)
  check(near(bmpBack.footerTop, bmpExpanded.footerTop), 'BMP 切回结构 Tab 页脚不位移')
  check(
    (await structureRows(page, '颜色 0').count()) === 1,
    'BMP 切回结构后展开层级保留'
  )
  check((await rowCount(page)) > 10, 'BMP 结构树行数随展开增加')
  await page.screenshot({ path: path.join(SHOTS_DIR, 'structure-bmp.png'), fullPage: false })

  // ---------------- PSD ----------------
  console.log('[4] PSD：结构 Tab 默认选中并逐层展开')
  await upload(page, fixtures['structure.psd'])

  const psdTabs = await tabTexts(page)
  check(psdTabs.join(',') === '结构,预览,Hex', `PSD Tab 顺序为 结构/预览/Hex：${psdTabs.join(',')}`)
  check(await tabIsActive(page, '结构'), 'PSD 默认选中结构 Tab')

  for (const label of [
    'File Header',
    'Color Mode Data',
    'Image Resources',
    'Layer and Mask Information',
    'Image Data',
  ]) {
    check((await structureRows(page, label).count()) === 1, `根层出现 ${label}`)
  }

  const psdBefore = await pageMetrics(page)
  const psdCardBefore = await rect(structureCard(page))
  check(psdBefore.overflowX <= 1, 'PSD 结构页无横向滚动')

  await expandRow(page, 'Image Resources')
  check((await structureRows(page, '0x03ED').count()) === 1, '图像资源展开出 0x03ED')
  check(
    (await rowText(page, '0x03ED')).includes('分辨率信息'),
    '资源 ID 带中文说明（分辨率信息）'
  )
  check(
    (await rowText(page, '0x040C')).includes('缩略图'),
    '缩略图资源 ID 带中文说明'
  )

  await expandRow(page, 'Layer and Mask Information')
  check((await structureRows(page, 'Layer Info').count()) === 1, '图层与蒙版展开出 Layer Info')
  check(
    (await structureRows(page, 'Global Layer Mask').count()) === 1,
    '图层与蒙版展开出 Global Layer Mask'
  )

  await expandRow(page, 'Layer Info')
  check((await structureRows(page, '图层 0').count()) === 1, 'Layer Info 展开出图层 0')

  await expandRow(page, '图层 0')
  for (const label of ['边界', '混合模式', '通道 0', '通道 1', '通道 2']) {
    check((await structureRows(page, label).count()) === 1, `图层展开出「${label}」`)
  }

  const psdExpanded = await pageMetrics(page)
  check(psdExpanded.overflowX <= 1, 'PSD 展开多层后仍无横向滚动')
  check((await cardOverflowX(page)) <= 1, 'PSD 结构框内部无横向滚动')
  check(near((await rect(structureCard(page))).height, psdCardBefore.height), 'PSD 展开不改变结构框高度')

  console.log('[5] PSD：切 Tab 不位移')
  await tabBar(page).getByRole('button', { name: 'Hex', exact: true }).click()
  await page.waitForTimeout(400)
  const psdHex = await pageMetrics(page)
  check(near(psdHex.footerTop, psdExpanded.footerTop), 'PSD 切到 Hex Tab 页脚不位移')
  check(near(psdHex.scrollHeight, psdExpanded.scrollHeight), 'PSD 切到 Hex Tab 页面高度不变')

  await tabBar(page).getByRole('button', { name: '结构', exact: true }).click()
  await page.waitForTimeout(300)
  check(near((await pageMetrics(page)).footerTop, psdExpanded.footerTop), 'PSD 切回结构 Tab 页脚不位移')
  check(
    (await structureRows(page, '通道 0').count()) === 1,
    'PSD 切回结构后展开层级保留'
  )
  await page.screenshot({ path: path.join(SHOTS_DIR, 'structure-psd.png'), fullPage: false })
} finally {
  await context.close()
}

if (failures.length > 0) {
  throw new Error(`BMP/PSD 结构 E2E 失败 ${failures.length} 项：\n- ${failures.join('\n- ')}`)
}
console.log('[e2e] PASS BMP/PSD 结构 E2E 全部断言通过')
