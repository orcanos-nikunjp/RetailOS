/**
 * Money arrives from the API as decimal strings ("1350.00"). Business maths happens on the server; the browser
 * only formats, and adds/compares amounts in integer paise so floats never decide a payment.
 */

export function toPaise(value: string | number): number {
  const text = typeof value === "number" ? value.toFixed(2) : value.trim();
  if (!/^-?\d+(\.\d{1,2})?$/.test(text)) throw new Error(`Not a money amount: ${value}`);
  const negative = text.startsWith("-");
  const [whole = "0", frac = ""] = text.replace("-", "").split(".");
  const paise = Number(whole) * 100 + Number((frac + "00").slice(0, 2));
  return negative ? -paise : paise;
}

export function fromPaise(paise: number): string {
  const sign = paise < 0 ? "-" : "";
  const abs = Math.abs(paise);
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

export function sumMoney(values: Array<string | number>): string {
  return fromPaise(values.reduce<number>((acc, v) => acc + toPaise(v), 0));
}

export function isMoney(value: string): boolean {
  return /^\d+(\.\d{1,2})?$/.test(value.trim());
}

/** Indian digit grouping: 123456.5 -> "₹1,23,456.50". */
export function formatINR(value: string | number, symbol = true): string {
  const [sign, digits] = (() => {
    const text = fromPaise(toPaise(value));
    return text.startsWith("-") ? ["-", text.slice(1)] : ["", text];
  })();
  const [whole = "0", frac = "00"] = digits.split(".");
  let grouped = whole;
  if (whole.length > 3) {
    const head = whole.slice(0, -3);
    const tail = whole.slice(-3);
    grouped = `${head.replace(/\B(?=(\d{2})+(?!\d))/g, ",")},${tail}`;
  }
  return `${sign}${symbol ? "₹" : ""}${grouped}.${frac}`;
}

export function formatQty(value: string): string {
  const n = Number(value);
  return Number.isInteger(n) ? String(n) : String(Number(n.toFixed(3)));
}
