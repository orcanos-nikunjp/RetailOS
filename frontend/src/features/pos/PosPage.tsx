import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api, openDocument } from "@/api-client/client";
import type { CustomerSummary, Invoice, InvoiceLine, InvoiceSummary, Page, PayOut } from "@/api-client/types";
import { ItemSearch, useDebounced, variantLabel } from "@/components/ItemSearch";
import { Button } from "@/components/ui/Button";
import { Badge, Card, PageHeader } from "@/components/ui/Card";
import { Confirm, Dialog } from "@/components/ui/Dialog";
import { Input, Select } from "@/components/ui/Field";
import { useT } from "@/i18n/i18n";
import { formatINR, formatQty, isMoney } from "@/lib/money";
import { scanError, scanOk } from "@/lib/scanFeedback";
import { PaymentDialog } from "./PaymentDialog";

const STORAGE_KEY = "retailos.pos.invoiceId";

function message(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.code === "ITEM_NOT_FOUND") return "No item has that barcode. Check the code or search by name (F2).";
    return e.message;
  }
  return "Something went wrong";
}

/** Billing screen (POS-01..POS-10). Keyboard: F2 search, F4 customer, F8 bill discount, F9 hold, F12 pay. */
export function PosPage() {
  const t = useT();
  const qc = useQueryClient();
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [code, setCode] = useState("");
  const [flash, setFlash] = useState<"ok" | "err" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<null | "search" | "customer" | "discount" | "pay" | "discard" | "held">(null);
  const [paid, setPaid] = useState<PayOut | null>(null);
  const scanRef = useRef<HTMLInputElement>(null);
  // The bill as of the last server answer, readable from queued scans that started before the re-render.
  const current = useRef<Invoice | null>(null);
  // Scans are processed one at a time in the order they were read, however fast the scanner is.
  const scanChain = useRef<Promise<void>>(Promise.resolve());

  const remember = useCallback((inv: Invoice | null) => {
    current.current = inv;
    setInvoice(inv);
    if (inv && inv.status === "DRAFT") localStorage.setItem(STORAGE_KEY, inv.id);
    else localStorage.removeItem(STORAGE_KEY);
  }, []);

  // Pick up the bill in progress after a page reload.
  useEffect(() => {
    const id = localStorage.getItem(STORAGE_KEY);
    if (!id) return;
    api
      .get<Invoice>(`/invoices/${id}`)
      .then((inv) => remember(inv.status === "DRAFT" ? inv : null))
      .catch(() => remember(null));
  }, [remember]);

  const ensureDraft = async (): Promise<Invoice> => {
    const inv = current.current;
    if (inv && inv.status === "DRAFT") return inv;
    const draft = await api.post<Invoice>("/invoices", {});
    remember(draft);
    return draft;
  };

  const run = async (fn: () => Promise<Invoice | void>) => {
    setBusy(true);
    setError(null);
    try {
      const inv = await fn();
      if (inv) remember(inv);
      return true;
    } catch (e) {
      setError(message(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const addItem = async (body: { barcode?: string; variantId?: string }) => {
    const ok = await run(async () => {
      const draft = await ensureDraft();
      return api.post<Invoice>(`/invoices/${draft.id}/lines`, { ...body, qty: "1" });
    });
    setFlash(ok ? "ok" : "err");
    if (ok) scanOk();
    else scanError();
    setTimeout(() => setFlash(null), 400);
    scanRef.current?.focus();
  };

  const onScan = (e: React.FormEvent) => {
    e.preventDefault();
    const value = code.trim();
    if (!value) return;
    setCode("");
    scanChain.current = scanChain.current.then(() => addItem({ barcode: value }));
  };

  const patchLine = (line: InvoiceLine, body: Record<string, unknown>) =>
    run(() => api.patch<Invoice>(`/invoices/${invoice!.id}/lines/${line.id}`, body));

  const startNew = () => {
    setPaid(null);
    remember(null);
    setTimeout(() => scanRef.current?.focus(), 0);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const map: Record<string, () => void> = {
        F2: () => setDialog("search"),
        F4: () => setDialog("customer"),
        F8: () => invoice?.lines.length && setDialog("discount"),
        F9: () => invoice?.lines.length && void run(() => api.post<Invoice>(`/invoices/${invoice.id}:hold`)).then((ok) => ok && remember(null)),
        F12: () => invoice?.lines.length && setDialog("pay"),
      };
      const action = map[e.key];
      // Bill-changing shortcuts wait for the running request, so a late answer can't undo what they open.
      const changesBill = e.key === "F8" || e.key === "F9" || e.key === "F12";
      if (action && !paid && !(busy && changesBill)) {
        e.preventDefault();
        action();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (paid) return <PaidView result={paid} onNext={startNew} />;

  const lines = invoice?.lines ?? [];
  return (
    <div>
      <PageHeader
        title={t("nav.pos")}
        actions={
          <>
            <Button variant="secondary" onClick={() => setDialog("held")}>
              Held bills
            </Button>
            {invoice ? (
              <Button variant="ghost" onClick={() => setDialog("discard")}>
                Discard bill
              </Button>
            ) : null}
          </>
        }
      />
      <div className="grid gap-4 xl:grid-cols-[1fr_22rem]">
        <div className="space-y-4">
          <form onSubmit={onScan} className="flex gap-2">
            <Input
              ref={scanRef}
              autoFocus
              aria-label={t("pos.scan")}
              placeholder={t("pos.scan")}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              className={clsx("text-lg", flash === "ok" && "flash-ok", flash === "err" && "flash-err")}
            />
            {/* Never disabled: a disabled submit button would make the browser drop scans that end in Enter. */}
            <Button type="submit">Add</Button>
            <Button variant="secondary" onClick={() => setDialog("search")}>
              Search (F2)
            </Button>
          </form>
          {error ? (
            <p role="alert" className="rounded-lg bg-red-50 p-2 text-red-700">
              {error}
            </p>
          ) : null}

          <Card>
            {lines.length === 0 ? (
              <p className="p-6 text-center text-slate-500">{t("pos.empty")}</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-sm">
                  <thead className="text-left text-slate-600">
                    <tr>
                      <th className="py-1">Item</th>
                      <th className="w-24">Qty</th>
                      <th className="text-right">Price</th>
                      <th className="text-right">Discount</th>
                      <th className="text-right">Total</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {lines.map((l) => (
                      <LineRow key={`${l.id}:${l.qty}`} line={l} onPatch={(b) => void patchLine(l, b)} onRemove={() => void run(() => api.del<Invoice>(`/invoices/${invoice!.id}/lines/${l.id}`))} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>

        <aside className="space-y-4">
          <Card title="Customer" actions={<Button size="sm" variant="secondary" onClick={() => setDialog("customer")}>{invoice?.customerId ? "Change" : "Add"} (F4)</Button>}>
            {invoice?.customerName ? (
              <div className="flex items-center justify-between">
                <span className="font-medium">{invoice.customerName}</span>
                <Button size="sm" variant="ghost" onClick={() => void run(() => api.put<Invoice>(`/invoices/${invoice.id}/customer`, { customerId: null }))}>
                  Remove
                </Button>
              </div>
            ) : (
              <p className="text-sm text-slate-500">Walk-in customer</p>
            )}
          </Card>
          <Totals invoice={invoice} />
          <div className="grid grid-cols-2 gap-2">
            <Button variant="secondary" disabled={!lines.length} onClick={() => setDialog("discount")}>
              Discount (F8)
            </Button>
            <Button
              variant="secondary"
              disabled={!lines.length}
              onClick={() => void run(() => api.post<Invoice>(`/invoices/${invoice!.id}:hold`)).then((ok) => ok && remember(null))}
            >
              {t("pos.hold")}
            </Button>
            <Button size="lg" className="col-span-2" disabled={!lines.length || busy} onClick={() => setDialog("pay")}>
              {t("pos.pay")} {invoice ? formatINR(invoice.grandTotal) : ""}
            </Button>
          </div>
        </aside>
      </div>

      <Dialog open={dialog === "search"} onOpenChange={(o) => setDialog(o ? "search" : null)} title="Find an item" wide>
        <ItemSearch
          autoFocus
          onPick={(item) => {
            setDialog(null);
            void addItem({ variantId: item.variant.id });
          }}
        />
      </Dialog>
      <Dialog open={dialog === "customer"} onOpenChange={(o) => setDialog(o ? "customer" : null)} title="Customer" wide>
        <CustomerPicker
          onPick={async (c) => {
            setDialog(null);
            await run(async () => {
              const draft = await ensureDraft();
              return api.put<Invoice>(`/invoices/${draft.id}/customer`, { customerId: c.id });
            });
          }}
        />
      </Dialog>
      {invoice ? (
        <Dialog open={dialog === "discount"} onOpenChange={(o) => setDialog(o ? "discount" : null)} title="Bill discount and coupons">
          <BillDiscountForm
            invoice={invoice}
            onSubmit={async (body) => {
              const ok = await run(() => api.post<Invoice>(`/invoices/${invoice.id}/discounts`, body));
              if (ok) setDialog((d) => (d === "discount" ? null : d));
            }}
          />
        </Dialog>
      ) : null}
      {invoice && dialog === "pay" ? (
        <PaymentDialog
          invoice={invoice}
          open
          onOpenChange={(o) => setDialog(o ? "pay" : null)}
          onPaid={(r) => {
            setDialog(null);
            localStorage.removeItem(STORAGE_KEY);
            setPaid(r);
            void qc.invalidateQueries({ queryKey: ["dashboard"] });
          }}
        />
      ) : null}
      <Confirm
        open={dialog === "discard"}
        onOpenChange={(o) => setDialog(o ? "discard" : null)}
        title="Discard this bill?"
        message="All items on this bill will be removed. This cannot be undone."
        confirmLabel="Discard"
        danger
        onConfirm={() => void run(() => api.post(`/invoices/${invoice!.id}:discard`).then(() => remember(null)))}
      />
      <Dialog open={dialog === "held"} onOpenChange={(o) => setDialog(o ? "held" : null)} title="Held bills">
        <HeldBills
          onResume={async (id) => {
            setDialog(null);
            await run(() => api.post<Invoice>(`/invoices/${id}:resume`));
          }}
        />
      </Dialog>
    </div>
  );
}

function LineRow({ line, onPatch, onRemove }: { line: InvoiceLine; onPatch: (b: Record<string, unknown>) => void; onRemove: () => void }) {
  const [qty, setQty] = useState(formatQty(line.qty));
  const [discountOpen, setDiscountOpen] = useState(false);
  const discount = (Number(line.lineDiscount) + Number(line.offerDiscount)).toFixed(2);
  return (
    <tr className={line.isGift ? "bg-green-50" : undefined}>
      <td className="py-2">
        <div className="font-medium">{line.name}</div>
        <div className="text-xs text-slate-500">
          {line.itemCode} {variantLabel(line.variantAttributes)}
        </div>
        {line.offerNames.map((n) => (
          <Badge key={n} tone="green">
            {n}
          </Badge>
        ))}
      </td>
      <td>
        <Input
          aria-label={`Quantity of ${line.name}`}
          inputMode="decimal"
          className="w-20 py-1"
          value={qty}
          disabled={line.isGift}
          onChange={(e) => setQty(e.target.value)}
          onBlur={() => qty !== formatQty(line.qty) && onPatch({ qty })}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        />
      </td>
      <td className="text-right tabular-nums">{formatINR(line.unitPrice)}</td>
      <td className="text-right tabular-nums">
        <button className="underline decoration-dotted" onClick={() => setDiscountOpen(true)} disabled={line.isGift}>
          {discount === "0.00" ? "Add" : `−${formatINR(discount)}`}
        </button>
      </td>
      <td className="text-right font-medium tabular-nums">{formatINR(line.lineTotal)}</td>
      <td className="text-right">
        <Button size="sm" variant="ghost" aria-label={`Remove ${line.name}`} onClick={onRemove}>
          ✕
        </Button>
      </td>
      <Dialog open={discountOpen} onOpenChange={setDiscountOpen} title={`Discount on ${line.name}`}>
        <DiscountForm
          onSubmit={(d) => {
            setDiscountOpen(false);
            onPatch({ discount: d });
          }}
        />
      </Dialog>
    </tr>
  );
}

function DiscountForm({ onSubmit }: { onSubmit: (d: { kind: "PERCENT" | "AMOUNT"; value: string }) => void }) {
  const [kind, setKind] = useState<"PERCENT" | "AMOUNT">("PERCENT");
  const [value, setValue] = useState("");
  const invalid = value !== "" && !isMoney(value);
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (isMoney(value)) onSubmit({ kind, value });
      }}
    >
      <div className="flex gap-2">
        <Select aria-label="Discount type" value={kind} onChange={(e) => setKind(e.target.value as "PERCENT" | "AMOUNT")} className="w-32">
          <option value="PERCENT">%</option>
          <option value="AMOUNT">₹</option>
        </Select>
        <Input autoFocus aria-label="Discount value" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} aria-invalid={invalid} />
      </div>
      {invalid ? <p className="text-sm text-red-600">Enter a number like 10 or 50.00</p> : null}
      <p className="text-xs text-slate-500">Above your discount limit, a manager PIN will be asked for.</p>
      <Button type="submit">Apply</Button>
    </form>
  );
}

function BillDiscountForm({ invoice, onSubmit }: { invoice: Invoice; onSubmit: (b: Record<string, unknown>) => void }) {
  const [kind, setKind] = useState<"PERCENT" | "AMOUNT">((invoice.billDiscount?.kind as "PERCENT" | "AMOUNT") ?? "PERCENT");
  const [value, setValue] = useState(String(invoice.billDiscount?.value ?? ""));
  const [coupons, setCoupons] = useState(invoice.couponCodes.join(", "));
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({
          kind: value ? kind : null,
          value: value || null,
          couponCodes: coupons
            .split(/[,\s]+/)
            .map((c) => c.trim().toUpperCase())
            .filter(Boolean),
        });
      }}
    >
      <div className="flex gap-2">
        <Select aria-label="Bill discount type" value={kind} onChange={(e) => setKind(e.target.value as "PERCENT" | "AMOUNT")} className="w-32">
          <option value="PERCENT">%</option>
          <option value="AMOUNT">₹</option>
        </Select>
        <Input aria-label="Bill discount value" inputMode="decimal" placeholder="No bill discount" value={value} onChange={(e) => setValue(e.target.value)} />
      </div>
      <label className="block text-sm">
        Coupon codes
        <Input value={coupons} onChange={(e) => setCoupons(e.target.value)} placeholder="e.g. DIWALI10" />
      </label>
      <Button type="submit">Apply</Button>
    </form>
  );
}

function Totals({ invoice }: { invoice: Invoice | null }) {
  if (!invoice) return null;
  const row = (label: string, value: string, negative = false) =>
    value !== "0.00" ? (
      <div className="flex justify-between">
        <span>{label}</span>
        <span className="tabular-nums">{negative ? `−${formatINR(value)}` : formatINR(value)}</span>
      </div>
    ) : null;
  return (
    <Card title="Bill">
      <div className="space-y-1 text-sm">
        {row("Subtotal", invoice.subtotal)}
        {row("Item discounts", invoice.lineDiscountTotal, true)}
        {row("Offers", invoice.offerDiscountTotal, true)}
        {row("Bill discount", invoice.billDiscountTotal, true)}
        {row("Taxable value", invoice.taxableTotal)}
        {row("GST", invoice.taxTotal)}
        {row("Round off", invoice.roundOff)}
        <div className="flex justify-between border-t pt-2 text-2xl font-semibold">
          <span>Total</span>
          <span className="tabular-nums" data-testid="grand-total">
            {formatINR(invoice.grandTotal)}
          </span>
        </div>
        {invoice.offersApplied.map((o, i) => (
          <div key={i} className="text-xs text-green-700">
            {String(o.name)}: −{formatINR(String(o.amount))}
          </div>
        ))}
      </div>
    </Card>
  );
}

export function CustomerPicker({ onPick }: { onPick: (c: { id: string; name: string }) => void }) {
  const [q, setQ] = useState("");
  const dq = useDebounced(q.trim());
  const results = useQuery({
    queryKey: ["customers", dq],
    queryFn: () => api.get<Page<CustomerSummary>>("/customers", { q: dq, limit: 10 }),
    enabled: dq.length >= 2,
  });
  const [name, setName] = useState("");
  const [mobile, setMobile] = useState("");
  const [consent, setConsent] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    if (!/^[6-9]\d{9}$/.test(mobile)) return setErr("Enter a 10-digit Indian mobile number");
    if (!name.trim()) return setErr("Enter the customer's name");
    try {
      onPick(await api.post<{ id: string; name: string }>("/customers", { name: name.trim(), mobile, consentInvoiceWhatsapp: consent }));
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Could not add the customer");
    }
  };
  return (
    <div className="grid gap-6 md:grid-cols-2">
      <div className="space-y-2">
        <Input autoFocus aria-label="Search customers" placeholder="Mobile number or name" value={q} onChange={(e) => setQ(e.target.value)} />
        <ul className="divide-y">
          {results.data?.items.map((c) => (
            <li key={c.id}>
              <button className="w-full px-2 py-2 text-left hover:bg-slate-50" onClick={() => onPick(c)}>
                <span className="font-medium">{c.name}</span> <span className="text-slate-500">{c.mobile}</span>
                <span className="block text-xs text-slate-500">
                  {c.visits} visits · {c.loyaltyPoints} points{c.storeCredit !== "0.00" ? ` · ${formatINR(c.storeCredit)} credit` : ""}
                </span>
              </button>
            </li>
          ))}
        </ul>
        {results.data?.items.length === 0 ? <p className="text-sm text-slate-500">No customer found. Add them on the right.</p> : null}
      </div>
      <form onSubmit={add} className="space-y-2">
        <h3 className="font-medium">Quick add</h3>
        <Input aria-label="Mobile" placeholder="Mobile (10 digits)" inputMode="numeric" value={mobile} onChange={(e) => setMobile(e.target.value.replace(/\D/g, "").slice(0, 10))} />
        <Input aria-label="Name" placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-1" />
          Customer agrees to receive invoices on WhatsApp
        </label>
        {err ? (
          <p role="alert" className="text-sm text-red-600">
            {err}
          </p>
        ) : null}
        <Button type="submit">Add customer</Button>
      </form>
    </div>
  );
}

function HeldBills({ onResume }: { onResume: (id: string) => void }) {
  const held = useQuery({ queryKey: ["held"], queryFn: () => api.get<InvoiceSummary[]>("/me/invoices/held") });
  if (held.isPending) return <p>Loading…</p>;
  if (!held.data?.length) return <p className="text-slate-500">No bills on hold.</p>;
  return (
    <ul className="divide-y">
      {held.data.map((h) => (
        <li key={h.id} className="flex items-center justify-between py-2">
          <span>
            {h.customerName ?? "Walk-in"} · {formatINR(h.grandTotal)}
            <span className="block text-xs text-slate-500">{new Date(h.createdAt).toLocaleTimeString()}</span>
          </span>
          <Button size="sm" onClick={() => onResume(h.id)}>
            Resume
          </Button>
        </li>
      ))}
    </ul>
  );
}

function PaidView({ result, onNext }: { result: PayOut; onNext: () => void }) {
  const inv = result.invoice;
  const printStatus = result.printStatus?.status;
  const printed = printStatus === "PRINTED";
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Enter" && onNext();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onNext]);
  return (
    <div className="mx-auto max-w-lg space-y-4 text-center">
      <div className="rounded-xl bg-green-50 p-6">
        <p className="text-sm text-green-800">Paid</p>
        <p className="text-3xl font-semibold" data-testid="invoice-number">
          {inv.number}
        </p>
        <p className="text-2xl tabular-nums">{formatINR(inv.grandTotal)}</p>
        {inv.changeGiven !== "0.00" ? <p className="mt-2 text-xl font-semibold text-green-800">Change: {formatINR(inv.changeGiven)}</p> : null}
      </div>
      <div className="flex justify-center gap-2">
        <Badge tone={printed ? "green" : "amber"}>{printed ? "Printed" : printStatus === "FAILED" ? "Print failed — reprint below" : printStatus === "NOT_CONFIGURED" ? "No printer — use A4 invoice" : "Not printed"}</Badge>
        <Badge tone={result.whatsappStatus === "QUEUED" ? "blue" : "slate"}>WhatsApp: {result.whatsappStatus.toLowerCase()}</Badge>
      </div>
      {msg ? <p className="text-sm text-slate-600">{msg}</p> : null}
      <div className="flex flex-wrap justify-center gap-2">
        <Button variant="secondary" onClick={() => void api.post(`/invoices/${inv.id}:print`, { paper: "80mm" }).then(() => setMsg("Sent to printer (duplicate copy)."), (e: Error) => setMsg(e.message))}>
          Reprint
        </Button>
        <Button variant="secondary" onClick={() => void openDocument(`/invoices/${inv.id}/document`)}>
          A4 invoice
        </Button>
        {inv.customerId ? (
          <Button variant="secondary" onClick={() => void api.post(`/invoices/${inv.id}:send-whatsapp`).then(() => setMsg("WhatsApp queued."), (e: Error) => setMsg(e.message))}>
            Resend WhatsApp
          </Button>
        ) : null}
        <Button size="lg" autoFocus onClick={onNext}>
          Next bill (Enter)
        </Button>
      </div>
    </div>
  );
}
