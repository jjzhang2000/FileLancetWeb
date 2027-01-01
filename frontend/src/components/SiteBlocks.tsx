import { Fragment, type ReactNode } from "react";
import type { SiteBlock, SiteTableCell } from "@/content/site";
import { useLocale } from "@/i18n";
import type { Locale } from "@/i18n";
import { pageHref } from "@/lib/pages";

/**
 * 正文里的 `代码片段`（十六进制字节、字段名、标签号）按行内代码呈现，
 * 其余文字照常排版：格式介绍页的字段表靠它区分「值」与「说明」。
 */
function withCode(text: string): ReactNode[] {
  return text.split(/(`[^`]+`)/g).map((part, index) => {
    if (part.length > 2 && part.startsWith("`") && part.endsWith("`")) {
      return (
        <code
          key={index}
          className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em] text-foreground"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <Fragment key={index}>{part}</Fragment>;
  });
}

/** 字段表：表头 + 逐行，单元格内容与段落同一套行内代码规则；单元格可含站内链接 */
function Table({
  columns,
  rows,
  locale,
}: {
  columns: string[];
  rows: SiteTableCell[][];
  locale: Locale;
}) {
  return (
    <div className="mb-3 w-full overflow-x-auto">
      <table className="w-full border-collapse text-xs">
        <thead>
          <tr>
            {columns.map((column) => (
              <th
                key={column}
                scope="col"
                className="border-b border-border px-2 py-1 text-left font-semibold whitespace-nowrap text-foreground"
              >
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={rowIndex} className="align-top">
              {row.map((cell, cellIndex) => (
                <td
                  key={cellIndex}
                  className="border-b border-border/60 px-2 py-1 leading-relaxed text-muted-foreground"
                >
                  {typeof cell === "string" ? (
                    withCode(cell)
                  ) : (
                    <a
                      href={pageHref(locale, cell.page)}
                      className="text-primary underline underline-offset-2 hover:text-accent-foreground"
                    >
                      {withCode(cell.text)}
                    </a>
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * 正文块渲染：段落 / 列表 / 分类格式说明 / 问答 / 字段表 / 相关页面。
 * 工具页与常见问题页的正文、格式介绍页的正文共用这一份，样式与字号层级跟着页面卡片走。
 */
export function Blocks({ blocks }: { blocks: SiteBlock[] }) {
  const { locale } = useLocale();

  return (
    <>
      {blocks.map((block, index) => {
        if (block.type === "p") {
          return (
            <p key={index} className="mb-2 leading-relaxed text-muted-foreground">
              {withCode(block.text)}
            </p>
          );
        }
        if (block.type === "ul") {
          return (
            <ul
              key={index}
              className="mb-3 list-disc space-y-1 pl-5 text-muted-foreground"
            >
              {block.items.map((item) => (
                <li key={item} className="leading-relaxed">
                  {withCode(item)}
                </li>
              ))}
            </ul>
          );
        }
        if (block.type === "extern") {
          return (
            <ul key={index} className="mb-3 list-disc space-y-1 pl-5">
              {block.items.map(({ name, url, note }) => (
                <li key={url}>
                  <a
                    href={url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-primary underline underline-offset-2 hover:text-accent-foreground"
                  >
                    {name}
                  </a>
                  {", "}
                  <span className="text-muted-foreground">{note}</span>
                </li>
              ))}
            </ul>
          );
        }

        if (block.type === "qa") {
          return (
            <dl key={index} className="mb-3 space-y-2">
              {block.items.map(({ q, a, link }) => (
                <div key={q}>
                  <dt className="font-medium text-foreground">{q}</dt>
                  <dd className="text-muted-foreground leading-relaxed">
                    {a}
                    {link ? (
                      <>
                        {" "}
                        <a
                          href={pageHref(locale, link.page)}
                          className="text-primary underline underline-offset-2 hover:text-accent-foreground"
                        >
                          {link.label}
                        </a>
                      </>
                    ) : null}
                  </dd>
                </div>
              ))}
            </dl>
          );
        }
        if (block.type === "table") {
          return (
            <Table key={index} columns={block.columns} rows={block.rows} locale={locale} />
          );
        }
        if (block.type === "links") {
          return (
            <ul key={index} className="mb-3 space-y-1">
              {block.items.map(({ page, label }) => (
                <li key={page} className="leading-relaxed">
                  <a
                    href={pageHref(locale, page)}
                    className="text-primary underline underline-offset-2 hover:text-accent-foreground"
                  >
                    {label}
                  </a>
                </li>
              ))}
            </ul>
          );
        }
        return (
          <div key={index} className="mb-3 space-y-3">
            {block.groups.map((group) => (
              <div key={group.title}>
                <h4 className="mb-1 text-sm font-semibold">{group.title}</h4>
                <dl className="space-y-1">
                  {group.items.map(({ name, detail, page, linkLabel }) => (
                    <div key={name}>
                      <dt className="text-xs">
                        {page && !linkLabel ? (
                          // 有专属格式页的格式：格式名本身即入口（保持等宽，链接样式与站内一致）
                          <a
                            href={pageHref(locale, page)}
                            className="font-mono text-primary underline underline-offset-2 hover:text-accent-foreground"
                          >
                            {name}
                          </a>
                        ) : (
                          <span className="font-mono text-foreground">{name}</span>
                        )}
                      </dt>
                      <dd className="pl-3 leading-relaxed text-muted-foreground">
                        {detail}
                        {page && linkLabel ? (
                          <>
                            {" "}
                            <a
                              href={pageHref(locale, page)}
                              className="text-primary underline underline-offset-2 hover:text-accent-foreground"
                            >
                              {linkLabel}
                            </a>
                          </>
                        ) : null}
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
            ))}
          </div>
        );
      })}
    </>
  );
}
