// 格式介绍页冒烟：三页六条 URL 的 200、静态 HTML 正文（noscript）、canonical / hreflang、
// 页内标题与内链（格式页 ↔ 工具页 ↔ 常见问题页），以及工具页 / 常见问题页上的格式页入口。
// 与其它脚本一样把浏览器、临时目录与 profile 固定在项目 .tmp 下（见 .trae/agents.md）。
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
const BASE_URL =
  argv.find((arg) => !arg.startsWith('--')) ?? 'http://localhost:4173/filelancet/'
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

/** 三条格式页在中英两条语言路径下的期望值（与 content/formats.ts 的 url 一一对应） */
const PAGES = [
  {
    key: 'psd',
    zh: { path: 'formats/psd/', lang: 'zh-CN', heading: 'PSD / PSB 文件结构', marker: '文件头字段（26 字节）', cell: '38 42 50 53' },
    en: { path: 'en/formats/psd/', lang: 'en', heading: 'PSD / PSB file structure', marker: 'The header fields (26 bytes)', cell: '38 42 50 53' },
  },
  {
    key: 'cr2',
    zh: { path: 'formats/cr2/', lang: 'zh-CN', heading: 'CR2 文件结构', marker: 'CR2 文件头（16 字节）', cell: '43 52' },
    en: { path: 'en/formats/cr2/', lang: 'en', heading: 'CR2 file structure', marker: 'The CR2 header (16 bytes)', cell: '43 52' },
  },
  {
    key: 'signature',
    zh: { path: 'file-signature/', lang: 'zh-CN', heading: '文件头（魔数）对照表', marker: '二进制格式的签名', cell: '50 4B 03 04' },
    en: { path: 'en/file-signature/', lang: 'en', heading: 'File signature (magic number) reference', marker: 'Signatures of binary formats', cell: '50 4B 03 04' },
  },
]

/** 页面在本站内的绝对地址（页面内链接一律带子路径前缀） */
function urlOf(relPath) {
  return new URL(relPath, `${ORIGIN}${BASE_PATH}`).href
}

/** 内链期望：本语言下工具页 / 常见问题页 / 另两个格式页（路径，不含域） */
const LOCALE_LINKS = {
  zh: {
    tool: '/filelancet/',
    faq: '/filelancet/faq/',
    psd: '/filelancet/formats/psd/',
    cr2: '/filelancet/formats/cr2/',
    signature: '/filelancet/file-signature/',
  },
  en: {
    tool: '/filelancet/en/',
    faq: '/filelancet/en/faq/',
    psd: '/filelancet/en/formats/psd/',
    cr2: '/filelancet/en/formats/cr2/',
    signature: '/filelancet/en/file-signature/',
  },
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

/** 静态 HTML 断言：head 与 noscript 正文（脚本不执行时也必须有内容） */
async function checkStatic(page, spec) {
  const url = urlOf(spec.path)
  const absolute = new URL(spec.path, PROD_BASE).href
  const response = await page.request.get(url)
  check(response.status() === 200, `${spec.path} 返回 200`)
  const html = await response.text()

  check(html.includes(`<html lang="${spec.lang}"`), `${spec.path} <html lang="${spec.lang}">`)
  check(
    html.includes(`<link rel="canonical" href="${absolute}"`),
    `${spec.path} canonical 自指 ${absolute}`
  )
  const hreflangs = [...html.matchAll(/hreflang="([^"]+)"/g)].map((m) => m[1])
  check(
    ['zh-CN', 'en', 'x-default'].every((lang) => hreflangs.includes(lang)),
    `${spec.path} 三条 hreflang 齐全（${hreflangs.join(', ')}）`
  )
  check(
    html.includes(`<meta property="og:url" content="${absolute}"`),
    `${spec.path} og:url 与本页一致`
  )
  check(
    /<meta\s+name="description"\s+content="[^"]{60,}"/.test(html),
    `${spec.path} 有 description（≥60 字符）`
  )
  // 正文在服务端返回的 HTML 里：noscript 分节标题、字段表与十六进制单元都要出现
  const noscript = html.match(/<noscript>([\s\S]*?)<\/noscript>/)?.[1] ?? ''
  check(noscript.includes(spec.marker), `${spec.path} noscript 含分节「${spec.marker}」`)
  check(noscript.includes(`<table`), `${spec.path} noscript 含字段表`)
  check(noscript.includes(spec.cell), `${spec.path} noscript 字段表含「${spec.cell}」`)
  check(
    /<a href="https:\/\/artozi\.com\/filelancet\/(en\/)?formats\/psd\/"/.test(noscript) ||
      /<a href="https:\/\/artozi\.com\/filelancet\/(en\/)?file-signature\/"/.test(noscript),
    `${spec.path} noscript 有格式页之间的内链`
  )
  return html
}

const { chromium } = await import('playwright')
const context = await chromium.launchPersistentContext(PROFILE_DIR, {
  headless: true,
  locale: 'zh-CN',
  viewport: { width: 1440, height: 1000 },
})

try {
  const page = context.pages()[0] ?? (await context.newPage())

  for (const entry of PAGES) {
    for (const locale of ['zh', 'en']) {
      const spec = entry[locale]
      const url = urlOf(spec.path)

      await checkStatic(page, spec)

      const response = await page.goto(url, { waitUntil: 'domcontentloaded' })
      check(
        Boolean(response && response.ok()),
        `${spec.path} 浏览器打开 200`
      )
      await page.locator('#root > *').waitFor({ timeout: 20000 })
      const heading = page.getByRole('heading', { name: spec.heading, level: 2 })
      await heading.waitFor({ timeout: 10000 })
      check(true, `${spec.path} 页内 H2「${spec.heading}」可见`)

      const sections = await page.locator('article > section').count()
      check(sections >= 6, `${spec.path} 正文分节 ${sections} 个（≥6）`)
      check(
        (await page.locator('article table').count()) >= 2,
        `${spec.path} 至少两张字段表`
      )

      // 内链：工具页 / 常见问题页 / 另两个格式页
      const links = LOCALE_LINKS[locale]
      for (const [key, href] of Object.entries(links)) {
        if (key === entry.key) continue
        const count = await page.locator(`article a[href="${href}"]`).count()
        check(count >= 1, `${spec.path} 正文有指向 ${key}（${href}）的内链`)
      }

      // 页首语言切换：格式页在两种语言的同一页之间互切
      const other = locale === 'zh' ? 'en' : 'zh'
      const switchHref = LOCALE_LINKS[other][entry.key]
      const switchLabel = locale === 'zh' ? 'EN' : '中'
      check(
        (await page
          .locator('header')
          .locator(`a[href="${switchHref}"]`)
          .count()) >= 1,
        `${spec.path} 页首语言切换指向 ${switchHref}` +
          `（${switchLabel}）`
      )

      const shot = path.join(SHOTS_DIR, `content-${entry.key}-${locale}.png`)
      await page.screenshot({ path: shot })
    }
  }

  // 入口不再单独占一行：格式页链接做进「支持的文件格式」列表里的格式名
  // （列表只在常见问题页；工具页只保留定位句 + 格式概览 + 常见问题页入口）。
  const ENTRY_TEXT = { zh: '格式结构专题', en: 'Format deep dives' }
  // 工具页概览四段文案的关键片段（与 content/site.ts 的 overview 逐字对应）
  const OVERVIEW_TEXT = {
    zh: {
      p1: 'File Lancet 是免费在线的文件结构解析与预览工具，能把文件拆成可展开的结构树',
      p2: '怎么判断格式：以文件头（签名 / 魔数）为准，先看内容、再看扩展名，两者不符时以内容为准。详见',
      p3: '支持 PSD/PSB、JPEG、TIFF、CR2/CRW、PNG、GIF、BMP、PDF、EPUB、ZIP、AI、CDR',
      p4: '更多常见问题与使用说明。',
      sigLabel: '文件头（魔数）对照表',
      more: '更多常见问题与使用说明。',
    },
    en: {
      p1: 'File Lancet is a free online file structure analysis and preview tool that expands a file into a structure tree',
      p2: 'How the format is decided: the file header (signature / magic number) comes first, content before extension',
      p3: 'Supports PSD/PSB, JPEG, TIFF, CR2/CRW, PNG, GIF, BMP, PDF, EPUB, ZIP, AI, CDR',
      p4: 'More FAQ and usage notes.',
      sigLabel: 'file signature (magic number) reference',
      more: 'More FAQ and usage notes.',
    },
  }
  const LIST_ITEM = {
    psd: { selector: 'dt', label: 'PSD / PSB' },
    cr2: { selector: 'dt', label: 'CR2' },
    // 「其它 / 未识别文件」这一条没有对应格式名，链接文字就是对照表标题
    signature: {
      selector: 'dd',
      label: {
        zh: '文件头（魔数）对照表',
        en: 'File signature (magic number) reference',
      },
    },
  }

  for (const locale of ['zh', 'en']) {
    const links = LOCALE_LINKS[locale]

    // 常见问题页：列表里的格式名即入口，href 指向本语言对应的格式页
    await page.goto(urlOf(links.faq.replace(BASE_PATH, '')), {
      waitUntil: 'domcontentloaded',
    })
    await page.locator('#root > *').waitFor({ timeout: 20000 })
    await page.locator(`a[href="${links.psd}"]`).first().waitFor({ timeout: 20000 })

    for (const [key, item] of Object.entries(LIST_ITEM)) {
      const scope =
        `#formats ${item.selector} a[href="${links[key]}"]`
      const count = await page.locator(scope).count()
      check(count === 1, `${links.faq} 列表里 ${key} 恰好一个链接（${scope}）`)
      const text = item.label[locale] ?? item.label
      const label = await page.locator(scope).first().innerText().catch(() => '')
      check(
        label.trim() === text,
        `${links.faq} 列表里 ${key} 的链接文字是「${text}」（实际「${label.trim()}」）`
      )
    }
    check(
      (await page.locator('a[href*="crw"]').count()) === 0,
      `${links.faq} 没有给 CRW 造死链`
    )
    check(
      (await page.getByText(ENTRY_TEXT[locale]).count()) === 0,
      `${links.faq} 底部专题入口行已不存在`
    )

    // 新增问答「怎么判断文件格式 / How to tell what format a file is」及其指向对照表的链接
    const faqQuestion = {
      zh: '怎么判断文件格式？',
      en: 'How to tell what format a file is',
    }[locale]
    check(
      (await page.locator('#faq dt').count()) === 7,
      `${links.faq} 常见问题为 7 组问答`
    )
    check(
      (await page.locator(`#faq dt`, { hasText: faqQuestion }).count()) === 1,
      `${links.faq} 含新问答「${faqQuestion}」`
    )
    check(
      (await page.locator(`#faq dd a[href="${links.signature}"]`).count()) === 1,
      `${links.faq} 新问答里链到对照表（${links.signature}）`
    )

    // 工具页概览：四段文案（定位 → 怎么判断格式 → 支持格式 → 常见问题入口），链接只落在指定片段
    await page.goto(urlOf(links.tool.replace(BASE_PATH, '')), {
      waitUntil: 'domcontentloaded',
    })
    await page.locator('#root > *').waitFor({ timeout: 20000 })
    await page.locator(`a[href="${links.psd}"]`).first().waitFor({ timeout: 20000 })
    const norm = (text) => text.replace(/\s+/g, ' ').trim()
    // 用整页可见文本做包含断言：概览里的链接把句子切成多个节点，逐元素取文本会漏
    const overview = norm(await page.locator('body').innerText())
    for (const key of ['p1', 'p2', 'p3', 'p4']) {
      const expected = OVERVIEW_TEXT[locale][key]
      check(
        overview.includes(norm(expected)),
        `${links.tool} 概览第 ${key.slice(1)} 段文案正确：${expected.slice(0, 20)}…`
      )
    }
    check(
      (await page.getByText(ENTRY_TEXT[locale]).count()) === 0,
      `${links.tool} 专题入口行已随整段替换移除`
    )
    // 对照表 1 处（第二段）、PSD/PSB 与 CR2 各 1 处（第三段）、FAQ 1 处（第四段）
    for (const [key, expected] of [
      ['signature', 1],
      ['psd', 1],
      ['cr2', 1],
      ['faq', 1],
    ]) {
      check(
        (await page.locator(`a[href="${links[key]}"]`).count()) === expected,
        `${links.tool} 概览里 ${key} 链接 ${expected} 处`
      )
    }
    const linkTexts = async (key) =>
      (await page.locator(`a[href="${links[key]}"]`).allInnerTexts()).map((t) => t.trim())
    check(
      (await linkTexts('psd')).includes('PSD/PSB'),
      `${links.tool} 支持格式里的 PSD/PSB 是行内链接`
    )
    check(
      (await linkTexts('cr2')).includes('CR2'),
      `${links.tool} 支持格式里的 CR2 是行内链接（CRW 保持纯文本）`
    )
    check(
      (await linkTexts('signature')).includes(OVERVIEW_TEXT[locale].sigLabel),
      `${links.tool} 第二段的对照表链接文字正确`
    )
    check(
      (await linkTexts('faq')).includes(OVERVIEW_TEXT[locale].more),
      `${links.tool} 第四段整句链到常见问题页`
    )
    check(
      (await page.locator('a[href*="crw"]').count()) === 0,
      `${links.tool} 没有给 CRW 造死链`
    )

    // 静态 HTML：不执行脚本时，常见问题页列表里的链接同样可点、href 正确
    const faqHtml = await (await page.request.get(urlOf(links.faq.replace(BASE_PATH, '')))).text()
    const faqNoScript = faqHtml.match(/<noscript>([\s\S]*?)<\/noscript>/)?.[1] ?? ''
    for (const key of ['psd', 'cr2', 'signature']) {
      check(
        faqNoScript.includes(`<a href="https://artozi.com${links[key]}"`),
        `常见问题页 noscript 列表里有 ${key} 的链接（https://artozi.com${links[key]}）`
      )
    }
    check(
      !/href="[^"]*crw/i.test(faqNoScript),
      '常见问题页 noscript 没有 CRW 死链'
    )
    check(
      !faqNoScript.includes(ENTRY_TEXT[locale]),
      '常见问题页 noscript 里专题入口文字已移除'
    )
    // 静态 HTML：新问答与对照表链接都在 noscript 里，FAQPage 结构化数据为 7 组
    check(
      faqNoScript.includes(faqQuestion),
      `常见问题页 noscript 含新问答「${faqQuestion}」`
    )
    check(
      faqNoScript.includes(`<a href="https://artozi.com${links.signature}"`),
      '常见问题页 noscript 新问答里链到对照表'
    )
    const faqLd = faqHtml.match(
      /<script type="application\/ld\+json">([\s\S]*?)<\/script>/
    )?.[1]
    const mainEntity = faqLd ? JSON.parse(faqLd)['@graph']?.[0]?.mainEntity : null
    check(
      Array.isArray(mainEntity) && mainEntity.length === 7,
      `常见问题页 FAQPage mainEntity 为 7 组（实际 ${Array.isArray(mainEntity) ? mainEntity.length : '解析失败'}）`
    )
    check(
      Array.isArray(mainEntity) &&
        mainEntity.some((item) => item.name === faqQuestion),
      'FAQPage 里含新问答'
    )
    const toolHtml = await (await page.request.get(urlOf(links.tool.replace(BASE_PATH, '')))).text()
    const toolNoScript = toolHtml.match(/<noscript>([\s\S]*?)<\/noscript>/)?.[1] ?? ''
    // 工具页 noscript：四段文案与同款链接，href 是生产域绝对地址
    const spec = OVERVIEW_TEXT[locale]
    // 去标签后再比对（按 '' 拼接，恢复成读者看到的连续文本）：正文里的链接把句子切成多个节点
    const toolNoScriptText = (toolNoScript.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ')).trim()
    for (const key of ['p1', 'p2', 'p3', 'p4']) {
      check(
        toolNoScriptText.includes(spec[key].replace(/\s+/g, ' ')),
        `工具页 noscript 第 ${key.slice(1)} 段与可见正文一致`
      )
    }
    check(
      toolNoScript.includes(
        `<a href="https://artozi.com${links.signature}" style="color:#f08bb1">${spec.sigLabel}</a>`
      ),
      '工具页 noscript 第二段的对照表链接 href 正确'
    )
    for (const [key, label] of [
      ['psd', 'PSD/PSB'],
      ['cr2', 'CR2'],
      ['faq', spec.more],
    ]) {
      check(
        toolNoScript.includes(
          `<a href="https://artozi.com${links[key]}" style="color:#f08bb1">${label}</a>`
        ),
        `工具页 noscript 里 ${key} 链接是 ${label}`
      )
    }
    check(
      !toolNoScript.includes(ENTRY_TEXT[locale]),
      '工具页 noscript 里的专题入口行已移除'
    )
    check(
      !/href="[^"]*crw/i.test(toolNoScript),
      '工具页 noscript 没有 CRW 死链'
    )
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
