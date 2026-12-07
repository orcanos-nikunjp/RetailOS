import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { ApiError, api, newIdempotencyKey } from "@/api-client/client";
import type { Lookup, Receipt, Supplier } from "@/api-client/types";
import { useAuth } from "@/app/auth";
import { CameraScanner } from "@/components/CameraScanner";
import { ItemSearch, variantLabel } from "@/components/ItemSearch";
import { Button } from "@/components/ui/Button";
import { Card, PageHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Input, Select } from "@/components/ui/Field";
import { formatINR } from "@/lib/money";
import { scanError, scanOk } from "@/lib/scanFeedback";

interface Row {
  item: Lookup;
  qty: string;
  unitCost: string;
}

/** Goods receipt by scanning or searching (INV-01..INV-04). */
export function IntakePage() {
  const { me } = useAuth();
  const suppliers = useQuery({ queryKey: ["suppliers"], queryFn: () => api.get<Supplier[]>("/suppliers") });
  const [supplierId, setSupplierId] = useState("");
  const [supplierInvoiceNo, setSupplierInvoiceNo] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [code, setCode] = useState("");
  const [camera, setCamera] = useState(false);
  const [search, setSearch] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<Receipt | null>(null);
  const [busy, setBusy] = useState(false);
  const key = useRef(newIdempotencyKey());

  const add = (item: Lookup) => {
    setRows((rs) => {
      const i = rs.findIndex((r) => r.item.variant.id === item.variant.id);
      if (i >= 0) return rs.map((r, j) => (j === i ? { ...r, qty: String(Number(r.qty) + 1) } : r));
      return [{ item, qty: "1", unitCost: item.variant.costPrice ?? "" }, ...rs];
    });
  };

  const lookup = async (value: string) => {
    setError(null);
    try {
      add(await api.get<Lookup>(`/lookup/barcode/${encodeURIComponent(value)}`));
      scanOk();
    } catch (e) {
      scanError();
      setError(e instanceof ApiError && e.status === 404 ? `No item with barcode ${value}. Create the product first.` : e instanceof Error ? e.message : "Lookup failed");
    }
  };

  const save = async (printLabels: boolean) => {
    setError(null);
    if (!rows.length) return setError("Scan at least one item");
    const bad = rows.find((r) => !(Number(r.qty) > 0));
    if (bad) return setError(`Quantity for ${bad.item.productName} must be more than zero`);
    setBusy(true);
    try {
      const receipt = await api.post<Receipt>(
        "/goods-receipts",
        {
          supplierId: supplierId || null,
          supplierInvoiceNo: supplierInvoiceNo || null,
          lines: rows.map((r) => ({ variantId: r.item.variant.id, qty: r.qty, unitCost: r.unitCost || null })),
        },
        { idempotencyKey: key.current },
      );
      if (printLabels) {
        await api
          .post("/labels:print", { receiptId: receipt.id, items: rows.map((r) => ({ variantId: r.item.variant.id, quantity: Math.ceil(Number(r.qty)) })) })
          .catch((e: Error) => setError(`Stock saved, but labels did not print: ${e.message}`));
      }
      setDone(receipt);
      setRows([]);
      key.current = newIdempotencyKey();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <PageHeader title="Stock intake" />
      {done ? (
        <p role="status" className="rounded-lg bg-green-50 p-3 text-green-800">
          Receipt #{done.number} saved — {done.lines.length} items{me?.canSeeCost ? `, cost ${formatINR(done.totalCost)}` : ""}.
        </p>
      ) : null}
      <Card>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-sm">
            Supplier
            <Select value={supplierId} onChange={(e) => setSupplierId(e.target.value)}>
              <option value="">—</option>
              {suppliers.data?.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </Select>
          </label>
          <label className="text-sm">
            Supplier invoice no.
            <Input value={supplierInvoiceNo} onChange={(e) => setSupplierInvoiceNo(e.target.value)} />
          </label>
        </div>
      </Card>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (code.trim()) void lookup(code.trim());
          setCode("");
        }}
      >
        <Input autoFocus className="max-w-sm" aria-label="Scan barcode" placeholder="Scan barcode" value={code} onChange={(e) => setCode(e.target.value)} />
        <Button type="submit">Add</Button>
        <Button variant="secondary" onClick={() => setCamera((c) => !c)}>
          📷 Camera
        </Button>
        <Button variant="secondary" onClick={() => setSearch(true)}>
          Search
        </Button>
      </form>
      {camera ? <CameraScanner onScan={(c) => void lookup(c)} onClose={() => setCamera(false)} /> : null}
      {error ? <p role="alert" className="text-red-600">{error}</p> : null}
      {rows.length ? (
        <Card title={`${rows.length} items`}>
          <table className="min-w-full text-sm">
            <thead className="text-left text-slate-600">
              <tr>
                <th>Item</th>
                <th>Qty</th>
                {me?.canSeeCost ? <th>Unit cost</th> : null}
                <th />
              </tr>
            </thead>
            <tbody className="divide-y">
              {rows.map((r, i) => (
                <tr key={r.item.variant.id}>
                  <td className="py-2">
                    {r.item.productName} <span className="text-slate-500">{variantLabel(r.item.variant.variantAttributes)}</span>
                    <div className="text-xs text-slate-500">{r.item.variant.itemCode}</div>
                  </td>
                  <td>
                    <Input aria-label={`Quantity of ${r.item.variant.itemCode}`} className="w-20 py-1" inputMode="decimal" value={r.qty} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, qty: e.target.value } : x)))} />
                  </td>
                  {me?.canSeeCost ? (
                    <td>
                      <Input aria-label={`Cost of ${r.item.variant.itemCode}`} className="w-24 py-1" inputMode="decimal" value={r.unitCost} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, unitCost: e.target.value } : x)))} />
                    </td>
                  ) : null}
                  <td>
                    <Button size="sm" variant="ghost" onClick={() => setRows(rows.filter((_, j) => j !== i))}>
                      ✕
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-3 flex gap-2">
            <Button loading={busy} onClick={() => void save(false)}>
              Save receipt
            </Button>
            <Button variant="secondary" loading={busy} onClick={() => void save(true)}>
              Save and print labels
            </Button>
          </div>
        </Card>
      ) : null}
      <Dialog open={search} onOpenChange={setSearch} title="Find an item" wide>
        <ItemSearch autoFocus onPick={(i) => { add(i); setSearch(false); }} />
      </Dialog>
    </div>
  );
}
