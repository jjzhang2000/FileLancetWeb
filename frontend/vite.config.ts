import { defineConfig, type Plugin, type IndexHtmlTransformContext } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'
import { fileURLToPath } from 'url'
import { SITE_CONTENT, type SiteBlock, type SiteLocale } from './src/content/site.ts'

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

function renderNoscriptBlocks(blocks: SiteBlock[]): string {
  return blocks
    .map((block) => {
      if (block.type === 'p') {
        return `<p style="margin:0 0 10px">${escapeHtml(block.text)}</p>`
      }
      if (block.type === 'ul') {
        const items = block.items
          .map((item) => `<li style="margin:0 0 4px">${escapeHtml(item)}</li>`)
          .join('')
        return `<ul style="margin:0 0 10px;padding-left:20px;${MUTED}">${items}</ul>`
      }
      if (block.type === 'qa') {
        const items = block.items
          .map(
            ({ q, a }) =>
              `<dt style="margin:8px 0 2px;font-weight:600">${escapeHtml(q)}</dt>` +
              `<dd style="margin:0 0 4px;${MUTED}">${escapeHtml(a)}</dd>`
          )
          .join('')
        return `<dl style="margin:0 0 10px">${items}</dl>`
      }
      return block.groups
        .map((group) => {
          const items = group.items
            .map(
              ({ name, detail }) =>
                `<dt style="margin:6px 0 2px;font-weight:600">${escapeHtml(name)}</dt>` +
                `<dd style="margin:0 0 2px;${MUTED}">${escapeHtml(detail)}</dd>`
            )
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
/** 另一语言版本的同页链接：脚本不可用时页首的语言切换器不渲染，noscript 里必须仍可切换 */
function otherLangLink(site: SiteLocale, page: 'tool' | 'faq') {
  const other = site.lang === 'en' ? SITE_CONTENT.zh : SITE_CONTENT.en
  return {
    href: page === 'faq' ? other.faq.url : other.url,
    label: site.otherLangLabel,
    hreflang: other.lang,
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

/** 工具页 noscript：定位句 + 格式概览的一句话 + 常见问题页入口 + 语言切换 */
function renderToolNoscript(site: SiteLocale): string {
  return noscriptShell(
    site,
    `<h1 style="font-size:22px;margin:0 0 12px">` +
      `<a href="${site.url}" style="color:inherit;text-decoration:none">${escapeHtml(site.h1)}</a></h1>` +
      `<p style="margin:0 0 10px">${escapeHtml(site.summary)}</p>` +
      `<p style="margin:0 0 10px;${MUTED}">${escapeHtml(site.formatLine)}</p>` +
      `<p style="margin:0 0 10px">` +
      `<a href="${site.faq.url}" style="color:#f08bb1">${escapeHtml(site.faqLink)}</a></p>`,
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
        )}</h2>` + renderNoscriptBlocks(section.blocks)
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
        description: site.summary,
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
        mainEntity: questions.map(({ q, a }) => ({
          '@type': 'Question',
          name: q,
          acceptedAnswer: { '@type': 'Answer', text: a },
        })),
      },
    ],
  })
}

/** 入口文件是否属于常见问题页（`faq/index.html`、`en/faq/index.html`） */
function isFaqEntry(filename: string): boolean {
  return /(^|[\\/])faq[\\/]/.test(filename)
}

/**
 * 按语言与页面注入 `<noscript>` 静态内容与 JSON-LD：四个 HTML 入口共用一份内容源
 * （`src/content/site.ts`），`lang` 属性决定语言，入口文件位置决定页面（工具页 / 常见问题页）。
 * dev 与 build 都生效。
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
        const faq = isFaqEntry(ctx.filename)
        return {
          html,
          tags: [
            {
              tag: 'script',
              attrs: { type: 'application/ld+json' },
              children: faq ? renderFaqJsonLd(site) : renderSoftwareJsonLd(site),
              injectTo: 'head',
            },
            {
              tag: 'noscript',
              children: faq
                ? renderFaqNoscript(site)
                : renderToolNoscript(site),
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
      // 中英各自独立 URL，且工具页与常见问题页各自一个产物：
      // 中文 `/filelancet/`、`/filelancet/faq/`，英文 `/filelancet/en/`、
      // `/filelancet/en/faq/`。四个入口共用同一份 main.tsx，页面由路径分派，
      // head（title/description/canonical/hreflang/og）分别写在各自 HTML 里，
      // 构建后产出 dist/index.html、dist/faq/index.html、dist/en/index.html
      // 与 dist/en/faq/index.html。
      input: {
        main: path.resolve(__dirname, 'index.html'),
        faq: path.resolve(__dirname, 'faq/index.html'),
        en: path.resolve(__dirname, 'en/index.html'),
        enFaq: path.resolve(__dirname, 'en/faq/index.html'),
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
