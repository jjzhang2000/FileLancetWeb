// FileLancetWeb E2E 冒烟入口：浏览器二进制、临时目录与 profile 全部固定在项目 .tmp 下。
// 用法：npm run e2e [-- <url>]；仅在 .tmp/browsers 为空时才需要 npm run e2e:install。
// 约定见 .trae/agents.md「临时文件与清理」。
import fs from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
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
// 持久 profile 会残留手选语言：用 ?lang=zh 固定中文，避免默认语言变化让中文选择器失效
const BASE_URL =
  argv.find((arg) => !arg.startsWith('--')) ?? 'http://localhost:4173/filelancet/'
const TARGET_URL = withLang(BASE_URL, 'zh')

function withLang(url, lang) {
  const parsed = new URL(url)
  parsed.searchParams.set('lang', lang)
  return parsed.toString()
}
const doInstall = argv.includes('--install-browsers')
const skipRun = argv.includes('--skip-run')

for (const dir of [TMP_DIR, BROWSERS_PATH, PROFILE_DIR, SHOTS_DIR]) {
  fs.mkdirSync(dir, { recursive: true })
}
// 兜底：Playwright/Chrome 自行产生的临时文件也留在项目内，不落到系统 %TEMP%
process.env.TMP = TMP_DIR
process.env.TEMP = TMP_DIR
process.env.PLAYWRIGHT_BROWSERS_PATH = BROWSERS_PATH

function ensureBrowsers() {
  const existing = fs.readdirSync(BROWSERS_PATH).filter((name) => name.startsWith('chromium'))
  if (existing.length > 0) {
    console.log(`[e2e] 复用已有浏览器：${existing.join(', ')}（${BROWSERS_PATH}）`)
    return
  }
  if (!doInstall) {
    throw new Error('未发现已安装浏览器，请先执行 npm run e2e:install（只装一次，落在 .tmp/browsers）')
  }
  console.log('[e2e] .tmp/browsers 为空，安装一次 chromium')
  const packageDir = path.dirname(require.resolve('playwright/package.json'))
  execFileSync(process.execPath, [path.join(packageDir, 'cli.js'), 'install', 'chromium'], {
    stdio: 'inherit',
    env: process.env,
  })
}

ensureBrowsers()
if (skipRun) {
  console.log('[e2e] 仅安装模式，跳过冒烟')
  process.exit(0)
}

const { chromium } = await import('playwright')
// 固定 userDataDir：复用同一 profile，不再每轮新建 playwright_chromiumdev_profile-*
const context = await chromium.launchPersistentContext(PROFILE_DIR, {
  headless: true,
  locale: 'zh-CN',
  viewport: { width: 1440, height: 900 },
})

try {
  const page = context.pages()[0] ?? (await context.newPage())
  const response = await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded' })
  if (!response || !response.ok()) {
    throw new Error(`页面打开失败：${TARGET_URL}（状态 ${response ? response.status() : 'no response'}）`)
  }
  const title = await page.title()
  if (!title.includes('File Lancet')) {
    throw new Error(`页面标题不符合预期：${title}`)
  }
  await page.waitForSelector('#root > *', { timeout: 10000 })
  const shot = path.join(SHOTS_DIR, 'e2e-smoke.png')
  await page.screenshot({ path: shot })
  console.log(`[e2e] PASS ${TARGET_URL} title="${title}"`)
  console.log(`[e2e] 截图 ${path.relative(REPO_ROOT, shot)}`)
} finally {
  await context.close()
}

// 验收断言：临时目录里不允许再出现 Playwright 的碎片 profile
const strays = fs.readdirSync(TMP_DIR).filter((name) => name.startsWith('playwright_'))
if (strays.length > 0) {
  throw new Error(`.tmp/tmp 出现 Playwright 临时目录：${strays.join(', ')}`)
}
console.log(`[e2e] profile 固定复用 ${path.relative(REPO_ROOT, PROFILE_DIR)}；.tmp/tmp 无 playwright_* 残留`)
