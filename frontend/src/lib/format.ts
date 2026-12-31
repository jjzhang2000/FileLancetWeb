/** 地址列统一格式：8 位小写十六进制（Hex 视图与结构树共用） */
export function formatOffset(n: number): string {
  return `0x${n.toString(16).padStart(8, "0")}`;
}

/**
 * Hex 单页字节行数，同时决定预览框内容区高度（MainPage 的行高标尺按它标定）。
 * 放在这里而不是 HexViewer 里：HexViewer 已按需加载，标尺需要在首屏就能取到这个常量。
 */
export const HEX_ROWS_PER_PAGE = 16;

/** 结构树大小列：长度未知（0）用占位符，其余按 B / KB / MB 取一位小数 */
export function formatSize(n: number): string {
  if (n <= 0) return "—";
  if (n < 1024) return `${n}B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)}KB`;
  return `${(n / 1048576).toFixed(1)}MB`;
}
