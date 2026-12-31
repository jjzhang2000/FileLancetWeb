// 图片预览缓存 E2E：首次切到预览后，来回切「结构 / 预览」不应再请求 /image-preview，
// 图片（blob 对象 URL）保持同一份、无需重新解码，切换无可见等待。
// 用法：先启动后端（127.0.0.1:8000）与 vite preview（4173），再
//   cd frontend && npm run e2e:image-preview -- http://localhost:4173/filelancet/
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
const FIXTURES_DIR = path.join(TMP_ROOT, 'fixtures', 'image-preview')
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

// 1×1 白点 JPEG：浏览器可真正解码，用于验证首次预览实际出图
const JPEG_1PX = Buffer.from(
  '/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a' +
    'HBwcJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPDs0NDT/wAALCAABAAEBAREA/8QAFAABAAAAAAAA' +
    'AAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AVN//2Q==',
  'base64'
)
const FIXTURE = path.join(FIXTURES_DIR, 'preview.jpg')
fs.writeFileSync(FIXTURE, JPEG_1PX)

const failures = []
function check(condition, message) {
  if (condition) {
    console.log(`  PASS ${message}`)
  } else {
    failures.push(message)
    console.log(`  FAIL ${message}`)
  }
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

/** 页面标签栏（本脚本不打开节点框，第一个匹配的就是预览区标签栏） */
const tabBar = (page) =>
  page.locator('div.flex.shrink-0.items-center.border-b').first()

/** 在浏览器内点击标签并测量到下一帧的耗时，避免把 CDP 往返算进等待时间 */
async function switchTo(page, label) {
  return page.evaluate((name) => {
    const bar = document.querySelector('div.flex.shrink-0.items-center.border-b')
    if (!bar) throw new Error('找不到标签栏')
    const button = [...bar.querySelectorAll('button')].find(
      (el) => el.textContent.trim() === name
    )
    if (!button) throw new Error(`找不到标签：${name}`)
    const started = performance.now()
    button.click()
    return new Promise((resolve) => {
      requestAnimationFrame(() =>
        requestAnimationFrame(() => resolve(performance.now() - started))
      )
    })
  }, label)
}

/** 预览 Tab 里的图片是否已就绪（blob 对象 URL 且已解码） */
const imageReady = () =>
  [...document.querySelectorAll('img')].some(
    (img) =>
      img.src.startsWith('blob:') && img.complete && img.naturalWidth > 0
  )

try {
  const page = context.pages()[0] ?? (await context.newPage())
  const response = await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded' })
  if (!response || !response.ok()) throw new Error(`页面打开失败：${TARGET_URL}`)

  // 网络记录：/image-preview 的实际请求次数与首次响应头
  const previewRequests = []
  let firstPreviewHeaders = null
  page.on('request', (req) => {
    if (req.url().includes('/file/') && req.url().includes('/image-preview')) {
      previewRequests.push(req.url())
    }
  })
  page.on('response', async (res) => {
    if (
      firstPreviewHeaders === null &&
      res.url().includes('/image-preview') &&
      res.request().resourceType() === 'fetch'
    ) {
      try {
        firstPreviewHeaders = await res.allHeaders()
      } catch {
        firstPreviewHeaders = {}
      }
    }
  })

  console.log('[1] 首次预览：上传 JPEG 后切到预览并等待出图')
  await page.setInputFiles('#file-upload', FIXTURE)
  await page.getByText('规范定义：').waitFor({ timeout: 30000 })
  await page.getByText('名称 / 索引').waitFor({ timeout: 30000 })

  check(
    (await tabBar(page).getByRole('button').allInnerTexts())
      .map((text) => text.trim())
      .filter(Boolean)
      .join(',') === '结构,预览,Hex',
    'JPEG 标签栏为 结构/预览/Hex'
  )

  await switchTo(page, '预览')
  await page.waitForFunction(imageReady, null, { timeout: 15000 })

  const firstImage = await page.evaluate(() => {
    const img = [...document.querySelectorAll('img')].find((el) =>
      el.src.startsWith('blob:')
    )
    return img
      ? { src: img.src, width: img.naturalWidth, height: img.naturalHeight }
      : null
  })
  check(!!firstImage && firstImage.width > 0 && firstImage.height > 0, '首次预览实际解码出图片')
  check(previewRequests.length === 1, `首次预览只请求一次 /image-preview（实际 ${previewRequests.length} 次）`)
  check(
    !!firstPreviewHeaders &&
      /max-age=600/.test(firstPreviewHeaders['cache-control'] ?? '') &&
      !!firstPreviewHeaders['etag'],
    `预览响应带 ETag 与 private max-age 缓存头（${firstPreviewHeaders?.['cache-control'] ?? '无'}）`
  )
  await page.screenshot({ path: path.join(SHOTS_DIR, 'image-preview-first.png') })

  console.log('[2] 来回切「结构 / 预览」：不重新请求、不重新解码')
  const switchTimes = []
  for (let round = 0; round < 3; round += 1) {
    await switchTo(page, '结构')
    await page.waitForTimeout(120)
    switchTimes.push(await switchTo(page, '预览'))
    await page.waitForTimeout(120)
    const state = await page.evaluate(() => {
      const img = [...document.querySelectorAll('img')].find((el) =>
        el.src.startsWith('blob:')
      )
      const hidden = img?.closest('[aria-hidden]')?.getAttribute('aria-hidden')
      return img
        ? {
            src: img.src,
            complete: img.complete,
            width: img.naturalWidth,
            visible: hidden !== 'true',
          }
        : null
    })
    check(!!state && state.visible, `第 ${round + 1} 轮切回预览后图片立即可见`)
    check(
      !!state && state.complete && state.width === firstImage.width && state.src === firstImage.src,
      `第 ${round + 1} 轮复用同一份已解码图片（src/naturalWidth 不变）`
    )
    check(
      previewRequests.length === 1,
      `第 ${round + 1} 轮切回预览没有新的 /image-preview 请求（累计 ${previewRequests.length} 次）`
    )
  }
  check(
    switchTimes.every((ms) => ms < 400),
    `切回预览无可见等待（${switchTimes.map((ms) => `${ms.toFixed(0)}ms`).join(' / ')}）`
  )
  await page.screenshot({ path: path.join(SHOTS_DIR, 'image-preview-switch.png') })
} finally {
  await context.close()
}

if (failures.length > 0) {
  throw new Error(`图片预览缓存 E2E 失败 ${failures.length} 项：\n- ${failures.join('\n- ')}`)
}
console.log('[e2e] PASS 图片预览切 Tab 复用缓存，无重复请求')
