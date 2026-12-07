import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "@/api-client/client";
import type { StockRow } from "@/api-client/types";
import { useAuth } from "@/app/auth";
import { Button } from "@/components/ui/Button";
import { Badge, PageHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Input, Select } from "@/components/ui/Field";
import { QueryState } from "@/components/ui/States";
import { Table } from "@/components/ui/Table";
import { formatQty } from "@/lib/money";

const REASONS = ["DAMAGE", "LOSS", "FOUND", "SAMPLE", "CORRECTION"];

/** Stock on hand with low-stock filter and adjustments (INV-05, INV-06). */
export function StockPage() {
  const [params, setParams] = useSearchParams();
  const lowOnly = params.get("low") === "1";
  const [filter, setFilter] = useState("");
  const [adjust, setAdjust] = useState<StockRow | null>(null);
  const { can } = useAuth();
  const q = useQuery({ queryKey: ["stock", lowOnly], queryFn: () => api.get<StockRow[]>("/stock", { low_only: lowOnly }) });
  return (
    <div>
      <PageHeader title="Stock" />
      <div className="mb-3 flex flex-wrap gap-3">
        <Input className="max-w-xs" aria-label="Filter by item code" placeholder="Filter by item code" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={lowOnly} onChange={(e) => setParams(e.target.checked ? { low: "1" } : {})} /> Low stock only
        </label>
      </div>
      <QueryState query={q} isEmpty={(d) => d.length === 0} empty={lowOnly ? "Nothing is below its reorder level." : "No stock yet."}>
        {(rows) => (
          <Table
            rows={rows.filter((r) => r.itemCode.toLowerCase().includes(filter.toLowerCase())).slice(0, 500)}
            rowKey={(r) => r.variantId}
            columns={[
              { key: "code", header: "Item code", render: (r) => r.itemCode },
              { key: "on", header: "On hand", align: "right", render: (r) => formatQty(r.onHand) },
              { key: "re", header: "Reorder at", align: "right", render: (r) => formatQty(r.reorderLevel) },
              { key: "low", header: "", render: (r) => (r.low ? <Badge tone="red">low</Badge> : null) },
              {
                key: "act",
                header: "",
                render: (r) =>
                  can("inventory.adjust") ? (
                    <Button size="sm" variant="secondary" onClick={() => setAdjust(r)}>
                      Adjust
                    </Button>
                  ) : null,
              },
            ]}
          />
        )}
      </QueryState>
      {adjust ? <AdjustDialog row={adjust} onClose={() => setAdjust(null)} /> : null}
    </div>
  );
}

function AdjustDialog({ row, onClose }: { row: StockRow; onClose: () => void }) {
  const qc = useQueryClient();
  const [qty, setQty] = useState("");
  const [reason, setReason] = useState("DAMAGE");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!/^-?\d+(\.\d{1,3})?$/.test(qty) || Number(qty) === 0) return setErr("Enter a quantity like -2 (remove) or 3 (add)");
    try {
      await api.post("/stock-adjustments", { variantId: row.variantId, qty, reasonCode: reason, note: note || null });
      await qc.invalidateQueries({ queryKey: ["stock"] });
      onClose();
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : "Failed");
    }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={`Adjust ${row.itemCode}`} description={`On hand: ${formatQty(row.onHand)}`}>
      <form onSubmit={submit} className="space-y-3">
        <Input autoFocus aria-label="Quantity change" placeholder="-2 or 3" value={qty} onChange={(e) => setQty(e.target.value)} />
        <Select aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)}>
          {REASONS.map((r) => (
            <option key={r}>{r}</option>
          ))}
        </Select>
        <Input aria-label="Note" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        {err ? <p role="alert" className="text-sm text-red-600">{err}</p> : null}
        <Button type="submit">Save adjustment</Button>
      </form>
    </Dialog>
  );
}
