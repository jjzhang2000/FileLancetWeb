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
// 英文冒烟显式带 ?lang=en：优先于 localStorage 里可能残留的手选语言
const TARGET_URL = withLang(BASE_URL, 'en')

function withLang(url, lang) {
  const parsed = new URL(url)
  parsed.searchParams.set('lang', lang)
  return parsed.toString()
}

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
  check((await page.getAttribute('html', 'lang')) === 'en-US', 'html lang 跟随英文')
  check((await page.title()).includes('File Analysis'), '标题为英文')
  await page.getByText('Explore file structure, preview contents').waitFor({ timeout: 10000 })
  check(true, '英文副标题可见')
  const switcher = page.getByRole('group', { name: 'Switch language' })
  check((await switcher.count()) === 1, '页首右列有语言切换器')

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

  // ---------------- 手选切换：中文，再切回英文 ----------------
  await page.getByRole('button', { name: '中', exact: true }).click()
  await page.getByText('深入解析文件结构，查阅预览文件内容').waitFor({ timeout: 10000 })
  check((await page.getAttribute('html', 'lang')) === 'zh-CN', '切到中文后 html lang 随之变化')
  await page.getByRole('button', { name: 'EN', exact: true }).click()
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
