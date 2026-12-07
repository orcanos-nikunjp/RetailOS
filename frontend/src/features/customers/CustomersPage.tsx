import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "@/api-client/client";
import type { Customer, CustomerSummary, InvoiceSummary, Page, Segment } from "@/api-client/types";
import { useAuth } from "@/app/auth";
import { useDebounced } from "@/components/ItemSearch";
import { Button } from "@/components/ui/Button";
import { Badge, Card, PageHeader } from "@/components/ui/Card";
import { Confirm, Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { ErrorState, Loading, QueryState } from "@/components/ui/States";
import { Table } from "@/components/ui/Table";
import { formatINR } from "@/lib/money";

/** Customer list, profiles, consent and segments (CUS-01..CUS-08). */
export function CustomersPage() {
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [cursor, setCursor] = useState<string | null>(null);
  const dq = useDebounced(q.trim());
  const list = useQuery({ queryKey: ["customers", dq, cursor], queryFn: () => api.get<Page<CustomerSummary>>("/customers", { q: dq, limit: 50, cursor }) });
  return (
    <div className="space-y-4">
      <PageHeader title="Customers" />
      <Input className="max-w-sm" aria-label="Search customers" placeholder="Mobile or name" value={q} onChange={(e) => { setQ(e.target.value); setCursor(null); }} />
      <QueryState query={list} isEmpty={(d) => !d.items.length} empty="No customers found.">
        {(d) => (
          <>
            <Table
              rows={d.items}
              rowKey={(r) => r.id}
              onRowClick={(r) => nav(`/customers/${r.id}`)}
              columns={[
                { key: "n", header: "Name", render: (r) => r.name },
                { key: "m", header: "Mobile", render: (r) => r.mobile ?? "" },
                { key: "v", header: "Visits", align: "right", render: (r) => r.visits },
                { key: "p", header: "Points", align: "right", render: (r) => r.loyaltyPoints },
                { key: "c", header: "Store credit", align: "right", render: (r) => formatINR(r.storeCredit) },
                { key: "l", header: "Last visit", render: (r) => (r.lastVisitAt ? new Date(r.lastVisitAt).toLocaleDateString() : "—") },
              ]}
            />
            {d.nextCursor ? <Button variant="secondary" className="mt-3" onClick={() => setCursor(d.nextCursor ?? null)}>Next page</Button> : null}
          </>
        )}
      </QueryState>
      <SegmentsCard />
    </div>
  );
}

export function CustomerDetailPage() {
  const { id = "" } = useParams();
  const { can } = useAuth();
  const nav = useNavigate();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["customer", id], queryFn: () => api.get<Customer>(`/customers/${id}`) });
  const bills = useQuery({ queryKey: ["customer-bills", id], queryFn: () => api.get<Page<InvoiceSummary>>("/invoices", { customer_id: id, limit: 20 }) });
  const [msg, setMsg] = useState<string | null>(null);
  const [anon, setAnon] = useState(false);
  if (q.isPending) return <Loading />;
  if (q.error) return <ErrorState error={q.error} />;
  const c = q.data;
  const consents = (c.consents ?? {}) as Record<string, { granted: boolean; at: string | null; source: string | null }>;
  const save = async (body: Record<string, unknown>, ok = "Saved") => {
    setMsg(null);
    try {
      await api.patch(`/customers/${id}`, body);
      setMsg(ok);
      await qc.invalidateQueries({ queryKey: ["customer", id] });
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Failed");
    }
  };
  const exportData = async () => {
    const data = await api.post<unknown>(`/customers/${id}:export`);
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `customer-${id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="space-y-4">
      <PageHeader
        title={c.name}
        actions={
          can("customers.privacy") ? (
            <>
              <Button variant="secondary" onClick={() => void exportData()}>Export personal data</Button>
              <Button variant="danger" onClick={() => setAnon(true)}>Anonymise</Button>
            </>
          ) : null
        }
      />
      {msg ? <p role="status">{msg}</p> : null}
      <div className="grid gap-4 sm:grid-cols-4">
        <Card><p className="text-sm text-slate-500">Total spend</p><p className="text-xl font-semibold">{formatINR(c.totalSpend)}</p></Card>
        <Card><p className="text-sm text-slate-500">Visits</p><p className="text-xl font-semibold">{c.visits}</p></Card>
        <Card><p className="text-sm text-slate-500">Loyalty points</p><p className="text-xl font-semibold">{c.loyaltyPoints}</p></Card>
        <Card><p className="text-sm text-slate-500">Store credit</p><p className="text-xl font-semibold">{formatINR(c.storeCredit)}</p></Card>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <ProfileForm customer={c} onSave={(body) => void save(body)} />
        <Card title="WhatsApp consent">
          {[
            ["INVOICE_WA", "Invoices on WhatsApp", "consentInvoiceWhatsapp"],
            ["PROMO_WA", "Offers and promotions", "consentPromotions"],
          ].map(([key, label, field]) => {
            const s = consents[key as string];
            return (
              <div key={key} className="flex items-center justify-between border-b py-2 last:border-0">
                <span>
                  {label} <Badge tone={s?.granted ? "green" : "slate"}>{s?.granted ? "yes" : "no"}</Badge>
                  {s?.at ? <span className="block text-xs text-slate-500">since {new Date(s.at).toLocaleDateString()} via {s.source}</span> : null}
                </span>
                <Button size="sm" variant="secondary" onClick={() => void save({ [field as string]: !s?.granted }, "Consent updated")}>
                  {s?.granted ? "Withdraw" : "Record consent"}
                </Button>
              </div>
            );
          })}
        </Card>
      </div>
      <Card title="Recent bills">
        <QueryState query={bills} isEmpty={(d) => !d.items.length} empty="No bills yet.">
          {(d) => (
            <Table rows={d.items} rowKey={(r) => r.id} columns={[
              { key: "n", header: "Number", render: (r) => r.number ?? "draft" },
              { key: "d", header: "Date", render: (r) => new Date(r.createdAt).toLocaleDateString() },
              { key: "s", header: "Status", render: (r) => r.status },
              { key: "t", header: "Total", align: "right", render: (r) => formatINR(r.grandTotal) },
            ]} />
          )}
        </QueryState>
      </Card>
      <Confirm
        open={anon}
        onOpenChange={setAnon}
        danger
        title="Anonymise this customer?"
        message="Name, mobile and other personal details are erased for good. Bills stay for tax records."
        confirmLabel="Anonymise"
        onConfirm={() => void api.post(`/customers/${id}:anonymise`).then(() => nav("/customers"), (e: Error) => setMsg(e.message))}
      />
    </div>
  );
}


function ProfileForm({ customer: c, onSave }: { customer: Customer; onSave: (body: Record<string, unknown>) => void }) {
  const [f, setF] = useState({ name: c.name, email: c.email ?? "", birthday: c.birthday ?? "", anniversary: c.anniversary ?? "", gender: c.gender ?? "" });
  const save = onSave;
  return (
    <Card title="Profile">
          <form className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save({ name: f.name, email: f.email || null, birthday: f.birthday || null, anniversary: f.anniversary || null, gender: f.gender || null }); }}>
            <Field label="Name">{(p) => <Input {...p} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
            <Field label="Mobile">{(p) => <Input {...p} value={c.mobile ?? ""} disabled />}</Field>
            <Field label="Email">{(p) => <Input {...p} type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />}</Field>
            <Field label="Gender">
              {(p) => (
                <Select {...p} value={f.gender} onChange={(e) => setF({ ...f, gender: e.target.value })}>
                  <option value="">—</option><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option>
                </Select>
              )}
            </Field>
            <Field label="Birthday">{(p) => <Input {...p} type="date" value={f.birthday} onChange={(e) => setF({ ...f, birthday: e.target.value })} />}</Field>
            <Field label="Anniversary">{(p) => <Input {...p} type="date" value={f.anniversary} onChange={(e) => setF({ ...f, anniversary: e.target.value })} />}</Field>
            <Button type="submit" className="sm:col-span-2">Save</Button>
          </form>
        </Card>
  );
}

function SegmentsCard() {
  const qc = useQueryClient();
  const segs = useQuery({ queryKey: ["segments"], queryFn: () => api.get<Segment[]>("/segments") });
  const [open, setOpen] = useState(false);
  const [members, setMembers] = useState<{ seg: Segment; rows: CustomerSummary[] } | null>(null);
  const [f, setF] = useState({ name: "", minSpend: "", windowDays: "180", inactiveDays: "", birthday: false, anniversary: false, gender: "" });
  const [err, setErr] = useState<string | null>(null);
  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    const rules: Record<string, unknown> = {};
    if (f.minSpend) { rules.min_spend = f.minSpend; rules.spend_window_days = Number(f.windowDays || 180); }
    if (f.inactiveDays) rules.inactive_days = Number(f.inactiveDays);
    if (f.birthday) rules.birthday_this_month = true;
    if (f.anniversary) rules.anniversary_this_month = true;
    if (f.gender) rules.gender = f.gender;
    if (!f.name.trim()) return setErr("Name the segment");
    if (!Object.keys(rules).length) return setErr("Add at least one rule");
    try {
      await api.post("/segments", { name: f.name.trim(), rules });
      setOpen(false);
      await qc.invalidateQueries({ queryKey: ["segments"] });
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Failed");
    }
  };
  const describe = (r: Record<string, unknown>) =>
    [
      r.min_spend ? `spent ≥ ${formatINR(String(r.min_spend))} in ${String(r.spend_window_days ?? 180)} days` : null,
      r.inactive_days ? `no visit for ${String(r.inactive_days)} days` : null,
      r.birthday_this_month ? "birthday this month" : null,
      r.anniversary_this_month ? "anniversary this month" : null,
      r.gender ? String(r.gender) : null,
    ].filter(Boolean).join(", ");
  return (
    <Card title="Segments" actions={<Button size="sm" onClick={() => setOpen(true)}>New segment</Button>}>
      <ul className="divide-y">
        {segs.data?.map((s) => (
          <li key={s.id} className="flex items-center justify-between py-2">
            <span>{s.name} <span className="block text-xs text-slate-500">{describe(s.rules)}</span></span>
            <Button size="sm" variant="secondary" onClick={() => void api.get<CustomerSummary[]>(`/segments/${s.id}/members`).then((rows) => setMembers({ seg: s, rows }))}>Members</Button>
          </li>
        ))}
      </ul>
      <Dialog open={open} onOpenChange={setOpen} title="New segment">
        <form onSubmit={create} className="space-y-3">
          <Input aria-label="Segment name" placeholder="Name, e.g. Big spenders" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <div className="flex gap-2">
            <Input aria-label="Minimum spend" placeholder="Min spend ₹" value={f.minSpend} onChange={(e) => setF({ ...f, minSpend: e.target.value })} />
            <Input aria-label="Within days" placeholder="in days" value={f.windowDays} onChange={(e) => setF({ ...f, windowDays: e.target.value })} />
          </div>
          <Input aria-label="Inactive days" placeholder="No visit for N days" value={f.inactiveDays} onChange={(e) => setF({ ...f, inactiveDays: e.target.value })} />
          <label className="flex gap-2 text-sm"><input type="checkbox" checked={f.birthday} onChange={(e) => setF({ ...f, birthday: e.target.checked })} /> Birthday this month</label>
          <label className="flex gap-2 text-sm"><input type="checkbox" checked={f.anniversary} onChange={(e) => setF({ ...f, anniversary: e.target.checked })} /> Anniversary this month</label>
          <Select aria-label="Gender" value={f.gender} onChange={(e) => setF({ ...f, gender: e.target.value })}>
            <option value="">Any gender</option><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option>
          </Select>
          {err ? <p role="alert" className="text-sm text-red-600">{err}</p> : null}
          <Button type="submit">Create</Button>
        </form>
      </Dialog>
      <Dialog open={Boolean(members)} onOpenChange={() => setMembers(null)} title={`${members?.seg.name ?? ""} — ${members?.rows.length ?? 0} customers`}>
        <ul className="max-h-96 divide-y overflow-y-auto">
          {members?.rows.map((m) => <li key={m.id} className="py-1">{m.name} <span className="text-slate-500">{m.mobile}</span></li>)}
        </ul>
      </Dialog>
    </Card>
  );
}
