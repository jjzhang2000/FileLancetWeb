// 格式介绍页冒烟：全部格式页（中英各一份）的 200、静态 HTML 正文（noscript）、
// canonical / hreflang / og、页内标题与分节，内链（格式页 ↔ 工具页 ↔ 常见问题页）、
// 支持列表里的格式名链接、以及「页面内没有指向不存在页面的死链」。
// 浏览器、临时目录与 profile 固定在项目 .tmp 下（见 .trae/agents.md）。
// 用法：npm run e2e:content [-- <url>]（默认 http://localhost:4173/filelancet/）
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const REPO_ROOT = path.resolve(HERE, '..', '..')
const TMP_ROOT = path.join(REPO_ROOT, '.tmp')
const TMP_DIR = path.join(TMP_ROOT, 'tmp')
const BROWSERS_PATH = path.join(TMP_ROOT, 'browsers')
const PROFILE_DIR = path.join(TMP_ROOT, 'browser', 'profile')
// 截图只是临时产物：落在 .tmp/shots（每轮清理），不进版本库
const SHOTS_DIR = path.join(TMP_ROOT, 'shots')

const argv = process.argv.slice(2)
const BASE_URL = argv.find((arg) => !arg.startsWith('--')) ?? 'http://localhost:4173/filelancet/'
const ORIGIN = new URL(BASE_URL).origin
const BASE_PATH = new URL(BASE_URL).pathname.replace(/\/+$/, '') + '/'
// canonical / og:url / noscript 里的链接一律是线上绝对地址（head 写死生产域）
const PROD_BASE = 'https://artozi.com/filelancet/'

for (const dir of [TMP_DIR, BROWSERS_PATH, PROFILE_DIR, SHOTS_DIR]) {
  fs.mkdirSync(dir, { recursive: true })
}
process.env.TMP = TMP_DIR
process.env.TEMP = TMP_DIR
process.env.PLAYWRIGHT_BROWSERS_PATH = BROWSERS_PATH

/** 全部格式页（`signature` 的目录名是 file-signature） */
const FORMAT_KEYS = [
  'psd', 'cr2', 'crw', 'tiff', 'dng', 'arw', 'nef', 'raf', 'jpeg', 'png', 'gif', 'bmp',
  'pdf', 'ai', 'cdr', 'zip', 'rar', '7z', 'epub', 'text', 'signature',
]
const slugOf = (key) => (key === 'signature' ? 'file-signature/' : `formats/${key}/`)

/** 每页在本语言下的站内路径 */
const LOCALE_LINKS = Object.fromEntries(
  ['zh', 'en'].map((locale) => {
    const prefix = locale === 'en' ? '/filelancet/en/' : '/filelancet/'
    const links = { tool: prefix, faq: `${prefix}faq/` }
    for (const key of FORMAT_KEYS) links[key] = `${prefix}${slugOf(key)}`
    return [locale, links]
  })
)

/** 第一批三页额外的静态断言：分节标题与字段表里的一个 hex 单元 */
const LEGACY_MARKERS = {
  psd: { zh: ['文件头字段（26 字节）', '38 42 50 53'], en: ['The header fields (26 bytes)', '38 42 50 53'] },
  cr2: { zh: ['CR2 文件头（16 字节）', '43 52'], en: ['The CR2 header (16 bytes)', '43 52'] },
  signature: { zh: ['二进制格式的签名', '50 4B 03 04'], en: ['Signatures of binary formats', '50 4B 03 04'] },
}

let failures = 0
function check(ok, message) {
  if (ok) {
    console.log(`[content] PASS ${message}`)
    return
  }
  failures += 1
  console.error(`[content] FAIL ${message}`)
}

const OFFICIAL_HEADING = { zh: '官方规范与定义', en: 'Official specification' }

/** 文件头对照表里有对应格式页的 19 个格式（BigTIFF 等无页面的保持纯文本） */
const TABLE_FORMATS = [
  'jpeg', 'tiff', 'cr2', 'crw', 'dng', 'arw', 'nef', 'raf',
  'png', 'gif', 'bmp', 'psd', 'zip', 'rar', '7z', 'epub', 'pdf', 'ai', 'cdr',
]

const norm = (text) => text.replace(/\s+/g, ' ').trim()
const urlOf = (relPath) => new URL(relPath, `${ORIGIN}${BASE_PATH}`).href

/** 静态 HTML：head 与 noscript 正文 */
async function checkStatic(page, key, locale) {
  const relPath = locale === 'en' ? `en/${slugOf(key)}` : slugOf(key)
  const url = urlOf(relPath)
  const absolute = new URL(relPath, PROD_BASE).href
  const response = await page.request.get(url)
  check(response.status() === 200, `${relPath} 返回 200`)
  const html = await response.text()

  const lang = locale === 'en' ? 'en' : 'zh-CN'
  check(html.includes(`<html lang="${lang}"`), `${relPath} <html lang="${lang}">`)
  check(html.includes(`<link rel="canonical" href="${absolute}"`), `${relPath} canonical 自指`)
  const hreflangs = [...html.matchAll(/hreflang="([^"]+)" href="([^"]+)"/g)]
  check(
    ['zh-CN', 'en', 'x-default'].every((tag) => hreflangs.some((m) => m[1] === tag)),
    `${relPath} 三条 hreflang 齐全`
  )
  // x-default 指中文版本，另一语言指对侧同页
  const otherPath = locale === 'en' ? slugOf(key) : `en/${slugOf(key)}`
  const otherTag = locale === 'en' ? 'zh-CN' : 'en'
  check(
    hreflangs.some((m) => m[1] === 'x-default' && m[2] === new URL(slugOf(key), PROD_BASE).href),
    `${relPath} x-default 指中文版本`
  )
  check(
    hreflangs.some((m) => m[1] === otherTag && m[2] === new URL(otherPath, PROD_BASE).href),
    `${relPath} hreflang=${otherTag} 指对侧同页`
  )
  check(html.includes(`<meta property="og:url" content="${absolute}"`), `${relPath} og:url 与本页一致`)
  check(/<meta\s+name="description"\s+content="[^"]{60,}"/.test(html), `${relPath} description ≥60 字符`)

  // 正文在服务端返回的 HTML 里：noscript 有分节、至少一张字段表、相关页面链接
  const noscript = html.match(/<noscript>([\s\S]*?)<\/noscript>/)?.[1] ?? ''
  const text = norm(noscript.replace(/<[^>]+>/g, ''))
  check(text.length >= 600, `${relPath} noscript 正文 ≥600 字符（实际 ${text.length}）`)
  check((noscript.match(/<table/g) ?? []).length >= 1, `${relPath} noscript 含字段表`)
  check(
    new RegExp(`<a href="${PROD_BASE}(en/)?(formats/[a-z0-9-]+|file-signature)/"`).test(noscript),
    `${relPath} noscript 有指向其它格式页的链接`
  )
  const markers = LEGACY_MARKERS[key]?.[locale]
  if (markers) {
    check(noscript.includes(markers[0]), `${relPath} noscript 含分节「${markers[0]}」`)
    check(noscript.includes(markers[1]), `${relPath} noscript 字段表含「${markers[1]}」`)
  }

  // 末尾「官方规范与定义」一节：1–3 条外链，新窗口 + noopener noreferrer，锚文本非裸 URL
  check(noscript.includes(OFFICIAL_HEADING[locale]), `${relPath} noscript 有官方规范一节`)
  const official = [
    ...noscript.matchAll(/<a href="(https?:\/\/[^"]+)" target="_blank" rel="noopener noreferrer"/g),
  ].map((m) => m[1])
  check(
    official.length >= 1 && official.length <= 3,
    `${relPath} noscript 官方规范链接 ${official.length} 条（1–3）`
  )
  check(
    official.every((href) => href.startsWith('https://') && !href.includes('artozi.com')),
    `${relPath} 官方规范链接都是站外 https`
  )
  // 文件头对照表：每行只保留「格式名称」一处链接，后缀保持纯文本
  if (key === 'signature') {
    const cellLinks = [
      ...noscript.matchAll(/<td[^>]*><a href="(https:\/\/artozi\.com[^"]+)"/g),
    ].map((m) => m[1])
    check(
      cellLinks.length === TABLE_FORMATS.length,
      `${relPath} noscript 对照表每行只剩名称链接，共 ${TABLE_FORMATS.length} 条（实际 ${cellLinks.length}）`
    )
    for (const formatKey of TABLE_FORMATS) {
      check(
        cellLinks.filter((href) => href.endsWith(LOCALE_LINKS[locale][formatKey])).length === 1,
        `${relPath} noscript 对照表里 ${formatKey} 只有名称一处链接`
      )
    }
    // 后缀单元格是纯文本：以 `.` 开头的单元格里不允许出现 <a>
    // 行数 = 有格式页的行数（对照表里已没有纯文本格式行）
    const suffixCells = [...noscript.matchAll(/<td[^>]*>(\.[\s\S]*?)<\/td>/g)].map((m) => m[1])
    check(
      suffixCells.length === TABLE_FORMATS.length &&
        suffixCells.every((cell) => !cell.includes('<a ')),
      `${relPath} noscript 后缀列 ${TABLE_FORMATS.length} 格均为纯文本（实际 ${suffixCells.length} 格）`
    )
  }
  return new Set(official)
}

/** noscript 里是否出现某个绝对地址的链接 */
function vid(noscript, href) {
  return noscript.includes(`<a href="${href}"`)
}

/** 渲染版：页内 h2、分节数、字段表、内链、语言切换与末尾官方规范一节 */
async function checkRendered(page, key, locale, staticOfficial) {
  const links = LOCALE_LINKS[locale]
  const relPath = locale === 'en' ? `en/${slugOf(key)}` : slugOf(key)
  const response = await page.goto(urlOf(relPath), { waitUntil: 'domcontentloaded' })
  check(Boolean(response && response.ok()), `${relPath} 浏览器打开 200`)
  await page.locator('article').first().waitFor({ timeout: 20000 })
  const heading = norm(await page.locator('article h2').first().innerText())
  check(heading.length > 0, `${relPath} 页内 H2 可见（${heading.slice(0, 28)}）`)

  const sections = await page.locator('article > section').count()
  check(sections >= 5, `${relPath} 正文分节 ${sections} 个（≥5）`)
  check((await page.locator('article table').count()) >= 1, `${relPath} 至少一张字段表`)

  // 正文内链：至少链回工具页（相关格式页之间的互链由内容自行决定，这里不强制）
  check(
    (await page.locator(`article a[href="${links.tool}"]`).count()) >= 1,
    `${relPath} 正文链回工具页`
  )
  // 页首语言切换：本页 ↔ 对侧语言的同一页
  const other = locale === 'zh' ? 'en' : 'zh'
  check(
    (await page.locator(`header a[href="${LOCALE_LINKS[other][key]}"]`).count()) >= 1,
    `${relPath} 页首语言切换指向对侧同页`
  )

  // 末尾官方规范：与静态 HTML 同一组外链，属性齐备
  const lastSection = page.locator('article > section').last()
  const officialHeading = norm(await lastSection.locator('h3').innerText())
  check(
    officialHeading === OFFICIAL_HEADING[locale],
    `${relPath} 末尾一节是「${OFFICIAL_HEADING[locale]}」（实际「${officialHeading}」）`
  )
  const anchors = lastSection.locator('a[target="_blank"]')
  const count = await anchors.count()
  check(count >= 1 && count <= 3, `${relPath} 官方规范链接 ${count} 条（1–3）`)
  const rels = await anchors.evaluateAll((nodes) => nodes.map((node) => node.getAttribute('rel')))
  check(
    rels.every((rel) => (rel ?? '').includes('noopener') && (rel ?? '').includes('noreferrer')),
    `${relPath} 官方规范链接都带 noopener noreferrer`
  )
  const renderedHrefs = await anchors.evaluateAll((nodes) => nodes.map((node) => node.getAttribute('href')))
  check(
    renderedHrefs.length === staticOfficial.size &&
      renderedHrefs.every((href) => staticOfficial.has(href)),
    `${relPath} 渲染版与 noscript 的官方规范链接一致`
  )
  const anchorTexts = await anchors.allInnerTexts()
  check(
    anchorTexts.every((text) => !/^https?:\/\//.test(text.trim())),
    `${relPath} 官方规范锚文本不是裸 URL`
  )

  // 文件头对照表：单元格里的格式名与后缀是链接，且都能打开（无死链）
  // 文件头对照表：每行只留名称链接，后缀为纯文本，且链接都能打开（无死链）
  if (key === 'signature') {
    const cellLinks = await page.locator('article table a').count()
    check(cellLinks === TABLE_FORMATS.length, `${relPath} 渲染版对照表每行 1 条名称链接，共 ${TABLE_FORMATS.length} 条（实际 ${cellLinks}）`)
    for (const formatKey of TABLE_FORMATS) {
      check(
        (await page.locator(`article table a[href="${links[formatKey]}"]`).count()) === 1,
        `${relPath} 渲染版对照表里 ${formatKey} 只有名称一处链接`
      )
    }
    // 后缀列：以 `.` 开头的单元格内不得含 <a>
    const suffixLinked = await page.locator('article table td').evaluateAll((cells) =>
      cells.filter(
        (cell) => (cell.textContent ?? '').trim().startsWith('.') && cell.querySelector('a') !== null
      ).length
    )
    check(suffixLinked === 0, `${relPath} 渲染版后缀列没有链接（${suffixLinked} 格含链接）`)
    await checkNoDeadLinks(page, relPath)
  }
}

/** 页面内所有站内链接都必须能打开（无死链） */
async function checkNoDeadLinks(page, relPath) {
  const hrefs = await page.locator('a[href^="/filelancet/"]').evaluateAll((nodes) =>
    Array.from(new Set(nodes.map((node) => node.getAttribute('href'))))
  )
  const broken = []
  for (const href of hrefs) {
    const response = await page.request.get(`${ORIGIN}${href}`)
    if (response.status() >= 400) broken.push(`${href} → ${response.status()}`)
  }
  check(
    broken.length === 0,
    `${relPath} 站内链接无死链（检查 ${hrefs.length} 条${broken.length ? '：' + broken.join(', ') : ''}）`
  )
}

const { chromium } = await import('playwright')
const context = await chromium.launchPersistentContext(PROFILE_DIR, {
  headless: true,
  locale: 'zh-CN',
  viewport: { width: 1440, height: 1000 },
})

try {
  const page = context.pages()[0] ?? (await context.newPage())

  // 1. 全部格式页：静态 HTML + 渲染版
  for (const key of FORMAT_KEYS) {
    for (const locale of ['zh', 'en']) {
      const staticOfficial = await checkStatic(page, key, locale)
      await checkRendered(page, key, locale, staticOfficial)
      if (LEGACY_MARKERS[key]) {
        const shot = path.join(SHOTS_DIR, `content-${key}-${locale}.png`)
        await page.screenshot({ path: shot })
      }
    }
  }

  // 2. 常见问题页：7 组问答、新问答链到对照表、列表里每个格式名都是链接、无死链
  for (const locale of ['zh', 'en']) {
    const links = LOCALE_LINKS[locale]
    const relFaq = locale === 'en' ? 'en/faq/' : 'faq/'
    await page.goto(urlOf(relFaq), { waitUntil: 'domcontentloaded' })
    await page.locator('#formats').waitFor({ timeout: 20000 })
    check((await page.locator('#faq dt').count()) === 7, `${relFaq} 常见问题为 7 组问答`)

    for (const key of FORMAT_KEYS) {
      // 文本家族同一页在列表里由 JSON / XML·HTML / CSS / MD / TXT 五条共同指向
      const count = await page.locator(`#formats a[href="${links[key]}"]`).count()
      const ok = key === 'text' ? count >= 5 : count === 1
      check(ok, `${relFaq} 支持格式列表里 ${key} 链接 ${count} 处`)
    }
    // CRW 有页面后应当链上（不再是纯文本）
    const crwTexts = (await page.locator(`#formats a[href="${links.crw}"]`).allInnerTexts()).map((t) => t.trim())
    check(crwTexts.includes('CRW'), `${relFaq} 列表里的 CRW 已是链接`)
    // 列表里未列出的格式 → 对照表页
    check(
      (await page.locator(`#formats dd a[href="${links.signature}"]`).count()) === 1,
      `${relFaq} 「未列出的格式」仍指向对照表`
    )
    check(
      (await page.locator('#faq dd a[href="' + links.signature + '"]').count()) === 1,
      `${relFaq} 常见问题里链到对照表`
    )
    await checkNoDeadLinks(page, relFaq)
  }

  // 3. 工具页概览：四段文案、各格式名行内链接、无专题行、无死链
  const OVERVIEW = {
    zh: {
      p1: 'File Lancet 是免费在线的文件结构解析与预览工具，能把文件拆成可展开的结构树',
      p2: '怎么判断格式：以文件头（签名 / 魔数）为准，先看内容、再看扩展名，两者不符时以内容为准。详见',
      p3: '支持 PSD/PSB、JPEG、TIFF、CR2/CRW、DNG/ARW/NEF/RAF（RAW）、PNG、GIF、BMP、PDF、EPUB、ZIP、RAR、7z、AI、CDR',
      p4: '更多常见问题与使用说明。',
      topic: '格式结构专题',
    },
    en: {
      p1: 'File Lancet is a free online file structure analysis and preview tool that expands a file into a structure tree',
      p2: 'How the format is decided: the file header (signature / magic number) comes first, content before extension',
      p3: 'Supports PSD/PSB, JPEG, TIFF, CR2/CRW, DNG/ARW/NEF/RAF (RAW), PNG, GIF, BMP, PDF, EPUB, ZIP, RAR, 7z, AI, CDR',
      p4: 'More FAQ and usage notes.',
      topic: 'Format deep dives',
    },
  }
  for (const locale of ['zh', 'en']) {
    const links = LOCALE_LINKS[locale]
    const relTool = locale === 'en' ? 'en/' : ''
    const spec = OVERVIEW[locale]
    await page.goto(urlOf(relTool), { waitUntil: 'domcontentloaded' })
    await page.locator(`a[href="${links.psd}"]`).first().waitFor({ timeout: 20000 })
    const overview = norm(await page.locator('body').innerText())
    for (const key of ['p1', 'p2', 'p3', 'p4']) {
      check(overview.includes(norm(spec[key])), `${relTool || ''} 概览第 ${key.slice(1)} 段文案正确`)
    }
    check(!overview.includes(spec.topic), `${relTool || ''} 概览已无专题入口行`)
    // 支持列表里每个格式各一处行内链接 + 对照表 1 处 + 常见问题 1 处
    for (const key of FORMAT_KEYS) {
      check(
        (await page.locator(`a[href="${links[key]}"]`).count()) === 1,
        `${relTool || ''} 概览里 ${key} 链接 1 处`
      )
    }
    check((await page.locator(`a[href="${links.faq}"]`).count()) === 1, `${relTool || ''} 概览里常见问题链接 1 处`)

    // 静态 HTML 的 noscript 概览与可见正文同文案同链接
    const html = await (await page.request.get(urlOf(relTool))).text()
    const noscript = html.match(/<noscript>([\s\S]*?)<\/noscript>/)?.[1] ?? ''
    const text = norm(noscript.replace(/<[^>]+>/g, ''))
    for (const key of ['p1', 'p2', 'p3', 'p4']) {
      check(text.includes(norm(spec[key])), `${relTool || ''} noscript 概览第 ${key.slice(1)} 段一致`)
    }
    for (const key of FORMAT_KEYS) {
      check(
        vid(noscript, `https://artozi.com${links[key]}`),
        `${relTool || ''} noscript 有 ${key} 的绝对地址链接`
      )
    }
    await checkNoDeadLinks(page, relTool || '工具页')
  }
} finally {
  await context.close()
}

// 验收断言：临时目录里不允许出现 Playwright 的碎片 profile
const strays = fs.readdirSync(TMP_DIR).filter((name) => name.startsWith('playwright_'))
if (strays.length > 0) {
  throw new Error(`.tmp/tmp 出现 Playwright 临时目录：${strays.join(', ')}`)
}

if (failures > 0) {
  throw new Error(`格式介绍页冒烟有 ${failures} 项未通过`)
}
console.log('[content] PASS 格式介绍页冒烟全部通过')
