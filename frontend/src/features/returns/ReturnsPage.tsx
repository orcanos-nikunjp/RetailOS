import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api, newIdempotencyKey } from "@/api-client/client";
import type { CreditNote, Invoice, InvoiceSummary, Page } from "@/api-client/types";
import { variantLabel } from "@/components/ItemSearch";
import { Button } from "@/components/ui/Button";
import { Card, PageHeader } from "@/components/ui/Card";
import { Input, Select } from "@/components/ui/Field";
import { formatINR, formatQty } from "@/lib/money";

/** Returns and exchanges against the original bill (POS-08). */
export function ReturnsPage() {
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [qty, setQty] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const [mode, setMode] = useState("CREDIT_NOTE");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<CreditNote | null>(null);
  const [busy, setBusy] = useState(false);
  const key = useRef(newIdempotencyKey());

  const results = useQuery({
    queryKey: ["invoices", "PAID", search],
    queryFn: () => api.get<Page<InvoiceSummary>>("/invoices", { status: "PAID", q: search, limit: 20 }),
    enabled: search.length > 0,
  });

  const open = async (id: string) => {
    setInvoice(await api.get<Invoice>(`/invoices/${id}`));
    setQty({});
    setDone(null);
    key.current = newIdempotencyKey();
  };

  const submit = async () => {
    if (!invoice) return;
    setError(null);
    const lines = Object.entries(qty)
      .filter(([, v]) => Number(v) > 0)
      .map(([invoiceLineId, v]) => ({ invoiceLineId, qty: v }));
    if (!lines.length) return setError("Enter the quantity being returned for at least one item");
    if (!reason.trim()) return setError("Enter the reason for the return");
    setBusy(true);
    try {
      setDone(await api.post<CreditNote>("/credit-notes", { invoiceId: invoice.id, lines, reason, refundMode: mode, print: true }, { idempotencyKey: key.current }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Return failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader title="Returns" />
      <form
        className="flex max-w-lg gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          setSearch(q.trim());
        }}
      >
        <Input aria-label="Invoice number or customer" placeholder="Invoice number or customer mobile" value={q} onChange={(e) => setQ(e.target.value)} />
        <Button type="submit">Find bill</Button>
      </form>
      {results.data && !invoice ? (
        <Card>
          {results.data.items.length ? (
            <ul className="divide-y">
              {results.data.items.map((r) => (
                <li key={r.id}>
                  <button className="flex w-full justify-between px-2 py-2 hover:bg-slate-50" onClick={() => void open(r.id)}>
                    <span>
                      {r.number} · {r.customerName ?? "Walk-in"}
                    </span>
                    <span>{formatINR(r.grandTotal)}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-slate-500">No paid bill matches.</p>
          )}
        </Card>
      ) : null}
      {done ? (
        <Card title="Credit note created">
          <p className="text-xl font-semibold">{done.number}</p>
          <p>
            {formatINR(done.total)} — refund by {done.refundMode.replace("_", " ").toLowerCase()}
          </p>
          <Button className="mt-3" onClick={() => setInvoice(null)}>
            New return
          </Button>
        </Card>
      ) : invoice ? (
        <Card title={`Bill ${invoice.number}`} actions={<Button variant="ghost" onClick={() => setInvoice(null)}>Back</Button>}>
          <table className="min-w-full text-sm">
            <thead className="text-left text-slate-600">
              <tr>
                <th>Item</th>
                <th>Sold</th>
                <th>Already returned</th>
                <th>Return qty</th>
                <th className="text-right">Line total</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {invoice.lines.map((l) => {
                const max = Number(l.qty) - Number(l.returnedQty);
                return (
                  <tr key={l.id}>
                    <td className="py-2">
                      {l.name} <span className="text-slate-500">{variantLabel(l.variantAttributes)}</span>
                    </td>
                    <td>{formatQty(l.qty)}</td>
                    <td>{formatQty(l.returnedQty)}</td>
                    <td>
                      <Input
                        aria-label={`Return quantity for ${l.name}`}
                        className="w-20 py-1"
                        inputMode="decimal"
                        disabled={max <= 0}
                        value={qty[l.id] ?? ""}
                        onChange={(e) => setQty({ ...qty, [l.id]: e.target.value })}
                      />
                    </td>
                    <td className="text-right tabular-nums">{formatINR(l.lineTotal)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            <label className="text-sm">
              Reason
              <Input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Size does not fit" />
            </label>
            <label className="text-sm">
              Refund as
              <Select value={mode} onChange={(e) => setMode(e.target.value)}>
                <option value="CREDIT_NOTE">Credit note (exchange)</option>
                <option value="STORE_CREDIT">Store credit</option>
                <option value="ORIGINAL">Original payment mode</option>
                <option value="CASH">Cash</option>
                <option value="UPI">UPI</option>
                <option value="CARD">Card</option>
              </Select>
            </label>
          </div>
          {error ? <p role="alert" className="mt-2 text-red-600">{error}</p> : null}
          <Button className="mt-4" loading={busy} onClick={() => void submit()}>
            Create credit note
          </Button>
        </Card>
      ) : null}
    </div>
  );
}
