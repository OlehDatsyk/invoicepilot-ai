import { describe, expect, it } from "vitest";
import { filenameFromDisposition } from "@/lib/api";
import { addDecimals, currencyDecimals, formatDate, formatMoney, moneyInputError, sameDecimal } from "@/lib/utils";
import { precheck } from "@/pages/Upload";

describe("formatMoney", () => {
  it("formats exact decimal strings without float rounding", () => {
    expect(formatMoney("1234567.89", "GBP")).toBe("£1,234,567.89");
    expect(formatMoney("0.10", "EUR")).toBe("€0.10");
    expect(formatMoney("99999999999999.99", "USD")).toBe("$99,999,999,999,999.99");
    expect(formatMoney("-12.5", "GBP")).toBe("-£12.50");
  });
  it("respects currency minor units", () => {
    expect(formatMoney("1100", "JPY")).toBe("¥1,100");
    expect(formatMoney("10.125", "KWD")).toBe("10.125 KWD");
    expect(currencyDecimals("BHD")).toBe(3);
  });
  it("handles missing values", () => {
    expect(formatMoney(null, "GBP")).toBe("—");
    expect(formatMoney("", "GBP")).toBe("—");
  });
});

describe("money input validation", () => {
  it("rejects too many decimals for the currency", () => {
    expect(moneyInputError("10.005", "GBP")).toMatch(/2 decimal/);
    expect(moneyInputError("10.5", "JPY")).toMatch(/no decimal/);
    expect(moneyInputError("10.125", "KWD")).toBeNull();
  });
  it("rejects malformed and negative input", () => {
    expect(moneyInputError("1,234.50", "GBP")).not.toBeNull();
    expect(moneyInputError("abc", "GBP")).not.toBeNull();
    expect(moneyInputError("-5", "GBP")).not.toBeNull();
    expect(moneyInputError("-5", "GBP", { allowNegative: true })).toBeNull();
    expect(moneyInputError("", "GBP")).toBeNull();
  });
});

describe("decimal arithmetic", () => {
  it("adds exactly", () => {
    expect(addDecimals("0.1", "0.2")).toBe("0.3");
    expect(addDecimals("100.00", "20.00")).toBe("120.00");
    expect(addDecimals("1", "-1.50")).toBe("-0.50");
    expect(addDecimals("x", "1")).toBeNull();
  });
  it("compares regardless of trailing zeros", () => {
    expect(sameDecimal("120.0", "120.00")).toBe(true);
    expect(sameDecimal("120.01", "120.00")).toBe(false);
  });
});

describe("dates", () => {
  it("formats calendar dates without shifting the day", () => {
    expect(formatDate("2026-01-01")).toMatch(/2026/);
    expect(formatDate("2026-01-01")).toMatch(/1/);
    expect(formatDate(null)).toBe("—");
  });
});

describe("downloads", () => {
  it("reads RFC 5987 and plain filenames", () => {
    expect(filenameFromDisposition(`attachment; filename="a.pdf"; filename*=UTF-8''%D0%A0%D0%B0%D1%85%D1%83%D0%BD%D0%BE%D0%BA.pdf`)).toBe("Рахунок.pdf");
    expect(filenameFromDisposition('attachment; filename="invoices.csv"')).toBe("invoices.csv");
    expect(filenameFromDisposition("")).toBeNull();
  });
});

describe("upload precheck", () => {
  const file = (name: string, size: number) => new File([new Uint8Array(size)], name);
  it("accepts supported types", () => {
    expect(precheck(file("a.PDF", 10))).toBeNull();
    expect(precheck(file("scan.jpeg", 10))).toBeNull();
  });
  it("rejects other types, empty and oversized files", () => {
    expect(precheck(file("a.exe", 10))).toMatch(/Only PDF/);
    expect(precheck(file("a.svg", 10))).toMatch(/Only PDF/);
    expect(precheck(file("a.pdf", 0))).toMatch(/empty/);
    expect(precheck(file("a.pdf", 11 * 1024 * 1024))).toMatch(/larger/);
  });
});
