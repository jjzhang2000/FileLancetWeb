import { defineConfig, type Plugin, type IndexHtmlTransformContext } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'
import { fileURLToPath } from 'url'
import { SITE_CONTENT, type ContentPageKey, type SiteBlock, type SiteInlinePart, type SiteLocale, type SiteTableCell } from './src/content/site.ts'
import {
  FORMAT_CONTENT,
  pageAbsoluteUrl,
  type FormatPageId,
} from './src/content/formats.ts'
import { officialSpecSection } from './src/content/formats-specs.ts'

const __dirname = path.dirname(fileURLToPath(import.meta.url))

// 前端请求 /filelancet/api/*，开发与预览环境去掉子路径前缀后转发到后端 /api/*
const apiProxy = {
  '/filelancet/api': {
    target: 'http://localhost:8000',
    changeOrigin: true,
    rewrite: (p: string) => p.replace(/^\/filelancet\/api/, '/api'),
  },
}

const REPO_URL = 'https://github.com/jjzhang2000/FileLancetWeb'
const ICP_TEXT = '沪ICP备2026063802号-1'
const POLICE_TEXT = '沪公网安备31010702011005号'

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/** noscript 里正文块的样式：禁用脚本时没有 CSS，一律行内声明 */
const MUTED = 'color:#d4d4d8'

/** 行内代码（十六进制字节、字段名）的行内样式 */
const CODE_STYLE =
  'font-family:ui-monospace,Consolas,monospace;background:#27272a;border-radius:3px;padding:0 3px'

/**
 * 正文行内渲染：`` `代码` `` 包成 `<code>`，其余按 HTML 转义。
 * 与 React 侧 `SiteBlocks` 的 `withCode` 同一套规则（两处内容必须逐字一致）。
 */
function renderInline(text: string): string {
  return text
    .split(/(`[^`]+`)/g)
    .map((part) =>
      part.length > 2 && part.startsWith('`') && part.endsWith('`')
        ? `<code style="${CODE_STYLE}">${escapeHtml(part.slice(1, -1))}</code>`
        : escapeHtml(part)
    )
    .join('')
}

function renderNoscriptBlocks(blocks: SiteBlock[], locale: 'zh' | 'en'): string {
  return blocks
    .map((block) => {
      if (block.type === 'p') {
        return `<p style="margin:0 0 10px">${renderInline(block.text)}</p>`
      }
      if (block.type === 'ul') {
        const items = block.items
          .map((item) => `<li style="margin:0 0 4px">${renderInline(item)}</li>`)
          .join('')
        return `<ul style="margin:0 0 10px;padding-left:20px;${MUTED}">${items}</ul>`
      }
      if (block.type === 'qa') {
        const items = block.items
          .map(({ q, a, link }) => {
            const trailing = link
              ? ` <a href="${pageAbsoluteUrl(locale, link.page)}" style="color:#f08bb1">${escapeHtml(
                  link.label
                )}</a>`
              : ''
            return (
              `<dt style="margin:8px 0 2px;font-weight:600">${escapeHtml(q)}</dt>` +
              `<dd style="margin:0 0 4px;${MUTED}">${escapeHtml(a)}${trailing}</dd>`
            )
          })
          .join('')
        return `<dl style="margin:0 0 10px">${items}</dl>`
      }
      if (block.type === 'extern') {
        // 官方规范外链：新窗口打开并带 noopener noreferrer，锚文本是来源名称
        const items = block.items
          .map(
            ({ name, url, note }) =>
              `<li style="margin:0 0 4px">` +
              `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" ` +
              `style="color:#f08bb1">${escapeHtml(name)}</a>, ` +
              `<span style="${MUTED}">${escapeHtml(note)}</span></li>`
          )
          .join('')
        return `<ul style="margin:0 0 10px;padding-left:20px">${items}</ul>`
      }
      if (block.type === 'table') {
        // 字段表：表头一行，单元格之间用细边框分隔；窄屏可横向滚动
        const head = block.columns
          .map(
            (column) =>
              `<th style="border-bottom:1px solid #3f3f46;padding:4px 6px;text-align:left;font-weight:600;white-space:nowrap">${escapeHtml(
                column
              )}</th>`
          )
          .join('')
        // 单元格可以是纯文本，也可以是带 page 的链接（格式名 / 后缀链到格式页）
        const renderCell = (cell: SiteTableCell): string =>
          typeof cell === 'string'
            ? renderInline(cell)
            : `<a href="${pageAbsoluteUrl(locale, cell.page)}" style="color:#f08bb1">${escapeHtml(
                cell.text
              )}</a>`
        const body = block.rows
          .map(
            (row) =>
              `<tr>${row
                .map(
                  (cell) =>
                    `<td style="border-bottom:1px solid #33333a;padding:4px 6px;vertical-align:top;${MUTED}">${renderCell(
                      cell
                    )}</td>`
                )
                .join('')}</tr>`
          )
          .join('')
        return (
          `<div style="margin:0 0 12px;overflow-x:auto">` +
          `<table style="width:100%;border-collapse:collapse;font-size:13px">` +
          `<thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`
        )
      }
      if (block.type === 'links') {
        const items = block.items
          .map(
            ({ page, label }) =>
              `<li style="margin:0 0 4px">` +
              `<a href="${pageAbsoluteUrl(locale, page)}" style="color:#f08bb1">${escapeHtml(
                label
              )}</a></li>`
          )
          .join('')
        return `<ul style="margin:0 0 10px;padding-left:20px;${MUTED}">${items}</ul>`
      }
      return block.groups
        .map((group) => {
          const items = group.items
            .map(({ name, detail, page, linkLabel }) => {
              // 有专属格式页的格式：格式名本身即链接；链接不落在名称上时追加到说明之后
              const label =
                page && !linkLabel
                  ? `<a href="${pageAbsoluteUrl(locale, page)}" style="color:#f08bb1;` +
                    `font-family:ui-monospace,Consolas,monospace">${escapeHtml(name)}</a>`
                  : escapeHtml(name)
              const trailing =
                page && linkLabel
                  ? ` <a href="${pageAbsoluteUrl(locale, page)}" style="color:#f08bb1">${escapeHtml(
                      linkLabel
                    )}</a>`
                  : ''
              return (
                `<dt style="margin:6px 0 2px;font-weight:600">${label}</dt>` +
                `<dd style="margin:0 0 2px;${MUTED}">${escapeHtml(detail)}${trailing}</dd>`
              )
            })
            .join('')
          return (
            `<h3 style="font-size:14px;margin:14px 0 4px">${escapeHtml(group.title)}</h3>` +
            `<dl style="margin:0 0 8px">${items}</dl>`
          )
        })
        .join('')
    })
    .join('')
}

/**
 * 无脚本环境下的静态内容：与 React 渲染的页面同源（同一份 `SITE_CONTENT`），
 * 因此不存在 cloaking——禁用 JS 时看到的就是该页正文的静态版本。
 *
 * 两个页面各写一份：工具页只留定位、格式概览与常见问题页入口；常见问题页承载完整正文。
 * 两页内容不互相镜像，避免重复正文被判定为堆砌。
 */
/** 站点语言 → `SITE_CONTENT` / `FORMAT_CONTENT` 的键（`zh` / `en`） */
function localeKeyOf(site: SiteLocale): 'zh' | 'en' {
  return site.lang === 'en' ? 'en' : 'zh'
}

/** 另一种语言 */
function otherLocaleKey(site: SiteLocale): 'zh' | 'en' {
  return localeKeyOf(site) === 'en' ? 'zh' : 'en'
}

function otherLangLink(site: SiteLocale, page: ContentPageKey) {
  const other = otherLocaleKey(site)
  return {
    href: pageAbsoluteUrl(other, page),
    label: site.otherLangLabel,
    hreflang: SITE_CONTENT[other].lang,
  }
}

function noscriptShell(
  site: SiteLocale,
  body: string,
  lang: { href: string; label: string; hreflang: string }
): string {
  // 句末标点跟随语言：英文说明句以句点收尾
  const period = site.lang === 'en' ? '.' : '。'
  return (
    `<div style="max-width:720px;margin:48px auto;padding:0 20px;line-height:1.8;` +
    `font-family:system-ui,-apple-system,'Segoe UI','Microsoft YaHei',sans-serif;color:#f2f2f3;background:#131316">` +
    body +
    `<p style="margin:14px 0 0">` +
    `<a href="${lang.href}" hreflang="${lang.hreflang}" style="color:#f08bb1">${escapeHtml(lang.label)}</a></p>` +
    `<p style="margin:10px 0 0;${MUTED}">${escapeHtml(site.jsNotice)} ` +
    `<a href="${REPO_URL}" style="color:#f08bb1">github.com/jjzhang2000/FileLancetWeb</a>${period}</p>` +
    `<p style="margin:8px 0 0;font-size:12px;${MUTED}">` +
    `<a href="https://beian.miit.gov.cn/" style="color:#a1a1aa">${ICP_TEXT}</a>` +
    ` · ${POLICE_TEXT}</p>` +
    `</div>`
  )
}

/** 工具页 noscript：四段概览（同文案同链接）+ 语言切换 */
function renderToolNoscript(site: SiteLocale): string {
  const locale = localeKeyOf(site)
  // 行内片段：带 page 的片段渲染成生产域绝对地址的链接（与 React 版 SiteSummary 同一套数据）
  const renderParts = (parts: SiteInlinePart[]): string =>
    parts
      .map((part) =>
        part.page
          ? `<a href="${pageAbsoluteUrl(locale, part.page)}" style="color:#f08bb1">${escapeHtml(
              part.text
            )}</a>`
          : escapeHtml(part.text)
      )
      .join('')
  const overview = site.overview
    .map(
      (paragraph, index) =>
        `<p style="margin:0 0 10px;${index === 0 ? '' : MUTED}">${renderParts(paragraph)}</p>`
    )
    .join('')
  return noscriptShell(
    site,
    `<h1 style="font-size:22px;margin:0 0 12px">` +
      `<a href="${site.url}" style="color:inherit;text-decoration:none">${escapeHtml(site.h1)}</a></h1>` +
      overview,
    otherLangLink(site, 'tool')
  )
}

/** 常见问题页 noscript：完整正文（七个 H2 与各自内容）+ 回到工具页 + 语言切换 */
function renderFaqNoscript(site: SiteLocale): string {
  const sections = site.sections
    .map(
      (section) =>
        `<h2 style="font-size:16px;margin:22px 0 8px;padding-bottom:4px;border-bottom:1px solid #3f3f46">${escapeHtml(
          section.heading
        )}</h2>` + renderNoscriptBlocks(section.blocks, localeKeyOf(site))
    )
    .join('')
  return noscriptShell(
    site,
    // 标题本身即回工具页的入口（脚本可用时由页首 logo 与 H1 链接承担同一职责）
    `<h1 style="font-size:22px;margin:0 0 12px">` +
      `<a href="${site.url}" style="color:inherit;text-decoration:none">${escapeHtml(site.faq.heading)}</a></h1>` +
      `<p style="margin:0 0 10px">${escapeHtml(site.summary)}</p>` +
      sections +
      `<p style="margin:8px 0 0">` +
      `<a href="${site.url}" style="color:#f08bb1">${escapeHtml(site.faq.backLink)}</a></p>`,
    otherLangLink(site, 'faq')
  )
}

/**
 * 格式介绍页 noscript：完整正文（导语 + 各节 h2 与字段表）+ 相关页面入口 + 语言切换。
 * 内容与 React 版同源（`src/content/formats.ts`），禁用脚本时也能读到全部字段表。
 */
function renderFormatNoscript(site: SiteLocale, page: FormatPageId): string {
  const locale = localeKeyOf(site)
  const content = FORMAT_CONTENT[locale].pages[page]
  // 末尾固定追加「官方规范与定义」：与渲染版 FormatPage 共用 officialSpecSection，保证两侧一致
  const sections = [...content.sections, officialSpecSection(locale, page)]
    .map(
      (section) =>
        `<h2 style="font-size:16px;margin:22px 0 8px;padding-bottom:4px;border-bottom:1px solid #3f3f46">${escapeHtml(
          section.heading
        )}</h2>` + renderNoscriptBlocks(section.blocks, locale)
    )
    .join('')
  return noscriptShell(
    site,
    // 标题即回本语言工具页的入口（脚本可用时由页首 logo 与 H1 链接承担同一职责）
    `<h1 style="font-size:22px;margin:0 0 12px">` +
      `<a href="${pageAbsoluteUrl(locale, 'tool')}" style="color:inherit;text-decoration:none">${escapeHtml(
        content.heading
      )}</a></h1>` +
      `<p style="margin:0 0 10px">${escapeHtml(content.lead)}</p>` +
      sections,
    otherLangLink(site, page)
  )
}

/** 工具页结构化数据：SoftwareApplication */
function renderSoftwareJsonLd(site: SiteLocale): string {
  return JSON.stringify({
    '@context': 'https://schema.org',
    '@graph': [
      {
        '@type': 'SoftwareApplication',
        name: 'File Lancet',
        applicationCategory: 'DeveloperApplication',
        operatingSystem: 'Any',
        url: site.url,
        // 概览首段就是页面上那一段定位句（拼成纯文本，与可见文案一致）
        description: site.overview[0].map((part) => part.text).join(''),
        inLanguage: site.lang,
        isAccessibleForFree: true,
        offers: { '@type': 'Offer', price: '0', priceCurrency: 'USD' },
      },
    ],
  })
}

/** 常见问题页结构化数据：FAQPage，问答与页面可见内容逐字一致 */
function renderFaqJsonLd(site: SiteLocale): string {
  const faqBlock = site.sections
    .find((section) => section.id === 'faq')
    ?.blocks.find((block) => block.type === 'qa')
  const questions = faqBlock && faqBlock.type === 'qa' ? faqBlock.items : []
  return JSON.stringify({
    '@context': 'https://schema.org',
    '@graph': [
      {
        '@type': 'FAQPage',
        url: site.faq.url,
        inLanguage: site.lang,
        mainEntity: questions.map(({ q, a, link }) => ({
          '@type': 'Question',
          name: q,
          // 答句里的锚文本并进 JSON-LD 的纯文本答案，与可见内容逐字一致
          acceptedAnswer: {
            '@type': 'Answer',
            text: link ? `${a} ${link.label}` : a,
          },
        })),
      },
    ],
  })
}

/** 格式介绍页结构化数据：TechArticle，标题与导语与页面可见内容逐字一致 */
function renderFormatJsonLd(site: SiteLocale, page: FormatPageId): string {
  const content = FORMAT_CONTENT[localeKeyOf(site)].pages[page]
  return JSON.stringify({
    '@context': 'https://schema.org',
    '@graph': [
      {
        '@type': 'TechArticle',
        headline: content.heading,
        description: content.lead,
        url: pageAbsoluteUrl(localeKeyOf(site), page),
        inLanguage: site.lang,
        isPartOf: {
          '@type': 'WebSite',
          name: 'File Lancet',
          url: pageAbsoluteUrl(localeKeyOf(site), 'tool'),
        },
      },
    ],
  })
}

/**
 * 入口文件属于哪一页：`formats/<slug>/`（slug 取自 `FORMAT_CONTENT` 的键，新增格式页
 * 无需再改这里）、`file-signature/`、`faq/`，其余按工具页。
 * 中英两份入口在文件名上只差一层 `en/`，页面判定与语言判定互不影响。
 */
function entryPage(filename: string): ContentPageKey {
  if (/[\\/]file-signature[\\/]/.test(filename)) return 'signature'
  if (/[\\/]faq[\\/]/.test(filename)) return 'faq'
  const slug = filename.match(/[\\/]formats[\\/]([a-z0-9-]+)[\\/]/)?.[1]
  if (slug && slug in FORMAT_CONTENT.zh.pages) return slug as ContentPageKey
  return 'tool'
}

/** 页面 → 结构化数据 */
function renderJsonLd(site: SiteLocale, page: ContentPageKey): string {
  if (page === 'faq') return renderFaqJsonLd(site)
  if (page === 'tool') return renderSoftwareJsonLd(site)
  return renderFormatJsonLd(site, page)
}

/** 页面 → noscript 正文 */
function renderNoscript(site: SiteLocale, page: ContentPageKey): string {
  if (page === 'faq') return renderFaqNoscript(site)
  if (page === 'tool') return renderToolNoscript(site)
  return renderFormatNoscript(site, page)
}

/**
 * 按语言与页面注入 `<noscript>` 静态内容与 JSON-LD：七个 HTML 入口共用两份内容源
 * （`src/content/site.ts` 与 `src/content/formats.ts`），`lang` 属性决定语言，
 * 入口文件位置决定页面（工具页 / 常见问题页 / 三个格式介绍页）。dev 与 build 都生效。
 */
function seoPlugin(): Plugin {
  return {
    name: 'filelancet-seo',
    transformIndexHtml: {
      order: 'pre',
      handler(html: string, ctx: IndexHtmlTransformContext) {
        const site = /<html[^>]*\slang="en/.test(html)
          ? SITE_CONTENT.en
          : SITE_CONTENT.zh
        const page = entryPage(ctx.filename)
        return {
          html,
          tags: [
            {
              tag: 'script',
              attrs: { type: 'application/ld+json' },
              children: renderJsonLd(site, page),
              injectTo: 'head',
            },
            {
              tag: 'noscript',
              children: renderNoscript(site, page),
              injectTo: 'body-prepend',
            },
          ],
        }
      },
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  // 部署在子路径下，静态资源统一带该前缀
  base: '/filelancet/',
  plugins: [react(), tailwindcss(), seoPlugin()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  build: {
    rollupOptions: {
      // 中英各自独立 URL，且每个页面各自一个产物：
      // 中文 `/filelancet/`、`/filelancet/faq/`、`/filelancet/formats/psd/`、
      // `/filelancet/formats/cr2/`、`/filelancet/formats/rar/`、`/filelancet/formats/7z/`、
      // `/filelancet/file-signature/`，英文是它们在
      // `/filelancet/en/` 下的同构路径。所有入口共用同一份 main.tsx，页面由路径分派，
      // head（title/description/canonical/hreflang/og）分别写在各自 HTML 里，
      // 构建后按入口文件的相对路径产出 dist/<同路径>/index.html。
      input: {
        main: path.resolve(__dirname, 'index.html'),
        faq: path.resolve(__dirname, 'faq/index.html'),
        psd: path.resolve(__dirname, 'formats/psd/index.html'),
        cr2: path.resolve(__dirname, 'formats/cr2/index.html'),
        crw: path.resolve(__dirname, 'formats/crw/index.html'),
        tiff: path.resolve(__dirname, 'formats/tiff/index.html'),
        dng: path.resolve(__dirname, 'formats/dng/index.html'),
        arw: path.resolve(__dirname, 'formats/arw/index.html'),
        nef: path.resolve(__dirname, 'formats/nef/index.html'),
        raf: path.resolve(__dirname, 'formats/raf/index.html'),
        jpeg: path.resolve(__dirname, 'formats/jpeg/index.html'),
        png: path.resolve(__dirname, 'formats/png/index.html'),
        gif: path.resolve(__dirname, 'formats/gif/index.html'),
        bmp: path.resolve(__dirname, 'formats/bmp/index.html'),
        pdf: path.resolve(__dirname, 'formats/pdf/index.html'),
        ai: path.resolve(__dirname, 'formats/ai/index.html'),
        cdr: path.resolve(__dirname, 'formats/cdr/index.html'),
        zip: path.resolve(__dirname, 'formats/zip/index.html'),
        rar: path.resolve(__dirname, 'formats/rar/index.html'),
        sevenzip: path.resolve(__dirname, 'formats/7z/index.html'),
        epub: path.resolve(__dirname, 'formats/epub/index.html'),
        text: path.resolve(__dirname, 'formats/text/index.html'),
        signature: path.resolve(__dirname, 'file-signature/index.html'),
        en: path.resolve(__dirname, 'en/index.html'),
        enFaq: path.resolve(__dirname, 'en/faq/index.html'),
        enPsd: path.resolve(__dirname, 'en/formats/psd/index.html'),
        enCr2: path.resolve(__dirname, 'en/formats/cr2/index.html'),
        enCrw: path.resolve(__dirname, 'en/formats/crw/index.html'),
        enTiff: path.resolve(__dirname, 'en/formats/tiff/index.html'),
        enDng: path.resolve(__dirname, 'en/formats/dng/index.html'),
        enArw: path.resolve(__dirname, 'en/formats/arw/index.html'),
        enNef: path.resolve(__dirname, 'en/formats/nef/index.html'),
        enRaf: path.resolve(__dirname, 'en/formats/raf/index.html'),
        enJpeg: path.resolve(__dirname, 'en/formats/jpeg/index.html'),
        enPng: path.resolve(__dirname, 'en/formats/png/index.html'),
        enGif: path.resolve(__dirname, 'en/formats/gif/index.html'),
        enBmp: path.resolve(__dirname, 'en/formats/bmp/index.html'),
        enPdf: path.resolve(__dirname, 'en/formats/pdf/index.html'),
        enAi: path.resolve(__dirname, 'en/formats/ai/index.html'),
        enCdr: path.resolve(__dirname, 'en/formats/cdr/index.html'),
        enZip: path.resolve(__dirname, 'en/formats/zip/index.html'),
        enRar: path.resolve(__dirname, 'en/formats/rar/index.html'),
        enSevenZip: path.resolve(__dirname, 'en/formats/7z/index.html'),
        enEpub: path.resolve(__dirname, 'en/formats/epub/index.html'),
        enText: path.resolve(__dirname, 'en/formats/text/index.html'),
        enSignature: path.resolve(__dirname, 'en/file-signature/index.html'),
      },
    },
  },
  server: {
    proxy: apiProxy,
  },
  // e2e 用 vite preview 提供产物，同样需要把接口转发到本地后端
  preview: {
    proxy: apiProxy,
  },
})
