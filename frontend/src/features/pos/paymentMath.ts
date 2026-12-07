import { fromPaise, toPaise } from "@/lib/money";

export type Mode = "CASH" | "UPI" | "CARD" | "STORE_CREDIT" | "CREDIT_NOTE";

export interface Tender {
  mode: Mode;
  amount: string;
  reference: string;
  /** Cash handed over by the customer, only for CASH. */
  tendered: string;
}

export interface PaymentCheck {
  ok: boolean;
  /** Amount still to collect, in rupees (negative when over-collected). */
  remaining: string;
  change: string;
  errors: string[];
}

const NEEDS_REFERENCE: Mode[] = ["UPI", "CARD", "CREDIT_NOTE"];

/**
 * Pure check for the payment dialog (POS-05): the split must equal the bill exactly (to the paisa),
 * card / UPI / credit-note payments need a reference, and cash tendered must cover the cash part.
 */
export function checkPayment(total: string, tenders: Tender[]): PaymentCheck {
  const errors: string[] = [];
  const totalP = toPaise(total);
  let paidP = 0;
  let changeP = 0;
  tenders.forEach((t, i) => {
    const label = tenders.length > 1 ? `Payment ${i + 1} (${t.mode})` : t.mode;
    let amountP: number;
    try {
      amountP = toPaise(t.amount || "0");
    } catch {
      errors.push(`${label}: enter an amount like 250 or 250.50`);
      return;
    }
    if (amountP <= 0) errors.push(`${label}: amount must be more than zero`);
    paidP += amountP;
    if (NEEDS_REFERENCE.includes(t.mode) && !t.reference.trim()) {
      errors.push(`${label}: enter the ${t.mode === "CREDIT_NOTE" ? "credit note number" : "transaction reference"}`);
    }
    if (t.mode === "CASH" && t.tendered.trim()) {
      let tenderedP: number;
      try {
        tenderedP = toPaise(t.tendered);
      } catch {
        errors.push(`${label}: cash received must be a number`);
        return;
      }
      if (tenderedP < amountP) errors.push(`${label}: cash received is less than the cash amount`);
      else changeP += tenderedP - amountP;
    }
  });
  const remainingP = totalP - paidP;
  if (errors.length === 0 && remainingP !== 0) {
    errors.push(
      remainingP > 0
        ? `₹${fromPaise(remainingP)} still to collect — add another payment or change an amount`
        : `Payments are ₹${fromPaise(-remainingP)} more than the bill — reduce an amount`,
    );
  }
  return { ok: errors.length === 0, remaining: fromPaise(remainingP), change: fromPaise(changeP), errors };
}

/** Body for POST /invoices/{id}:pay. */
export function toPaymentsBody(tenders: Tender[]) {
  return tenders.map((t) => ({
    mode: t.mode,
    amount: fromPaise(toPaise(t.amount)),
    reference: t.reference.trim() || null,
    tendered: t.mode === "CASH" && t.tendered.trim() ? fromPaise(toPaise(t.tendered)) : null,
  }));
}
