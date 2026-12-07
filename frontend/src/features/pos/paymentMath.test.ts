import { describe, expect, it } from "vitest";
import { checkPayment, toPaymentsBody, type Tender } from "./paymentMath";

const t = (over: Partial<Tender>): Tender => ({ mode: "CASH", amount: "", reference: "", tendered: "", ...over });

describe("checkPayment (POS-05)", () => {
  it("accepts an exact single cash payment and works out the change", () => {
    const r = checkPayment("1299.00", [t({ amount: "1299", tendered: "1500" })]);
    expect(r.ok).toBe(true);
    expect(r.change).toBe("201.00");
    expect(r.remaining).toBe("0.00");
  });

  it("requires a split payment to add up to the bill to the paisa", () => {
    const short = checkPayment("1000.00", [t({ amount: "600" }), t({ mode: "UPI", amount: "399.99", reference: "UPI123" })]);
    expect(short.ok).toBe(false);
    expect(short.remaining).toBe("0.01");
    expect(short.errors[0]).toMatch(/still to collect/);

    const over = checkPayment("1000.00", [t({ amount: "600" }), t({ mode: "CARD", amount: "500", reference: "4242" })]);
    expect(over.ok).toBe(false);
    expect(over.errors[0]).toMatch(/more than the bill/);

    expect(checkPayment("1000.00", [t({ amount: "600" }), t({ mode: "UPI", amount: "400", reference: "U1" })]).ok).toBe(true);
  });

  it("needs a reference for UPI, card and credit note", () => {
    const r = checkPayment("500.00", [t({ mode: "UPI", amount: "500" })]);
    expect(r.ok).toBe(false);
    expect(r.errors.join()).toMatch(/transaction reference/);
    expect(checkPayment("500.00", [t({ mode: "CREDIT_NOTE", amount: "500" })]).errors.join()).toMatch(/credit note number/);
  });

  it("rejects cash received below the cash amount and bad numbers", () => {
    expect(checkPayment("500.00", [t({ amount: "500", tendered: "400" })]).errors.join()).toMatch(/less than/);
    expect(checkPayment("500.00", [t({ amount: "5x" })]).errors.join()).toMatch(/enter an amount/);
    expect(checkPayment("500.00", [t({ amount: "0" })]).errors.join()).toMatch(/more than zero/);
  });

  it("builds the API body with normalised amounts", () => {
    expect(toPaymentsBody([t({ amount: "1299", tendered: "1500" }), t({ mode: "UPI", amount: "1", reference: " ref " })])).toEqual([
      { mode: "CASH", amount: "1299.00", reference: null, tendered: "1500.00" },
      { mode: "UPI", amount: "1.00", reference: "ref", tendered: null },
    ]);
  });
});
