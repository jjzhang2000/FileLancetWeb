import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react"
import { en } from "./en"
import { zh, type MessageKey } from "./zh"

export type Locale = "zh" | "en"

/** 支持的界面语言，顺序即切换器里的顺序 */
export const LOCALES: readonly Locale[] = ["zh", "en"]

/** 手选语言的存储键：只在用户手点切换时写入 */
const STORAGE_KEY = "fl.locale"

const MESSAGES: Record<Locale, Record<MessageKey, string>> = { zh, en }

/** `<html lang>` 与 Intl 使用的语言标签 */
const LANG_TAG: Record<Locale, string> = { zh: "zh-CN", en: "en" }

export type Translate = (key: MessageKey, ...params: (string | number)[]) => string

/** 把 `?lang=` 或存储值规整成受支持的语言；无法识别返回 null */
function normalize(value: string | null | undefined): Locale | null {
  const text = (value ?? "").trim().toLowerCase()
  if (!text) return null
  if (text.startsWith("zh")) return "zh"
  if (text.startsWith("en")) return "en"
  return null
}

/** URL `?lang=`：只作用于本次访问，不写存储（e2e 与分享链接的稳定入口） */
export function readQueryLocale(search: string): Locale | null {
  if (!search) return null
  return normalize(new URLSearchParams(search).get("lang"))
}

/**
 * 路径语言：`/filelancet/`、`/filelancet/faq/` 与格式介绍页（`formats/*`、`file-signature/`）为中文，
 * `en/` 下的同构路径为英文。路径是最高优先级——否则「曾手选英文」的
 * 存储值会把中文 URL 顶掉。
 */
export function readPathLocale(
  pathname: string = typeof window === "undefined" ? "" : window.location.pathname
): Locale | null {
  const base = import.meta.env.BASE_URL.replace(/\/+$/, "")
  if (!pathname.startsWith(base)) return null
  const rest = pathname.slice(base.length).replace(/^\/+/, "").toLowerCase()
  const first = rest.split("/")[0] ?? ""
  // 根路径（/filelancet/）、带尾斜杠的中文路径与中文常见问题页都归中文；其余未知路径不表态
  if (!first) return "zh"
  if (first === "faq") return "zh"
  // 格式介绍页：/filelancet/formats/* 与 /filelancet/file-signature/ 都是中文
  if (first === "formats" || first === "file-signature") return "zh"
  if (first === "en") return "en"
  return null
}

/** 读取手选语言：非法值直接清除并回退探测 */
function readStoredLocale(): Locale | null {
  if (typeof window === "undefined") return null
  let raw: string | null = null
  try {
    raw = window.localStorage.getItem(STORAGE_KEY)
  } catch {
    return null
  }
  if (!raw) return null
  const locale = normalize(raw)
  if (!locale) {
    try {
      window.localStorage.removeItem(STORAGE_KEY)
    } catch {
      // 存储不可用时忽略
    }
  }
  return locale
}

/**
 * 浏览器语言探测：取 `navigator.languages[0]`（为空时退回 `navigator.language`），
 * 小写后以 `zh` 开头即中文（覆盖简繁、地区与脚本子标签），其余一律英文。
 */
export function detectLocale(): Locale {
  if (typeof navigator === "undefined") return "en"
  const primary = navigator.languages?.[0] || navigator.language || ""
  return primary.toLowerCase().startsWith("zh") ? "zh" : "en"
}

/** 优先级：路径 > `?lang=` > 手选 > 浏览器探测 > 英文 */
export function resolveInitialLocale(search?: string): Locale {
  const query =
    search ?? (typeof window === "undefined" ? "" : window.location.search)
  return (
    readPathLocale() ??
    readQueryLocale(query) ??
    readStoredLocale() ??
    detectLocale() ??
    "en"
  )
}

/**
 * 当前语言（模块级快照）：供非 React 代码（如接口错误兜底）按同一语言取文案。
 * Provider 每次渲染都会同步它，保证子组件渲染时已经是最新值。
 */
let activeLocale: Locale = "zh"

export function getLocale(): Locale {
  return activeLocale
}

export function localeTag(locale: Locale = activeLocale): string {
  return LANG_TAG[locale]
}

/** 数字格式化统一走 `Intl.NumberFormat(locale)`，不跟随浏览器 */
export function formatNumber(
  value: number,
  locale: Locale = activeLocale
): string {
  return new Intl.NumberFormat(LANG_TAG[locale]).format(value)
}

/** 双语字段取值：英文缺失时回退中文 */
export function pick(
  zhText: string,
  enText: string | null | undefined,
  locale: Locale = activeLocale
): string {
  return locale === "en" && enText ? enText : zhText
}

function translate(locale: Locale): Translate {
  const table = MESSAGES[locale]
  return (key, ...params) => {
    const template = table[key] ?? zh[key] ?? key
    return template.replace(/\{(\d+)\}/g, (match, index: string) => {
      const value = params[Number(index)]
      return value === undefined ? match : String(value)
    })
  }
}

/** 非组件环境下的翻译（跟随当前语言）：接口兜底文案等场景使用 */
export function tx(key: MessageKey, ...params: (string | number)[]): string {
  return translate(activeLocale)(key, ...params)
}

/** 指定语言的翻译：需要取「另一种语言」的文案时使用（如 about 回退中文） */
export function message(
  locale: Locale,
  key: MessageKey,
  ...params: (string | number)[]
): string {
  return translate(locale)(key, ...params)
}

interface LocaleContextValue {
  locale: Locale
  /** 用户手选语言（写入存储） */
  setLocale: (locale: Locale) => void
  t: Translate
  pick: (zhText: string, enText?: string | null) => string
  formatNumber: (value: number) => string
}

const LocaleContext = createContext<LocaleContextValue | null>(null)

export function LocaleProvider({ children }: { children: ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(() => resolveInitialLocale())
  // 同步模块级快照，供非 React 代码（api.ts 的兜底文案）读取
  activeLocale = locale

  // 只同步 `<html lang>`：标题由各页面自己的 HTML 声明（工具页与说明页不同），
  // 语言又只能靠路径切换（整页跳转），运行时不需要再改写标题
  useEffect(() => {
    document.documentElement.lang = LANG_TAG[locale]
  }, [locale])

  const setLocale = useCallback((next: Locale) => {
    try {
      window.localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // 存储不可用时仍切换本次会话的语言
    }
    setLocaleState(next)
  }, [])

  const value = useMemo<LocaleContextValue>(
    () => ({
      locale,
      setLocale,
      t: translate(locale),
      pick: (zhText, enText) => pick(zhText, enText, locale),
      formatNumber: (value) => formatNumber(value, locale),
    }),
    [locale, setLocale]
  )

  return (
    <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>
  )
}

export function useLocale(): LocaleContextValue {
  const context = useContext(LocaleContext)
  if (!context) {
    throw new Error("useLocale 必须在 LocaleProvider 内使用")
  }
  return context
}

/** 只取翻译函数（多数组件只需要它） */
export function useT(): Translate {
  return useLocale().t
}
