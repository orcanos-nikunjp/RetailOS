import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "@/api-client/client";
import type { Lookup } from "@/api-client/types";
import { formatINR, formatQty } from "@/lib/money";
import { Input } from "./ui/Field";
import { Loading } from "./ui/States";

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}

export function variantLabel(attrs: Record<string, unknown>): string {
  return Object.values(attrs).filter(Boolean).join(" / ");
}

/** Search items by name, item code, style code or brand (POS-02, F2). */
export function ItemSearch({ onPick, autoFocus }: { onPick: (item: Lookup) => void; autoFocus?: boolean }) {
  const [q, setQ] = useState("");
  const dq = useDebounced(q.trim());
  const results = useQuery({
    queryKey: ["search-items", dq],
    queryFn: () => api.get<Lookup[]>("/search/items", { q: dq, limit: 20 }),
    enabled: dq.length >= 2,
  });
  return (
    <div className="space-y-2">
      <Input
        autoFocus={autoFocus}
        aria-label="Search items"
        placeholder="Name, item code or brand"
        value={q}
        onChange={(e) => setQ(e.target.value)}
      />
      {results.isFetching ? <Loading label="Searching…" /> : null}
      {results.data?.length === 0 ? <p className="text-sm text-slate-500">No items match “{dq}”.</p> : null}
      <ul className="max-h-80 divide-y overflow-y-auto">
        {results.data?.map((r) => (
          <li key={r.variant.id}>
            <button
              type="button"
              className="flex w-full items-center justify-between gap-2 px-2 py-2 text-left hover:bg-slate-50"
              onClick={() => onPick(r)}
            >
              <span>
                <span className="font-medium">{r.productName}</span>{" "}
                <span className="text-slate-500">{variantLabel(r.variant.variantAttributes)}</span>
                <span className="block text-xs text-slate-500">
                  {r.variant.itemCode}
                  {r.variant.onHand != null ? ` · ${formatQty(r.variant.onHand)} in stock` : ""}
                </span>
              </span>
              <span className="tabular-nums">{formatINR(r.variant.sellingPrice)}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
