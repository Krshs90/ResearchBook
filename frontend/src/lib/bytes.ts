import { fmtNum } from "../i18n";

export function fmtBytes(n: number): string {
  if (n <= 0) return "0 MB";
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  if (n >= 1024 ** 3) return `${fmtNum(n / 1024 ** 3, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} GB`;
  return `${fmtNum(n / (1024 * 1024), { minimumFractionDigits: 1, maximumFractionDigits: 1 })} MB`;
}
