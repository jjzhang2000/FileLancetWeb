/** 地址列统一格式：8 位小写十六进制（Hex 视图与结构树共用） */
export function formatOffset(n: number): string {
  return `0x${n.toString(16).padStart(8, "0")}`;
}

/** 结构树大小列：长度未知（0）用占位符，其余按 B / KB / MB 取一位小数 */
export function formatSize(n: number): string {
  if (n <= 0) return "—";
  if (n < 1024) return `${n}B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)}KB`;
  return `${(n / 1048576).toFixed(1)}MB`;
}
