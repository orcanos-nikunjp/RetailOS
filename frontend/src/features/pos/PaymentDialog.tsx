import { useMemo, useRef, useState } from "react";
import { ApiError, api, newIdempotencyKey } from "@/api-client/client";
import type { Invoice, PayOut } from "@/api-client/types";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Input, Select } from "@/components/ui/Field";
import { formatINR } from "@/lib/money";
import { checkPayment, toPaymentsBody, type Mode, type Tender } from "./paymentMath";

const MODES: Array<{ value: Mode; label: string }> = [
  { value: "CASH", label: "Cash" },
  { value: "UPI", label: "UPI" },
  { value: "CARD", label: "Card" },
  { value: "STORE_CREDIT", label: "Store credit" },
  { value: "CREDIT_NOTE", label: "Credit note" },
];

const blank = (mode: Mode, amount: string): Tender => ({ mode, amount, reference: "", tendered: "" });

export function PaymentDialog({
  invoice,
  open,
  onOpenChange,
  onPaid,
}: {
  invoice: Invoice;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onPaid: (result: PayOut) => void;
}) {
  const [tenders, setTenders] = useState<Tender[]>([blank("CASH", invoice.grandTotal)]);
  const [sendWhatsapp, setSendWhatsapp] = useState(Boolean(invoice.customerId));
  const [print, setPrint] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  // One key per pay action: a retry after a dropped connection cannot charge twice (POS-05, NFR idempotency).
  const key = useRef(newIdempotencyKey());

  const check = useMemo(() => checkPayment(invoice.grandTotal, tenders), [invoice.grandTotal, tenders]);
  const update = (i: number, patch: Partial<Tender>) =>
    setTenders((ts) => ts.map((t, j) => (j === i ? { ...t, ...patch } : t)));

  const submit = async () => {
    setTouched(true);
    if (!check.ok) return;
    setSubmitting(true);
    setServerError(null);
    try {
      const result = await api.post<PayOut>(
        `/invoices/${invoice.id}:pay`,
        { payments: toPaymentsBody(tenders), print, paper: "80mm", sendWhatsapp },
        { idempotencyKey: key.current },
      );
      onPaid(result);
    } catch (e) {
      setServerError(
        e instanceof ApiError && e.code === "OFFLINE"
          ? "Connection lost. Press Confirm again — the bill will not be charged twice."
          : e instanceof Error
            ? e.message
            : "Payment failed",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={`Payment — ${formatINR(invoice.grandTotal)}`} wide>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        {tenders.map((t, i) => (
          <fieldset key={i} className="grid gap-2 rounded-lg border p-3 sm:grid-cols-4">
            <legend className="px-1 text-sm text-slate-600">Payment {i + 1}</legend>
            <label className="text-sm">
              Mode
              <Select value={t.mode} onChange={(e) => update(i, { mode: e.target.value as Mode })} aria-label={`Payment ${i + 1} mode`}>
                {MODES.map((m) => (
                  <option key={m.value} value={m.value}>
                    {m.label}
                  </option>
                ))}
              </Select>
            </label>
            <label className="text-sm">
              Amount
              <Input
                inputMode="decimal"
                value={t.amount}
                onChange={(e) => update(i, { amount: e.target.value })}
                aria-label={`Payment ${i + 1} amount`}
              />
            </label>
            {t.mode === "CASH" ? (
              <label className="text-sm">
                Cash received
                <Input
                  inputMode="decimal"
                  value={t.tendered}
                  onChange={(e) => update(i, { tendered: e.target.value })}
                  aria-label="Cash received"
                  placeholder="optional"
                />
              </label>
            ) : t.mode !== "STORE_CREDIT" ? (
              <label className="text-sm">
                {t.mode === "CREDIT_NOTE" ? "Credit note no." : "Reference"}
                <Input value={t.reference} onChange={(e) => update(i, { reference: e.target.value })} aria-label={`Payment ${i + 1} reference`} />
              </label>
            ) : (
              <span />
            )}
            <div className="flex items-end">
              {tenders.length > 1 ? (
                <Button variant="ghost" size="sm" onClick={() => setTenders((ts) => ts.filter((_, j) => j !== i))}>
                  Remove
                </Button>
              ) : null}
            </div>
          </fieldset>
        ))}
        <Button
          variant="secondary"
          size="sm"
          onClick={() => setTenders((ts) => [...ts, blank("UPI", Number(check.remaining) > 0 ? check.remaining : "")])}
        >
          + Split payment
        </Button>

        <div className="flex flex-wrap gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={print} onChange={(e) => setPrint(e.target.checked)} /> Print receipt
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={sendWhatsapp}
              disabled={!invoice.customerId}
              onChange={(e) => setSendWhatsapp(e.target.checked)}
            />
            Send invoice on WhatsApp {invoice.customerId ? "" : "(add a customer first)"}
          </label>
        </div>

        <div className="rounded-lg bg-slate-50 p-3 text-sm" aria-live="polite">
          <div className="flex justify-between">
            <span>Still to collect</span>
            <span className="tabular-nums">{formatINR(check.remaining)}</span>
          </div>
          {check.change !== "0.00" ? (
            <div className="flex justify-between text-lg font-semibold text-green-700">
              <span>Change to return</span>
              <span className="tabular-nums" data-testid="change">
                {formatINR(check.change)}
              </span>
            </div>
          ) : null}
        </div>

        {touched && check.errors.length ? (
          <ul role="alert" className="list-disc pl-5 text-sm text-red-600">
            {check.errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        ) : null}
        {serverError ? (
          <p role="alert" className="text-sm text-red-600">
            {serverError}
          </p>
        ) : null}

        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Back to bill
          </Button>
          <Button type="submit" size="lg" loading={submitting}>
            Confirm payment
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
