// PDF 书籍预览 E2E：3 页 PDF，验证标签顺序、逐页翻页与结构逐层展开。
// 用法：先启动后端（127.0.0.1:8000）与 vite preview（4173），再
//   cd frontend && npm run e2e:pdf-preview -- http://localhost:4173/filelancet/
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
const FIXTURES_DIR = path.join(TMP_ROOT, 'fixtures', 'pdf-preview')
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
// fixture：经典 xref 表的 3 页 PDF（纯 ASCII 内容，图形由 PDFium 渲染）
// ---------------------------------------------------------------------------

function buildPdf(pages = 3) {
  const firstPage = 3
  const content = 'BT /F1 24 Tf 72 700 Td (PDF page test) Tj ET'
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    `<< /Type /Pages /Kids [${Array.from(
      { length: pages },
      (_, index) => `${firstPage + index} 0 R`
    ).join(' ')}] /Count ${pages} >>`,
  ]
  for (let index = 0; index < pages; index += 1) {
    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents ${firstPage + pages} 0 R >>`
    )
  }
  objects.push(`<< /Length ${content.length} >>\nstream\n${content}\nendstream`)

  const chunks = [Buffer.from('%PDF-1.7\n%\xe2\xe3\xcf\xd3\n', 'latin1')]
  const offsets = []
  let offset = chunks[0].length
  objects.forEach((body, index) => {
    offsets.push(offset)
    const chunk = Buffer.from(`${index + 1} 0 obj\n${body}\nendobj\n`, 'latin1')
    chunks.push(chunk)
    offset += chunk.length
  })
  const xrefOffset = offset
  const xref = [
    `xref\n0 ${objects.length + 1}\n`,
    '0000000000 65535 f \n',
    ...offsets.map((value) => `${String(value).padStart(10, '0')} 00000 n \n`),
  ]
  chunks.push(Buffer.from(xref.join(''), 'latin1'))
  chunks.push(
    Buffer.from(
      `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`,
      'latin1'
    )
  )
  return Buffer.concat(chunks)
}

const fixture = path.join(FIXTURES_DIR, 'pdf-preview.pdf')
fs.writeFileSync(fixture, buildPdf(3))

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

const pw = await import(
  `file:///${path.join(HERE, '..', 'node_modules', 'playwright', 'index.js').replace(/\\/g, '/')}`
)
const { chromium } = pw.default ?? pw
const context = await chromium.launchPersistentContext(PROFILE_DIR, {
  headless: true,
  locale: 'zh-CN',
  viewport: { width: 1440, height: 1000 },
})

const tabButton = (page, name) => page.getByRole('button', { name, exact: true })
/** 预览卡片：内容区里带「下一页」按钮的圆角卡片（结构卡与节点框没有该按钮） */
const cardOf = (page) =>
  page.locator('div.rounded-2xl.border', { has: page.getByTitle('下一页') }).first()

async function waitReady(page) {
  const card = cardOf(page)
  await page.waitForFunction(
    () => /第 \d+ \/ \d+ 页/.test(document.body.innerText),
    undefined,
    { timeout: 30000 }
  )
  await page.waitForFunction(
    () => {
      const img = document.querySelector('img[alt^="第 "]')
      return !!img && img.complete && img.naturalWidth > 0
    },
    undefined,
    { timeout: 30000 }
  )
  await page.waitForTimeout(350)
  return card
}

async function barText(card) {
  const text = await card
    .locator('div.shrink-0.flex.items-center.gap-2')
    .first()
    .innerText()
  return text.replace(/\s+/g, ' ').trim()
}

/** 从翻页栏读出「第 x / y 页」 */
async function paging(card) {
  const text = await barText(card)
  const matched = text.match(/第 (\d+) \/ (\d+) 页/)
  if (!matched) throw new Error(`翻页栏文本无法解析：${text}`)
  return { page: Number(matched[1]), pageCount: Number(matched[2]), text }
}

/** 页面图片与内容框的实测尺寸：验证「页宽页高取内容框实测尺寸」 */
async function imageFit(card) {
  return card.locator('img[alt^="第 "]').first().evaluate((img) => {
    const box = img.parentElement.getBoundingClientRect()
    const rect = img.getBoundingClientRect()
    return {
      width: rect.width,
      height: rect.height,
      boxWidth: box.width,
      boxHeight: box.height,
      naturalWidth: img.naturalWidth,
      naturalHeight: img.naturalHeight,
    }
  })
}

const pageMetrics = (page) =>
  page.evaluate(() => ({
    scrollHeight: document.documentElement.scrollHeight,
    overflowX: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    footerTop:
      (document.querySelector('footer')?.getBoundingClientRect().top ?? 0) + window.scrollY,
  }))

async function rectOf(locator) {
  return locator.evaluate((el) => {
    const box = el.getBoundingClientRect()
    return { top: box.top + window.scrollY, height: box.height, width: box.width }
  })
}

async function clickNext(page, card, wait = 300) {
  await card.getByTitle('下一页').click()
  await page.waitForTimeout(wait)
}

try {
  const page = context.pages()[0] ?? (await context.newPage())
  const response = await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded' })
  if (!response || !response.ok()) throw new Error(`页面打开失败：${TARGET_URL}`)

  console.log('[1] 标签栏：预览置首并默认选中')
  await page.setInputFiles('#file-upload', fixture)
  await page.getByRole('button', { name: '结构', exact: true }).waitFor({ timeout: 30000 })
  const card = await waitReady(page)
  const tabTexts = (
    await page.getByRole('button').filter({ hasText: /^(预览|结构|源文|Hex)$/ }).allInnerTexts()
  ).map((text) => text.trim())
  check(tabTexts.join(',') === '预览,结构,Hex', `PDF 标签顺序为 预览/结构/Hex：${tabTexts.join(',')}`)
  check(
    await tabButton(page, '预览').evaluate((el) => el.className.includes('border-primary')),
    '默认选中预览 Tab'
  )

  const first = await paging(card)
  check(first.page === 1 && first.pageCount === 3, `首屏停在第 1 页，共 3 页：${first.text}`)

  console.log('[2] 首屏：页面按内容框实测尺寸展示、无横向滚动')
  const fit = await imageFit(card)
  check(fit.naturalWidth > 0 && fit.naturalHeight > 0, `页面图片已渲染：${fit.naturalWidth}×${fit.naturalHeight}`)
  check(
    fit.width <= fit.boxWidth + 1 && fit.height <= fit.boxHeight + 1,
    `页面不超出内容框：图片 ${Math.round(fit.width)}×${Math.round(fit.height)} / 内容框 ${Math.round(fit.boxWidth)}×${Math.round(fit.boxHeight)}`
  )
  check(
    fit.width >= fit.boxWidth * 0.5 || fit.height >= fit.boxHeight * 0.9,
    '页面以内容框宽高为基准等比铺满（取实测尺寸而非写死尺寸）'
  )
  const base = await pageMetrics(page)
  check(base.overflowX <= 1, '预览页无横向滚动')
  const cardRect = await rectOf(card)
  const structureCard = page
    .locator('div.rounded-2xl.border', { has: page.getByText('规范定义：') })
    .first()
  const structureRect = await rectOf(structureCard)
  check(near(cardRect.height, structureRect.height), '预览卡片与结构卡片同高（沿用同一内容框高度）')

  console.log('[3] 翻页栏：下一页/上一页按页翻，页面区域不位移')
  await clickNext(page, card)
  const second = await paging(card)
  check(second.page === 2, `下一页翻到第 2 页：${second.text}`)
  const afterNext = await pageMetrics(page)
  const cardAfterNext = await rectOf(card)
  check(near(afterNext.footerTop, base.footerTop), '翻页后页脚不位移')
  check(near(cardAfterNext.height, cardRect.height), '翻页后预览卡片高度不变')
  check(afterNext.overflowX <= 1, '翻页后仍无横向滚动')

  await card.getByTitle('上一页').click()
  await page.waitForTimeout(300)
  const back = await paging(card)
  check(back.page === 1, '上一页回到第 1 页')

  console.log('[4] 滚轮：一次手势只翻一页')
  await card.hover()
  await page.mouse.wheel(0, 400)
  await page.waitForTimeout(160)
  const wheelOne = await paging(card)
  check(wheelOne.page === 2, `滚轮下滚一次只翻一页：${wheelOne.text}`)
  await page.mouse.wheel(0, 400)
  await page.waitForTimeout(160)
  const wheelStuck = await paging(card)
  check(wheelStuck.page === 2, '同一次手势内的后续滚轮事件不连翻')
  await page.waitForTimeout(400)
  await page.mouse.wheel(0, 400)
  await page.waitForTimeout(300)
  const wheelTwo = await paging(card)
  check(wheelTwo.page === 3, `间隔后的新手势再翻一页：${wheelTwo.text}`)

  console.log('[5] 翻页栏边界：首页/末页与首末页禁用')
  await card.getByTitle('首页').click()
  await page.waitForTimeout(350)
  const home = await paging(card)
  check(home.page === 1, '首页回到第 1 页')
  check(await card.getByTitle('上一页').isDisabled(), '第 1 页时上一页禁用')
  check(await card.getByTitle('首页').isDisabled(), '第 1 页时首页按钮禁用')

  await card.getByTitle('末页').click()
  await page.waitForTimeout(350)
  const last = await paging(card)
  check(last.page === 3 && last.pageCount === 3, `末页停在第 3 页：${last.text}`)
  check(await card.getByTitle('下一页').isDisabled(), '末页时下一页禁用')
  check(await card.getByTitle('末页').isDisabled(), '末页时末页按钮禁用')

  console.log('[6] 结构 Tab：页面树逐层展开、对象与加密节点可见')
  await tabButton(page, '结构').click()
  await page.getByText('规范定义：').waitFor({ timeout: 15000 })
  await page.waitForTimeout(300)
  for (const label of ['Signature', '交叉引用表 #1', 'Trailer', '对象', '对象流', '页面树', '加密', '文件尾']) {
    check((await page.getByText(label, { exact: true }).count()) > 0, `结构根层包含「${label}」`)
  }

  await page.getByText('页面树', { exact: true }).first().click()
  await page.waitForFunction(
    () => [...document.querySelectorAll('span')].filter((el) => el.textContent === 'Page').length === 3,
    undefined,
    { timeout: 15000 }
  )
  check(true, '页面树展开后逐层列出 3 个 Page（每层只返回直接子项）')

  await page.getByText('Page', { exact: true }).first().click()
  await page.getByText('MediaBox', { exact: true }).first().waitFor({ timeout: 15000 })
  const pageFields = await page
    .locator('div.min-w-0')
    .filter({ hasText: 'MediaBox' })
    .first()
    .innerText()
  check(pageFields.includes('Page'), 'Page 节点可继续展开为字典字段（嵌套层级可逐层进入）')
  check((await pageMetrics(page)).overflowX <= 1, '结构 Tab 无横向滚动')

  const onStructure = await pageMetrics(page)
  check(near(onStructure.footerTop, base.footerTop), '切到结构 Tab 页脚不位移')

  console.log('[7] 切回预览：页面与布局保持不变')
  await tabButton(page, '预览').click()
  await page.getByTitle('下一页').waitFor({ timeout: 15000 })
  await page.waitForTimeout(400)
  const afterSwitch = await pageMetrics(page)
  const cardAfterSwitch = await rectOf(card)
  check(near(afterSwitch.footerTop, base.footerTop), '切回预览 Tab 页脚不位移')
  check(near(cardAfterSwitch.height, cardRect.height), '切回预览 Tab 卡片高度不变')
  check(afterSwitch.overflowX <= 1, '切回预览 Tab 仍无横向滚动')
  check((await paging(card)).page === 1, '切回预览仍停在第 1 页')

  await page.screenshot({ path: path.join(SHOTS_DIR, 'pdf-preview.png'), fullPage: false })
} finally {
  await context.close()
}

if (failures.length > 0) {
  throw new Error(`PDF 预览 E2E 失败 ${failures.length} 项：\n- ${failures.join('\n- ')}`)
}
console.log('[e2e] PASS PDF 预览 E2E 全部断言通过')
