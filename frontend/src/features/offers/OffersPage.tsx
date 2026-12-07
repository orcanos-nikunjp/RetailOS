import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, getWithEtag, type Schemas } from "@/api-client/client";
import type { Category, Lookup, Offer } from "@/api-client/types";
import { ItemSearch, variantLabel } from "@/components/ItemSearch";
import { Button } from "@/components/ui/Button";
import { Badge, Card, PageHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select } from "@/components/ui/Field";
import { QueryState } from "@/components/ui/States";
import { Table } from "@/components/ui/Table";
import { formatINR } from "@/lib/money";

type OfferType = Schemas["OfferIn"]["type"];
const TYPES: Array<{ value: OfferType; label: string; params: Array<[string, string]> }> = [
  { value: "PERCENT", label: "% off", params: [["percent", "Percent off"]] },
  { value: "FLAT", label: "₹ off each item", params: [["amount", "Amount off per item"]] },
  { value: "BUY_X_GET_Y", label: "Buy X get Y", params: [["buy_qty", "Buy"], ["get_qty", "Get"], ["get_percent", "% off the free items (100 = free)"]] },
  { value: "BUY_N_FOR_PRICE", label: "N for ₹", params: [["bundle_qty", "Number of items"], ["bundle_price", "For price"]] },
  { value: "SPEND_X_GET_Y", label: "Spend X, save Y", params: [["min_spend", "Spend at least"], ["amount", "₹ off the bill"], ["percent", "or % off the bill"]] },
  { value: "FREE_GIFT", label: "Free gift", params: [["min_spend", "Spend at least"]] },
];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** Offers and coupons (OFF-01..OFF-08). */
export function OffersPage() {
  const offers = useQuery({ queryKey: ["offers"], queryFn: () => api.get<Offer[]>("/offers") });
  const [editing, setEditing] = useState<Offer | "new" | null>(null);
  const [coupons, setCoupons] = useState<Offer | null>(null);
  return (
    <div className="space-y-4">
      <PageHeader title="Offers" actions={<Button onClick={() => setEditing("new")}>New offer</Button>} />
      <QueryState query={offers} isEmpty={(d) => !d.length} empty="No offers yet.">
        {(rows) => (
          <Table
            rows={rows}
            rowKey={(r) => r.id}
            onRowClick={(r) => setEditing(r)}
            columns={[
              { key: "n", header: "Name", render: (r) => <>{r.name} {r.isSeasonSale ? <Badge tone="amber">season sale</Badge> : null}</> },
              { key: "t", header: "Type", render: (r) => TYPES.find((t) => t.value === r.type)?.label ?? r.type },
              { key: "d", header: "Dates", render: (r) => `${r.startsAt ? new Date(r.startsAt).toLocaleDateString() : "now"} – ${r.endsAt ? new Date(r.endsAt).toLocaleDateString() : "no end"}` },
              { key: "s", header: "Status", render: (r) => <Badge tone={r.isActive ? "green" : "slate"}>{r.isActive ? "active" : "off"}</Badge> },
              { key: "c", header: "", render: (r) => (r.requiresCoupon ? <Button size="sm" variant="secondary" onClick={(e) => { e.stopPropagation(); setCoupons(r); }}>Coupons</Button> : null) },
            ]}
          />
        )}
      </QueryState>
      {editing ? <OfferEditor offer={editing === "new" ? null : editing} onClose={() => setEditing(null)} /> : null}
      {coupons ? <CouponDialog offer={coupons} onClose={() => setCoupons(null)} /> : null}
    </div>
  );
}

function toLocal(iso: string | null): string {
  return iso ? iso.slice(0, 16) : "";
}

function OfferEditor({ offer, onClose }: { offer: Offer | null; onClose: () => void }) {
  const qc = useQueryClient();
  const cats = useQuery({ queryKey: ["categories"], queryFn: () => api.get<Category[]>("/categories") });
  const [f, setF] = useState({
    name: offer?.name ?? "",
    type: (offer?.type ?? "PERCENT") as OfferType,
    params: Object.fromEntries(Object.entries(offer?.rules ?? {}).map(([k, v]) => [k, String(v)])) as Record<string, string>,
    scopeKind: (offer?.scope.kind as string) ?? "all",
    scopeIds: ((offer?.scope.ids as string[]) ?? []) as string[],
    startsAt: toLocal(offer?.startsAt ?? null),
    endsAt: toLocal(offer?.endsAt ?? null),
    days: offer?.daysOfWeek ?? [],
    minBillValue: offer?.minBillValue ?? "0",
    maxUsesPerCustomer: offer?.maxUsesPerCustomer ? String(offer.maxUsesPerCustomer) : "",
    priority: String(offer?.priority ?? 100),
    stackable: offer?.stackable ?? false,
    requiresCoupon: offer?.requiresCoupon ?? false,
    isSeasonSale: offer?.isSeasonSale ?? false,
    isActive: offer?.isActive ?? true,
  });
  const [items, setItems] = useState<Lookup[]>([]);
  const [preview, setPreview] = useState<Lookup[]>([]);
  const [previewResult, setPreviewResult] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [pick, setPick] = useState<"scope" | "preview" | "gift" | null>(null);
  const type = TYPES.find((t) => t.value === f.type)!;
  const setParam = (k: string, v: string) => setF({ ...f, params: { ...f.params, [k]: v } });

  const body = () => ({
    name: f.name.trim(),
    type: f.type,
    rules: Object.fromEntries(Object.entries(f.params).filter(([k, v]) => v !== "" && (type.params.some(([p]) => p === k) || k === "gift_variant_id"))),
    scope: { kind: f.scopeKind, ids: f.scopeKind === "items" ? items.map((i) => i.variant.id).concat(f.scopeIds.filter(() => !items.length)) : f.scopeIds },
    startsAt: f.startsAt ? new Date(f.startsAt).toISOString() : null,
    endsAt: f.endsAt ? new Date(f.endsAt).toISOString() : null,
    daysOfWeek: f.days,
    minBillValue: f.minBillValue || "0",
    maxUsesPerCustomer: f.maxUsesPerCustomer ? Number(f.maxUsesPerCustomer) : null,
    priority: Number(f.priority || 100),
    stackable: f.stackable,
    requiresCoupon: f.requiresCoupon,
    isSeasonSale: f.isSeasonSale,
    isActive: f.isActive,
  });

  const save = async () => {
    setErr(null);
    if (!f.name.trim()) return setErr("Name the offer");
    try {
      if (offer) {
        const { etag } = await getWithEtag(`/offers/${offer.id}`);
        const { type: _t, ...patch } = body();
        void _t;
        await api.patch(`/offers/${offer.id}`, patch, { ifMatch: etag });
      } else {
        await api.post("/offers", body());
      }
      await qc.invalidateQueries({ queryKey: ["offers"] });
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not save");
    }
  };

  // Live preview: what a sample basket would get from all active offers (OFF-07).
  useEffect(() => {
    if (!preview.length) return;
    api
      .post<Schemas["EvalOut"]>("/offers:evaluate", { lines: preview.map((p) => ({ variantId: p.variant.id, qty: "1" })) })
      .then((r) => setPreviewResult(r.applied.length ? r.applied.map((a) => `${a.name}: −${formatINR(a.amount)}`).join("; ") + ` (total −${formatINR(r.totalDiscount)})` : "No offer applies to this basket."))
      .catch((e: Error) => setPreviewResult(e.message));
  }, [preview]);

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={offer ? `Edit ${offer.name}` : "New offer"} wide>
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name">{(p) => <Input {...p} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
          <Field label="Type">
            {(p) => (
              <Select {...p} disabled={Boolean(offer)} value={f.type} onChange={(e) => setF({ ...f, type: e.target.value as OfferType, params: {} })}>
                {TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </Select>
            )}
          </Field>
          {type.params.map(([k, label]) => (
            <Field key={k} label={label}>{(p) => <Input {...p} inputMode="decimal" value={f.params[k] ?? ""} onChange={(e) => setParam(k, e.target.value)} />}</Field>
          ))}
          {f.type === "FREE_GIFT" ? (
            <div className="text-sm">
              Gift item: {f.params.gift_variant_id ? <code>{f.params.gift_variant_id.slice(0, 8)}</code> : "none"}{" "}
              <Button size="sm" variant="secondary" onClick={() => setPick("gift")}>Choose</Button>
            </div>
          ) : null}
        </div>
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">Applies to</legend>
          <Select aria-label="Scope" value={f.scopeKind} onChange={(e) => setF({ ...f, scopeKind: e.target.value, scopeIds: [] })}>
            <option value="all">Everything</option>
            <option value="department">Departments</option>
            <option value="category">Categories</option>
            <option value="brand">Brands</option>
            <option value="items">Specific items</option>
          </Select>
          {f.scopeKind === "department" || f.scopeKind === "category" ? (
            <div className="flex flex-wrap gap-2">
              {cats.data?.filter((c) => (f.scopeKind === "department" ? c.level === 0 : c.level > 0)).map((c) => {
                const on = f.scopeIds.includes(c.id);
                return <button key={c.id} type="button" aria-pressed={on} onClick={() => setF({ ...f, scopeIds: on ? f.scopeIds.filter((x) => x !== c.id) : [...f.scopeIds, c.id] })} className={`rounded-full border px-3 py-1 text-sm ${on ? "bg-brand-700 text-white" : ""}`}>{c.name}</button>;
              })}
            </div>
          ) : null}
          {f.scopeKind === "brand" ? <Input aria-label="Brands" placeholder="Brands, comma separated" value={f.scopeIds.join(", ")} onChange={(e) => setF({ ...f, scopeIds: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} /> : null}
          {f.scopeKind === "items" ? (
            <div className="text-sm">
              {items.map((i) => <Badge key={i.variant.id}>{i.productName} {variantLabel(i.variant.variantAttributes)}</Badge>)}
              {!items.length && f.scopeIds.length ? `${f.scopeIds.length} items` : null}{" "}
              <Button size="sm" variant="secondary" onClick={() => setPick("scope")}>Add item</Button>
            </div>
          ) : null}
        </fieldset>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Starts">{(p) => <Input {...p} type="datetime-local" value={f.startsAt} onChange={(e) => setF({ ...f, startsAt: e.target.value })} />}</Field>
          <Field label="Ends">{(p) => <Input {...p} type="datetime-local" value={f.endsAt} onChange={(e) => setF({ ...f, endsAt: e.target.value })} />}</Field>
          <Field label="Minimum bill ₹">{(p) => <Input {...p} value={f.minBillValue} onChange={(e) => setF({ ...f, minBillValue: e.target.value })} />}</Field>
          <Field label="Max uses per customer">{(p) => <Input {...p} value={f.maxUsesPerCustomer} onChange={(e) => setF({ ...f, maxUsesPerCustomer: e.target.value })} />}</Field>
          <Field label="Priority" hint="Lower runs first">{(p) => <Input {...p} value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })} />}</Field>
        </div>
        <div className="flex flex-wrap gap-2 text-sm">
          {DAYS.map((d, i) => {
            const on = f.days.includes(i);
            return <button key={d} type="button" aria-pressed={on} onClick={() => setF({ ...f, days: on ? f.days.filter((x) => x !== i) : [...f.days, i] })} className={`rounded border px-2 py-1 ${on ? "bg-brand-700 text-white" : ""}`}>{d}</button>;
          })}
          <span className="text-slate-500">{f.days.length ? "" : "(every day)"}</span>
        </div>
        <div className="flex flex-wrap gap-4 text-sm">
          {(["stackable", "requiresCoupon", "isSeasonSale", "isActive"] as const).map((k) => (
            <label key={k} className="flex items-center gap-2">
              <input type="checkbox" checked={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.checked })} />
              {{ stackable: "Can combine with other offers", requiresCoupon: "Needs a coupon code", isSeasonSale: "Season sale", isActive: "Active" }[k]}
            </label>
          ))}
        </div>
        <Card title="Try it">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            {preview.map((p, i) => <Badge key={i}>{p.productName}</Badge>)}
            <Button size="sm" variant="secondary" onClick={() => setPick("preview")}>Add item to sample bill</Button>
            {preview.length ? <Button size="sm" variant="ghost" onClick={() => setPreview([])}>Clear</Button> : null}
          </div>
          {preview.length && previewResult ? <p className="mt-2 text-sm" aria-live="polite">{previewResult}</p> : <p className="mt-2 text-xs text-slate-500">Uses saved, active offers. Save first to include this one.</p>}
        </Card>
        {err ? <p role="alert" className="text-red-600">{err}</p> : null}
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button onClick={() => void save()}>Save offer</Button>
        </div>
      </div>
      <Dialog open={pick !== null} onOpenChange={() => setPick(null)} title="Find an item" wide>
        <ItemSearch
          autoFocus
          onPick={(i) => {
            if (pick === "scope") setItems([...items, i]);
            if (pick === "preview") setPreview([...preview, i]);
            if (pick === "gift") setParam("gift_variant_id", i.variant.id);
            setPick(null);
          }}
        />
      </Dialog>
    </Dialog>
  );
}

function CouponDialog({ offer, onClose }: { offer: Offer; onClose: () => void }) {
  const [count, setCount] = useState("50");
  const [prefix, setPrefix] = useState("");
  const [maxUses, setMaxUses] = useState("1");
  const [codes, setCodes] = useState<Schemas["CouponOut"][]>([]);
  const [err, setErr] = useState<string | null>(null);
  const generate = async () => {
    setErr(null);
    try {
      setCodes(await api.post<Schemas["CouponOut"][]>(`/offers/${offer.id}/coupons:generate`, { count: Number(count), prefix, maxUses: maxUses ? Number(maxUses) : null }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Coupons for ${offer.name}`}>
      <div className="space-y-3">
        <div className="grid grid-cols-3 gap-2">
          <Input aria-label="How many" value={count} onChange={(e) => setCount(e.target.value)} />
          <Input aria-label="Prefix" placeholder="Prefix" value={prefix} onChange={(e) => setPrefix(e.target.value)} />
          <Input aria-label="Uses per code" placeholder="Uses each" value={maxUses} onChange={(e) => setMaxUses(e.target.value)} />
        </div>
        <Button onClick={() => void generate()}>Generate</Button>
        {err ? <p role="alert" className="text-sm text-red-600">{err}</p> : null}
        {codes.length ? <textarea readOnly aria-label="Coupon codes" className="h-40 w-full rounded border p-2 font-mono text-xs" value={codes.map((c) => c.code).join("\n")} /> : null}
      </div>
    </Dialog>
  );
}
