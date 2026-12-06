import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

const ZERO_DECIMAL = new Set(["BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"]);
const THREE_DECIMAL = new Set(["BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"]);

export const CURRENCIES = [
  "GBP", "EUR", "USD", "UAH", "PLN", "CHF", "CAD", "AUD", "NZD", "SEK", "NOK", "DKK", "CZK", "HUF", "RON", "BGN", "TRY",
  "JPY", "CNY", "HKD", "SGD", "INR", "AED", "SAR", "QAR", "KWD", "BHD", "OMR", "JOD", "ILS", "ZAR", "BRL", "MXN", "KRW",
];

export function currencyDecimals(currency: string): number {
  const c = currency.toUpperCase();
  if (ZERO_DECIMAL.has(c)) return 0;
  if (THREE_DECIMAL.has(c)) return 3;
  return 2;
}

/**
 * Format an exact decimal string from the API ("1234.50") for display, without converting the value to a
 * binary float first: the integer and fraction parts are grouped as strings, so large amounts and cents
 * are never rounded.
 */
export function formatMoney(amount: string | null | undefined, currency: string, opts: { sign?: boolean } = {}): string {
  if (amount === null || amount === undefined || amount === "") return "—";
  const match = /^(-)?(\d+)(?:\.(\d+))?$/.exec(amount.trim());
  if (!match) return `${amount} ${currency}`;
  const [, neg, int, frac = ""] = match;
  const decimals = currencyDecimals(currency);
  const fraction = decimals ? "." + frac.padEnd(decimals, "0").slice(0, Math.max(decimals, frac.length)) : frac ? "." + frac : "";
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const symbol = currencySymbol(currency);
  const sign = neg ? "-" : opts.sign ? "+" : "";
  return symbol ? `${sign}${symbol}${grouped}${fraction}` : `${sign}${grouped}${fraction} ${currency}`;
}

export function currencySymbol(currency: string): string | null {
  return ({ GBP: "£", EUR: "€", USD: "$", UAH: "₴", JPY: "¥", INR: "₹" } as Record<string, string>)[currency.toUpperCase()] ?? null;
}

/** Compact axis labels for charts (charts may use floats - they are visual only). */
export function formatCompactMoney(value: number, currency: string): string {
  const n = new Intl.NumberFormat("en-GB", { notation: "compact", maximumFractionDigits: 1 }).format(value);
  const symbol = currencySymbol(currency);
  return symbol ? `${symbol}${n}` : `${n} ${currency}`;
}

/** Validate a money input against the currency's minor unit. Returns an error message or null. */
export function moneyInputError(value: string, currency: string, { allowNegative = false } = {}): string | null {
  const v = value.trim();
  if (!v) return null;
  if (!/^-?\d+(\.\d+)?$/.test(v)) return "Use digits with a dot for decimals, e.g. 1234.50";
  if (!allowNegative && v.startsWith("-")) return "Must be zero or more";
  const decimals = (v.split(".")[1] ?? "").length;
  const allowed = currencyDecimals(currency);
  if (decimals > allowed) return allowed === 0 ? `${currency} has no decimal places` : `${currency} allows ${allowed} decimal places`;
  if (v.replace(/[-.]/g, "").length > 18) return "Amount is too large";
  return null;
}

/** Exact addition of decimal strings (used for the "subtotal + tax" hint without float error). */
export function addDecimals(a: string, b: string): string | null {
  const re = /^-?\d+(\.\d+)?$/;
  if (!re.test(a) || !re.test(b)) return null;
  const scale = Math.max((a.split(".")[1] ?? "").length, (b.split(".")[1] ?? "").length);
  const toInt = (s: string) => {
    const [i, f = ""] = s.replace("-", "").split(".");
    const v = BigInt(i + f.padEnd(scale, "0"));
    return s.startsWith("-") ? -v : v;
  };
  const sum = toInt(a) + toInt(b);
  const neg = sum < 0n;
  const digits = (neg ? -sum : sum).toString().padStart(scale + 1, "0");
  const out = scale ? `${digits.slice(0, -scale)}.${digits.slice(-scale)}` : digits;
  return neg ? `-${out}` : out;
}

export function sameDecimal(a: string | null | undefined, b: string | null | undefined): boolean {
  if (!a || !b) return false;
  const diff = addDecimals(a, b.startsWith("-") ? b.slice(1) : `-${b}`);
  return diff !== null && /^-?0*(\.0*)?$/.test(diff);
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  // Plain dates (YYYY-MM-DD) are calendar dates: format them without a time-zone shift.
  if (/^\d{4}-\d{2}-\d{2}$/.test(iso)) {
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(undefined, { dateStyle: "medium", timeZone: "UTC" });
  }
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function formatMonth(ym: string): string {
  const [y, m] = ym.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString(undefined, { month: "short", year: "2-digit", timeZone: "UTC" });
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "—";
  const seconds = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  const steps: [number, Intl.RelativeTimeFormatUnit][] = [
    [60, "second"],
    [3600, "minute"],
    [86400, "hour"],
    [604800, "day"],
    [2629800, "week"],
    [31557600, "month"],
  ];
  let unit: Intl.RelativeTimeFormatUnit = "year";
  let divisor = 31557600;
  let previous = 1;
  for (const [limit, name] of steps) {
    if (Math.abs(seconds) < limit) {
      unit = name;
      divisor = previous;
      break;
    }
    previous = limit;
  }
  return rtf.format(-Math.round(seconds / divisor), unit);
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function pluralize(n: number, word: string, plural = `${word}s`): string {
  return `${new Intl.NumberFormat().format(n)} ${n === 1 ? word : plural}`;
}

export function humanize(key: string): string {
  return key.replace(/[_.]/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export function todayISO(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
