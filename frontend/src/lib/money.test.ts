import { describe, expect, it } from "vitest";
import { formatINR, formatQty, fromPaise, isMoney, sumMoney, toPaise } from "./money";

describe("money helpers", () => {
  it("converts to and from paise without float drift", () => {
    expect(toPaise("0.10") + toPaise("0.20")).toBe(30);
    expect(fromPaise(30)).toBe("0.30");
    expect(sumMoney(["1299.00", "0.01", "-0.50"])).toBe("1298.51");
    expect(toPaise("-12.5")).toBe(-1250);
  });

  it("rejects things that are not money", () => {
    expect(() => toPaise("12.345")).toThrow();
    expect(() => toPaise("abc")).toThrow();
    expect(isMoney("10")).toBe(true);
    expect(isMoney("10.999")).toBe(false);
  });

  it("formats rupees with Indian digit grouping", () => {
    expect(formatINR("123456.5")).toBe("₹1,23,456.50");
    expect(formatINR("1800")).toBe("₹1,800.00");
    expect(formatINR("12345678.00", false)).toBe("1,23,45,678.00");
    expect(formatINR("-999.9")).toBe("-₹999.90");
  });

  it("shows quantities without needless decimals", () => {
    expect(formatQty("7.000")).toBe("7");
    expect(formatQty("0.250")).toBe("0.25");
  });
});
