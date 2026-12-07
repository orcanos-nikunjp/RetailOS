import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "@/api-client/client";
import type { EffectiveAttribute, Product, Variant } from "@/api-client/types";
import { useAuth } from "@/app/auth";
import { AuthImage } from "@/components/AuthImage";
import { variantLabel } from "@/components/ItemSearch";
import { Button } from "@/components/ui/Button";
import { Badge, Card, PageHeader } from "@/components/ui/Card";
import { Field, Input, Select } from "@/components/ui/Field";
import { ErrorState, Loading } from "@/components/ui/States";
import { useT } from "@/i18n/i18n";
import { formatINR, formatQty, isMoney } from "@/lib/money";
import { useCategories } from "./ProductsPage";

type Opt = { code: string; label: string };
const opts = (a: EffectiveAttribute): Opt[] => (a.options as Array<Opt | string>).map((o) => (typeof o === "string" ? { code: o, label: o } : o));

/** Create a product with its variant grid, or edit one (CAT-01..CAT-08). */
export function ProductEditor() {
  const { id } = useParams();
  if (id && id !== "new") return <EditProduct id={id} />;
  return <CreateProduct />;
}

function useAttributes(categoryId: string) {
  return useQuery({
    queryKey: ["category-attributes", categoryId],
    queryFn: () => api.get<EffectiveAttribute[]>(`/categories/${categoryId}/attributes`),
    enabled: Boolean(categoryId),
  });
}

function CreateProduct() {
  const t = useT();
  const nav = useNavigate();
  const cats = useCategories();
  const [f, setF] = useState({ categoryId: "", name: "", brand: "", hsn: "", gstRate: "", description: "", costPrice: "", sellingPrice: "", mrp: "", reorderLevel: "" });
  const [attrs, setAttrs] = useState<Record<string, string>>({});
  const [values, setValues] = useState<Record<string, string[]>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const attributes = useAttributes(f.categoryId);
  const productAttrs = attributes.data?.filter((a) => !a.isVariant) ?? [];
  const variantAttrs = attributes.data?.filter((a) => a.isVariant) ?? [];
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });
  const combos = variantAttrs.reduce((n, a) => n * Math.max(1, values[a.name]?.length ?? 0), 1);

  const toggle = (attr: string, code: string) =>
    setValues((v) => {
      const cur = v[attr] ?? [];
      return { ...v, [attr]: cur.includes(code) ? cur.filter((c) => c !== code) : [...cur, code] };
    });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (!f.categoryId) errs.categoryId = "Choose a category";
    if (!f.name.trim()) errs.name = "Enter a name";
    if (!isMoney(f.sellingPrice)) errs.sellingPrice = "Enter the selling price, e.g. 899";
    if (!isMoney(f.costPrice)) errs.costPrice = "Enter the cost price, e.g. 450";
    if (f.mrp && !isMoney(f.mrp)) errs.mrp = "MRP must be a number";
    if (f.mrp && isMoney(f.mrp) && Number(f.mrp) < Number(f.sellingPrice)) errs.mrp = "MRP cannot be less than the selling price";
    for (const a of productAttrs) if (a.isRequired && !attrs[a.name]) errs[`attr.${a.name}`] = `Choose ${a.label.toLowerCase()}`;
    for (const a of variantAttrs) if (a.isRequired && !values[a.name]?.length) errs[`var.${a.name}`] = `Pick at least one ${a.label.toLowerCase()}`;
    setErrors(errs);
    if (Object.keys(errs).length) return;
    setBusy(true);
    try {
      const p = await api.post<Product>("/products", {
        categoryId: f.categoryId,
        name: f.name.trim(),
        brand: f.brand || null,
        description: f.description || null,
        hsn: f.hsn || null,
        gstRate: f.gstRate || null,
        attributes: attrs,
        variants: {
          values: Object.fromEntries(Object.entries(values).filter(([, v]) => v.length)),
          costPrice: f.costPrice,
          sellingPrice: f.sellingPrice,
          mrp: f.mrp || null,
          reorderLevel: f.reorderLevel || null,
        },
      });
      nav(`/products/${p.id}`, { replace: true });
    } catch (err) {
      const fe = (err as { fieldErrors?: () => Record<string, string> }).fieldErrors?.() ?? {};
      setErrors({ ...fe, form: err instanceof Error ? err.message : "Could not save" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      <PageHeader title={`New ${t("term.product").toLowerCase()}`} />
      <Card title="Details">
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Category" error={errors.categoryId}>
            {(p) => (
              <Select {...p} value={f.categoryId} onChange={set("categoryId")}>
                <option value="">Choose…</option>
                {cats.data?.map((c) => (
                  <option key={c.id} value={c.id}>
                    {"— ".repeat(c.level)}
                    {c.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Name" error={errors.name}>{(p) => <Input {...p} value={f.name} onChange={set("name")} />}</Field>
          <Field label="Brand">{(p) => <Input {...p} value={f.brand} onChange={set("brand")} />}</Field>
          <Field label="HSN" hint="Leave empty to use the category default">{(p) => <Input {...p} value={f.hsn} onChange={set("hsn")} />}</Field>
          <Field label="GST %" hint="Leave empty to use the category default">{(p) => <Input {...p} value={f.gstRate} onChange={set("gstRate")} />}</Field>
          {productAttrs.map((a) => (
            <Field key={a.name} label={a.label} error={errors[`attr.${a.name}`]}>
              {(p) =>
                a.options.length ? (
                  <Select {...p} value={attrs[a.name] ?? ""} onChange={(e) => setAttrs({ ...attrs, [a.name]: e.target.value })}>
                    <option value="">—</option>
                    {opts(a).map((o) => (
                      <option key={o.code} value={o.code}>
                        {o.label}
                      </option>
                    ))}
                  </Select>
                ) : (
                  <Input {...p} value={attrs[a.name] ?? ""} onChange={(e) => setAttrs({ ...attrs, [a.name]: e.target.value })} />
                )
              }
            </Field>
          ))}
        </div>
        <label className="mt-3 block text-sm">
          Description
          <textarea className="mt-1 w-full rounded-lg border p-2" rows={3} value={f.description} onChange={set("description")} />
        </label>
      </Card>
      <Card title={`Variants (${combos} will be created)`}>
        {variantAttrs.length === 0 ? <p className="text-sm text-slate-500">{f.categoryId ? "This category has no variant attributes; one item will be created." : "Choose a category first."}</p> : null}
        {variantAttrs.map((a) => (
          <fieldset key={a.name} className="mb-3">
            <legend className="text-sm font-medium">{a.label}</legend>
            <div className="mt-1 flex flex-wrap gap-2">
              {opts(a).map((o) => {
                const on = values[a.name]?.includes(o.code);
                return (
                  <button key={o.code} type="button" aria-pressed={on} onClick={() => toggle(a.name, o.code)} className={`rounded-full border px-3 py-1 text-sm ${on ? "border-brand-700 bg-brand-700 text-white" : "bg-white"}`}>
                    {o.label}
                  </button>
                );
              })}
            </div>
            {errors[`var.${a.name}`] ? <p className="text-sm text-red-600">{errors[`var.${a.name}`]}</p> : null}
          </fieldset>
        ))}
        <div className="grid gap-3 md:grid-cols-4">
          <Field label="Cost price" error={errors.costPrice}>{(p) => <Input {...p} inputMode="decimal" value={f.costPrice} onChange={set("costPrice")} />}</Field>
          <Field label="Selling price" error={errors.sellingPrice}>{(p) => <Input {...p} inputMode="decimal" value={f.sellingPrice} onChange={set("sellingPrice")} />}</Field>
          <Field label="MRP" error={errors.mrp}>{(p) => <Input {...p} inputMode="decimal" value={f.mrp} onChange={set("mrp")} />}</Field>
          <Field label="Reorder level">{(p) => <Input {...p} inputMode="decimal" value={f.reorderLevel} onChange={set("reorderLevel")} />}</Field>
        </div>
      </Card>
      {errors.form ? <p role="alert" className="text-red-600">{errors.form}</p> : null}
      <Button type="submit" loading={busy}>
        Create
      </Button>
    </form>
  );
}

function EditProduct({ id }: { id: string }) {
  const qc = useQueryClient();
  const { me } = useAuth();
  const q = useQuery({ queryKey: ["product", id], queryFn: () => api.get<Product>(`/products/${id}`) });
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [aiDraft, setAiDraft] = useState<string | null>(null);
  if (q.isPending) return <Loading />;
  if (q.error) return <ErrorState error={q.error} onRetry={() => void q.refetch()} />;
  const p = q.data;
  const refresh = () => qc.invalidateQueries({ queryKey: ["product", id] });
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setMsg(null);
    try {
      await fn();
      setMsg({ ok: true, text: ok });
      await refresh();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof Error ? e.message : "Failed" });
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title={`${p.name} (${p.styleCode})`}
        actions={
          <>
            <Button variant="secondary" onClick={() => void act(() => api.post("/labels:print", { items: p.variants.map((v) => ({ variantId: v.id, quantity: 1 })) }), "Labels sent to the printer")}>
              Print labels
            </Button>
            <Button variant={p.isActive ? "ghost" : "secondary"} onClick={() => void act(() => api.patch(`/products/${id}`, { isActive: !p.isActive }, { ifMatch: `"${p.version}"` }), p.isActive ? "Deactivated" : "Activated")}>
              {p.isActive ? "Deactivate" : "Activate"}
            </Button>
          </>
        }
      />
      {msg ? <p role={msg.ok ? "status" : "alert"} className={msg.ok ? "text-green-700" : "text-red-600"}>{msg.text}</p> : null}
      <div className="grid gap-4 lg:grid-cols-2">
        <DetailsCard key={`${p.version}:${aiDraft ?? ""}`} product={p} aiDraft={aiDraft} onSave={(body) => void act(() => api.patch(`/products/${id}`, body, { ifMatch: `"${p.version}"` }), "Saved").then(() => setAiDraft(null))} />
        <Photos product={p} act={act} onAiDone={refresh} onApplyAi={setAiDraft} />
      </div>
      <Card title="Variants">
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="text-left text-slate-600">
              <tr>
                <th>Item code</th>
                <th>Variant</th>
                <th>Barcodes</th>
                {me?.canSeeCost ? <th>Cost</th> : null}
                <th>Price</th>
                <th>MRP</th>
                <th>Reorder at</th>
                <th>Stock</th>
                <th />
              </tr>
            </thead>
            <tbody className="divide-y">
              {p.variants.map((v) => (
                <VariantRow key={v.id} v={v} canSeeCost={Boolean(me?.canSeeCost)} act={act} />
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

function DetailsCard({ product: p, aiDraft, onSave }: { product: Product; aiDraft: string | null; onSave: (body: Record<string, unknown>) => void }) {
  const [basic, setBasic] = useState({ name: p.name, brand: p.brand ?? "", description: aiDraft ?? p.description ?? "", hsn: p.hsn, gstRate: p.gstRate });
  return (
    <Card title="Details">
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              onSave({ ...basic, brand: basic.brand || null });
            }}
          >
            {(["name", "brand", "hsn", "gstRate"] as const).map((k) => (
              <Field key={k} label={{ name: "Name", brand: "Brand", hsn: "HSN", gstRate: "GST %" }[k]}>
                {(fp) => <Input {...fp} value={basic[k]} onChange={(e) => setBasic({ ...basic, [k]: e.target.value })} />}
              </Field>
            ))}
            <label className="block text-sm">
              Description
              <textarea className="mt-1 w-full rounded-lg border p-2" rows={3} value={basic.description} onChange={(e) => setBasic({ ...basic, description: e.target.value })} />
            </label>
            <Button type="submit">Save</Button>
          </form>
        </Card>
  );
}

function VariantRow({ v, canSeeCost, act }: { v: Variant; canSeeCost: boolean; act: (fn: () => Promise<unknown>, ok: string) => Promise<void> }) {
  const [f, setF] = useState({ costPrice: v.costPrice ?? "", sellingPrice: v.sellingPrice, mrp: v.mrp, reorderLevel: formatQty(v.reorderLevel) });
  const [barcode, setBarcode] = useState("");
  const changed = f.sellingPrice !== v.sellingPrice || f.mrp !== v.mrp || formatQty(v.reorderLevel) !== f.reorderLevel || (canSeeCost && f.costPrice !== (v.costPrice ?? ""));
  const cell = (k: keyof typeof f) => (
    <td>
      <Input aria-label={`${k} for ${v.itemCode}`} className="w-24 py-1" inputMode="decimal" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
    </td>
  );
  return (
    <tr>
      <td className="py-2 font-mono text-xs">{v.itemCode}</td>
      <td>{variantLabel(v.variantAttributes)}</td>
      <td>
        <div className="flex flex-wrap gap-1">
          {v.barcodes.map((b) => (
            <Badge key={b.id} tone={b.isPrimary ? "blue" : "slate"}>
              {b.value}
            </Badge>
          ))}
        </div>
        <form
          className="mt-1 flex gap-1"
          onSubmit={(e) => {
            e.preventDefault();
            if (barcode.trim()) void act(() => api.post(`/variants/${v.id}/barcodes`, { value: barcode.trim() }), "Barcode added").then(() => setBarcode(""));
          }}
        >
          <Input aria-label={`Add barcode to ${v.itemCode}`} className="w-32 py-0.5 text-xs" placeholder="+ barcode" value={barcode} onChange={(e) => setBarcode(e.target.value)} />
        </form>
      </td>
      {canSeeCost ? cell("costPrice") : null}
      {cell("sellingPrice")}
      {cell("mrp")}
      {cell("reorderLevel")}
      <td className="tabular-nums">{v.onHand != null ? formatQty(v.onHand) : "—"}</td>
      <td>
        {changed ? (
          <Button size="sm" onClick={() => void act(() => api.patch(`/variants/${v.id}`, canSeeCost ? f : { sellingPrice: f.sellingPrice, mrp: f.mrp, reorderLevel: f.reorderLevel }), `${v.itemCode} saved`)}>
            Save
          </Button>
        ) : (
          <span className="text-xs text-slate-400">{formatINR(v.sellingPrice)}</span>
        )}
      </td>
    </tr>
  );
}

interface AiSuggestion {
  shortName: string;
  description: string;
  attributes: Record<string, unknown>;
  tags: string[];
  confidence: number;
}

function Photos({
  product,
  act,
  onApplyAi,
  onAiDone,
}: {
  product: Product;
  act: (fn: () => Promise<unknown>, ok: string) => Promise<void>;
  onApplyAi: (d: string) => void;
  /** The server records each suggestion on the product (new version), so reload it before the next save. */
  onAiDone: () => Promise<unknown>;
}) {
  const [angle, setAngle] = useState("front");
  const [ai, setAi] = useState<AiSuggestion | null>(null);
  const [aiBusy, setAiBusy] = useState(false);
  const [aiErr, setAiErr] = useState<string | null>(null);
  const upload = (file: File) => {
    const form = new FormData();
    form.append("file", file);
    form.append("angle", angle);
    return act(() => api.post(`/products/${product.id}/images`, undefined, { form }), "Photo added");
  };
  const suggest = async () => {
    setAiBusy(true);
    setAiErr(null);
    try {
      setAi(await api.post<AiSuggestion>(`/products/${product.id}/ai-description`));
      await onAiDone();
    } catch (e) {
      setAiErr(e instanceof Error ? e.message : "AI is not available — write the description yourself.");
    } finally {
      setAiBusy(false);
    }
  };
  return (
    <Card title={`Photos (${product.images.length}/8)`}>
      <div className="grid grid-cols-4 gap-2">
        {product.images.map((img) => (
          <figure key={img.id} className="relative">
            <AuthImage src={img.thumbnailUrl} alt={`${product.name} ${img.angle}`} className="aspect-square w-full rounded object-cover" />
            <figcaption className="text-xs">
              {img.angle} {img.isMain ? <Badge tone="blue">main</Badge> : null}
            </figcaption>
            <div className="flex gap-1">
              {!img.isMain ? (
                <button className="text-xs underline" onClick={() => void act(() => api.put(`/products/${product.id}/images`, { order: product.images.map((i) => i.id), mainId: img.id }), "Main photo set")}>
                  Make main
                </button>
              ) : null}
              <button className="text-xs text-red-600 underline" onClick={() => void act(() => api.del(`/products/${product.id}/images/${img.id}`), "Photo removed")}>
                Remove
              </button>
            </div>
          </figure>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Select aria-label="Photo angle" className="w-32" value={angle} onChange={(e) => setAngle(e.target.value)}>
          {["front", "back", "side", "detail", "label", "other"].map((a) => (
            <option key={a}>{a}</option>
          ))}
        </Select>
        <label className="cursor-pointer rounded-lg border px-3 py-2 text-sm hover:bg-slate-50">
          Take / upload photo
          <input type="file" accept="image/*" capture="environment" className="sr-only" onChange={(e) => e.target.files?.[0] && void upload(e.target.files[0])} />
        </label>
        <Button variant="secondary" loading={aiBusy} disabled={!product.images.length} onClick={() => void suggest()}>
          Suggest description with AI
        </Button>
      </div>
      {aiErr ? <p role="alert" className="mt-2 text-sm text-red-600">{aiErr}</p> : null}
      {ai ? (
        <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm">
          <p className="font-medium">{ai.shortName}</p>
          <p>{ai.description}</p>
          <p className="text-xs text-slate-600">Tags: {ai.tags.join(", ")} · confidence {Math.round(ai.confidence * 100)}%</p>
          <p className="mt-1 text-xs text-slate-600">AI suggestion — check it before saving.</p>
          <div className="mt-2 flex gap-2">
            <Button size="sm" onClick={() => { onApplyAi(ai.description); setAi(null); }}>
              Use description
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setAi(null)}>
              Discard
            </Button>
          </div>
        </div>
      ) : null}
    </Card>
  );
}
