// 英文界面冒烟：首页 → 上传 → 切 Tab → 搜索 → 节点框，全部走英文文案。
// 与其它脚本一样把浏览器/临时目录/profile 固定在项目 .tmp 下（见 .trae/agents.md）。
// 用法：npm run e2e:i18n [-- <url>]
import fs from 'node:fs'
import path from 'node:path'
import zlib from 'node:zlib'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(HERE, '..', '..')
const TMP_ROOT = path.join(REPO_ROOT, '.tmp')
const TMP_DIR = path.join(TMP_ROOT, 'tmp')
const BROWSERS_PATH = path.join(TMP_ROOT, 'browsers')
const PROFILE_DIR = path.join(TMP_ROOT, 'browser', 'profile')
// 截图只是临时产物：落在 .tmp/shots（每轮清理），不进版本库
const SHOTS_DIR = path.join(TMP_ROOT, 'shots')

const argv = process.argv.slice(2)
const BASE_URL =
  argv.find((arg) => !arg.startsWith('--')) ?? 'http://localhost:4173/filelancet/'
// 英文界面走独立路径 /filelancet/en/（与线上一致，语言由路径决定，不再用 ?lang=）
const TARGET_URL = new URL('en/', BASE_URL).toString()

for (const dir of [TMP_DIR, BROWSERS_PATH, PROFILE_DIR, SHOTS_DIR]) {
  fs.mkdirSync(dir, { recursive: true })
}
process.env.TMP = TMP_DIR
process.env.TEMP = TMP_DIR
process.env.PLAYWRIGHT_BROWSERS_PATH = BROWSERS_PATH

// ---------------- 极简 PNG 夹具（1×1 真彩色，浏览器可解码） ----------------
const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n
  for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
  return c >>> 0
})

function crc32(buffer) {
  let crc = -1
  for (const byte of buffer) crc = CRC_TABLE[(crc ^ byte) & 0xff] ^ (crc >>> 8)
  return (crc ^ -1) >>> 0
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
    // tIME 仍是一行摘要 + Data/CRC 两个数据子节点，用于节点框冒烟
    // （gAMA 已升级为字段节点，不再有 Data 子项）
    pngChunk('tIME', Buffer.from([0x07, 0xe8, 1, 2, 3, 4, 5])),
    pngChunk('IDAT', zlib.deflateSync(Buffer.from([0, 255, 255, 255]))),
    pngChunk('IEND', Buffer.alloc(0)),
  ])
}

const PNG_PATH = path.join(TMP_DIR, 'i18n-smoke.png')
fs.writeFileSync(PNG_PATH, buildPng())

// 文本夹具：源文 Tab 才有搜索栏，用它验证搜索与「matches」提示
const TXT_PATH = path.join(TMP_DIR, 'i18n-smoke.txt')
fs.writeFileSync(TXT_PATH, 'hello world\nhello File Lancet\n')

let failures = 0
function check(ok, message) {
  if (ok) {
    console.log(`[i18n] PASS ${message}`)
    return
  }
  failures += 1
  console.error(`[i18n] FAIL ${message}`)
}

/**
 * 页首实测：三行标题的底边位置（基线近似）、页首总高、右列三行的存在与计数器占位高度。
 * 工具页与常见问题页共用 `SiteHeader`，两页这些数值必须一致。
 */
async function measureHeader(page) {
  const header = page.locator('header').first()
  const h1 = header.getByRole('heading', { level: 1 })
  const meta = header.locator('div.min-w-0 > p')
  const version = meta.nth(0)
  const subtitle = meta.nth(1)
  const rows = []
  for (const loc of [h1, version, subtitle]) {
    const box = await loc.boundingBox()
    rows.push(box ? Math.round(box.y + box.height) : -1)
  }
  const headerBox = await header.boundingBox()
  const counterBox = await header.locator('div.h-6').last().boundingBox()
  return {
    h1: ((await h1.textContent()) ?? '').trim(),
    version: ((await version.textContent()) ?? '').trim(),
    subtitle: ((await subtitle.textContent()) ?? '').trim(),
    height: headerBox ? Math.round(headerBox.height) : -1,
    rows,
    switcher: await header.getByRole('group', { name: 'Switch language' }).count(),
    github: await header.getByRole('link', { name: 'GitHub source code' }).count(),
    counterReserved: counterBox ? Math.round(counterBox.height) : -1,
  }
}

const { chromium } = await import('playwright')
const context = await chromium.launchPersistentContext(PROFILE_DIR, {
  headless: true,
  locale: 'en-US',
  viewport: { width: 1440, height: 1000 },
})

try {
  const page = context.pages()[0] ?? (await context.newPage())
  const response = await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded' })
  if (!response || !response.ok()) {
    throw new Error(`页面打开失败：${TARGET_URL}（状态 ${response ? response.status() : 'no response'}）`)
  }

  // ---------------- 首页：语言标签、标题、副标题、切换器 ----------------
  check((await page.getAttribute('html', 'lang')) === 'en', 'html lang 跟随英文路径')
  check((await page.title()).includes('File Analysis'), '标题为英文')
  await page.getByText('Explore file structure, preview contents').waitFor({ timeout: 10000 })
  check(true, '英文副标题可见')
  const switcher = page.getByRole('group', { name: 'Switch language' })
  check((await switcher.count()) === 1, '页首右列有语言切换器')

  // ---------------- 脚本未执行时的静态 HTML：hreflang 与语言链接仍在 ----------------
  const origin = new URL(TARGET_URL).origin
  const basePath = new URL(TARGET_URL).pathname.replace(/en\/?$/, '')
  const zhToolUrl = new URL(basePath, origin).href
  const enToolUrl = new URL(`${basePath}en/`, origin).href
  const zhFaqUrl = new URL(`${basePath}faq/`, origin).href
  const enFaqUrl = new URL(`${basePath}en/faq/`, origin).href
  const staticZhTool = await (await fetch(zhToolUrl)).text()
  const staticEnTool = await (await fetch(enToolUrl)).text()
  const staticZhFaq = await (await fetch(zhFaqUrl)).text()
  const staticEnFaq = await (await fetch(enFaqUrl)).text()
  check(
    staticEnFaq.includes('hreflang="zh-CN"') &&
      staticEnFaq.includes('hreflang="en"') &&
      staticEnFaq.includes('hreflang="x-default"'),
    '英文 FAQ 静态 HTML 三条 hreflang 齐全'
  )
  check(
    /<noscript>[\s\S]*?中文版本[\s\S]*?<\/noscript>/.test(staticEnFaq),
    '英文 FAQ 静态 HTML 里有「中文版本」语言链接'
  )
  check(
    /<noscript>[\s\S]*?English version[\s\S]*?<\/noscript>/.test(staticZhFaq),
    '中文 FAQ 静态 HTML 里有「English version」语言链接'
  )
  check(
    /<noscript>[\s\S]*?中文版本[\s\S]*?<\/noscript>/.test(staticEnTool),
    '英文工具页静态 HTML 里有「中文版本」语言链接'
  )
  check(
    staticZhTool.includes('hreflang="x-default"'),
    '中文工具页静态 HTML 仍有 x-default hreflang'
  )
  check(
    /<h1[^>]*><a href="https:\/\/artozi\.com\/filelancet\/en\/"/.test(staticEnTool),
    '英文工具页静态 HTML 的 H1 是回工具页的链接'
  )
  check(
    /<h1[^>]*><a href="https:\/\/artozi\.com\/filelancet\/en\/"/.test(staticEnFaq),
    '英文 FAQ 静态 HTML 的 H1 是回英文工具页的链接'
  )
  check(
    /<h1[^>]*><a href="https:\/\/artozi\.com\/filelancet\/"/.test(staticZhFaq),
    '中文 FAQ 静态 HTML 的 H1 是回中文工具页的链接'
  )

  // ---------------- 工具页只留定位段：正文与 FAQ 在独立常见问题页 ----------------
  const faqLink = page.getByRole('link', { name: 'Read the FAQ and full guide' })
  await faqLink.first().waitFor({ timeout: 10000 })
  check((await faqLink.count()) === 1, '工具页有常见问题页入口链接')
  check(
    (await page.getByRole('heading', { name: 'Frequently asked questions' }).count()) === 0,
    '工具页不再承载长正文（FAQ 已迁出）'
  )

  // 工具页页首基线：三行标题 + 右列语言切换 / GitHub / 计数
  const toolHeader = await measureHeader(page)
  check(toolHeader.h1 === 'File Lancet', '工具页页首主标题为 File Lancet')
  console.log('[i18n] header(tool)', JSON.stringify(toolHeader))

  // ---------------- 页首 logo 与 H1 都是回「本语言工具页」的链接 ----------------
  const toolLogoLink = page.locator('header').getByRole('link', { name: 'File Lancet home' })
  const toolTitleLink = page
    .locator('header')
    .getByRole('link', { name: 'File Lancet', exact: true })
  check((await toolLogoLink.count()) === 1, '工具页页首 logo 是可点击链接')
  check(
    (await toolLogoLink.getAttribute('href')) === '/filelancet/en/',
    '工具页 logo 链接指向英文工具页（自链接）'
  )
  check(
    (await toolTitleLink.count()) === 1 &&
      (await toolTitleLink.getAttribute('href')) === '/filelancet/en/',
    '工具页 H1 链接指向英文工具页（自链接）'
  )
  check(
    (await page.getByRole('heading', { level: 1, name: 'File Lancet' }).count()) === 1,
    'H1 层级与可访问名称不变'
  )

  // ---------------- 常见问题页：完整正文（七个 H3）+ 页首与工具页一致 ----------------
  await faqLink.first().click()
  await page.waitForURL((url) => url.pathname === '/filelancet/en/faq/', { timeout: 10000 })
  check((await page.getAttribute('html', 'lang')) === 'en', '常见问题页 html lang 为英文')
  check((await page.title()).includes('FAQ'), '常见问题页标题为英文')
  await page
    .getByRole('heading', { name: 'Frequently asked questions', level: 3 })
    .waitFor({ timeout: 10000 })
  check((await page.locator('article h3').count()) === 7, '常见问题页有七个 H3（完整正文）')

  // 页首与工具页同构：logo / 三行标题 / 右列三行，尺寸与页首高度必须一致
  const faqHeader = await measureHeader(page)
  console.log('[i18n] header(faq)', JSON.stringify(faqHeader))
  check(faqHeader.h1 === 'File Lancet', '常见问题页页首主标题同为 File Lancet')
  check(faqHeader.version === 'v0.1.0', '常见问题页页首版本号为 v0.1.0')
  check(faqHeader.subtitle === toolHeader.subtitle, '两页页首简介文案一致')
  check(
    Math.abs(faqHeader.height - toolHeader.height) <= 1,
    `两页页首高度一致（${toolHeader.height}px / ${faqHeader.height}px）`
  )
  check(
    Math.abs(faqHeader.rows[0] - toolHeader.rows[0]) <= 1 &&
      Math.abs(faqHeader.rows[1] - toolHeader.rows[1]) <= 1 &&
      Math.abs(faqHeader.rows[2] - toolHeader.rows[2]) <= 1,
    '两页页首三行基线一致'
  )
  check(faqHeader.switcher === 1, '常见问题页页首有语言切换器')
  check(faqHeader.github === 1, '常见问题页页首有 GitHub 链接')
  check(faqHeader.counterReserved === 24, '常见问题页计数器占位高度为 24px（不抖动）')

  // FAQ 页的 logo / H1 链接回到英文工具页（不是站点根路径）
  const faqLogoLink = page.locator('header').getByRole('link', { name: 'File Lancet home' })
  const faqTitleLink = page
    .locator('header')
    .getByRole('link', { name: 'File Lancet', exact: true })
  check(
    (await faqLogoLink.getAttribute('href')) === '/filelancet/en/',
    'FAQ 页 logo 链接指向英文工具页'
  )
  check(
    (await faqTitleLink.getAttribute('href')) === '/filelancet/en/',
    'FAQ 页 H1 链接指向英文工具页'
  )
  await faqLogoLink.click()
  await page.waitForURL((url) => url.pathname === '/filelancet/en/', { timeout: 10000 })
  await page.locator('header').getByRole('link', { name: 'File Lancet', exact: true }).waitFor()
  check(true, 'FAQ 页点 logo 落到英文工具页')
  await page.goBack()
  await page.waitForURL((url) => url.pathname === '/filelancet/en/faq/', { timeout: 10000 })
  await page
    .locator('header')
    .getByRole('link', { name: 'File Lancet', exact: true })
    .waitFor({ timeout: 10000 })
  await faqTitleLink.click()
  await page.waitForURL((url) => url.pathname === '/filelancet/en/', { timeout: 10000 })
  check(true, 'FAQ 页点 H1 标题落到英文工具页')
  await page.goBack()
  await page.waitForURL((url) => url.pathname === '/filelancet/en/faq/', { timeout: 10000 })
  await page
    .locator('header')
    .getByRole('link', { name: 'File Lancet', exact: true })
    .waitFor({ timeout: 10000 })

  // 语言切换：常见问题页在两种语言的 FAQ 之间互切，不弹回工具页
  const faqSwitcherZh = page
    .locator('header')
    .getByRole('link', { name: '中' })
  await faqSwitcherZh.click()
  await page.waitForURL((url) => url.pathname === '/filelancet/faq/', { timeout: 10000 })
  await page.getByRole('heading', { name: 'File Lancet', level: 1 }).waitFor({ timeout: 10000 })
  check((await page.getAttribute('html', 'lang')) === 'zh-CN', '常见问题页语言切换到中文 FAQ')
  const zhFaqTitleLink = page
    .locator('header')
    .getByRole('link', { name: 'File Lancet', exact: true })
  check(
    (await zhFaqTitleLink.getAttribute('href')) === '/filelancet/',
    '中文 FAQ 页 H1 链接指向中文工具页'
  )
  const faqSwitcherEn = page
    .locator('header')
    .getByRole('link', { name: 'EN' })
  await faqSwitcherEn.click()
  await page.waitForURL((url) => url.pathname === '/filelancet/en/faq/', { timeout: 10000 })
  check((await page.getAttribute('html', 'lang')) === 'en', '常见问题页语言可切回英文 FAQ')

  const backLink = page.getByRole('link', { name: 'Back to the file analyzer' })
  await backLink.first().waitFor({ timeout: 10000 })
  check((await backLink.count()) === 1, '常见问题页有回到工具页的入口')
  await backLink.first().click()
  await page.waitForURL((url) => url.pathname === '/filelancet/en/', { timeout: 10000 })
  await page.getByText('Explore file structure, preview contents').waitFor({ timeout: 10000 })
  check(true, '从常见问题页可回到工具页')

  // ---------------- 上传文本：源文 Tab 里有搜索栏 ----------------
  await page.setInputFiles('#file-upload', TXT_PATH)
  const searchInput = page.getByPlaceholder('Search (regex supported)...')
  await searchInput.waitFor({ timeout: 30000 })
  const counter = page.getByText(/Analyzed/).first()
  check((await counter.count()) >= 1, '计数器为英文（Analyzed … files）')

  // ---------------- 搜索 ----------------
  await searchInput.fill('hello')
  await searchInput.press('Enter')
  await page.getByText(/\bmatch(es)?\b/).first().waitFor({ timeout: 30000 })
  check(true, '搜索结果为英文（matches）')

  // ---------------- 上传 PNG：切到结构 Tab ----------------
  await page.setInputFiles('#file-upload', PNG_PATH)
  const structureTab = page.getByRole('button', { name: 'Structure', exact: true })
  await structureTab.first().waitFor({ timeout: 30000 })
  await structureTab.first().click()
  await page.getByText('Specification:').waitFor({ timeout: 30000 })
  check(true, '上传图片后出现英文规范说明')
  await page.getByText('Name / Index').waitFor({ timeout: 30000 })
  check(true, '结构 Tab 的列头为英文')
  check((await page.getByText('Type', { exact: true }).count()) >= 1, '类型列头为英文 Type')

  const ihdrRow = page.getByTitle('IHDR', { exact: true }).first()
  await ihdrRow.waitFor({ timeout: 30000 })
  check(true, '结构树里能找到 IHDR 行')

  // ---------------- 节点框：展开 tIME（点行即展开），点它下面的 Data 行 ----------------
  await page.getByTitle('tIME', { exact: true }).first().click()
  const dataRow = page.getByTitle('Data', { exact: true }).first()
  await dataRow.waitFor({ timeout: 30000 })
  await dataRow.click()
  await page.getByTitle('Close node panel').waitFor({ timeout: 30000 })
  check(true, '点击 Data 行打开节点框（英文 close 提示）')
  check(
    (await page.getByRole('button', { name: 'Hex', exact: true }).count()) >= 1,
    '节点框 Hex Tab 为英文'
  )

  await page.screenshot({ path: path.join(SHOTS_DIR, 'e2e-i18n-en.png'), fullPage: false })

  // ---------------- 语言切换器：真正的链接，跳到另一语言的独立 URL ----------------
  await page.getByRole('link', { name: '中', exact: true }).click()
  await page.waitForURL((url) => url.pathname.replace(/\/$/, '') === '/filelancet', {
    timeout: 10000,
  })
  await page.getByText('深入解析文件结构，查阅预览文件内容').waitFor({ timeout: 10000 })
  check((await page.getAttribute('html', 'lang')) === 'zh-CN', '切到中文后 html lang 与路径一致')
  await page.getByRole('link', { name: 'EN', exact: true }).click()
  await page.waitForURL((url) => url.pathname.replace(/\/$/, '') === '/filelancet/en', {
    timeout: 10000,
  })
  await page.getByText('Explore file structure, preview contents').waitFor({ timeout: 10000 })
  check(true, '切回英文生效')
} finally {
  await context.close()
}

// 验收断言：临时目录里不允许出现 Playwright 的碎片 profile
const strays = fs.readdirSync(TMP_DIR).filter((name) => name.startsWith('playwright_'))
if (strays.length > 0) {
  throw new Error(`.tmp/tmp 出现 Playwright 临时目录：${strays.join(', ')}`)
}

if (failures > 0) {
  throw new Error(`英文冒烟有 ${failures} 项未通过`)
}
console.log('[i18n] PASS 英文冒烟全部通过')
