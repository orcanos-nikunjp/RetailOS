import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "@/api-client/client";
import type { Category, Page, ProductSummary } from "@/api-client/types";
import { AuthImage } from "@/components/AuthImage";
import { useDebounced } from "@/components/ItemSearch";
import { Button } from "@/components/ui/Button";
import { Badge, PageHeader } from "@/components/ui/Card";
import { Input, Select } from "@/components/ui/Field";
import { QueryState } from "@/components/ui/States";
import { Table } from "@/components/ui/Table";
import { useT } from "@/i18n/i18n";

export function useCategories() {
  return useQuery({ queryKey: ["categories"], queryFn: () => api.get<Category[]>("/categories"), staleTime: 300_000 });
}

export function ProductsPage() {
  const t = useT();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const [inactive, setInactive] = useState(false);
  const [cursor, setCursor] = useState<string | null>(null);
  const dq = useDebounced(q.trim());
  const cats = useCategories();
  const list = useQuery({
    queryKey: ["products", dq, cat, inactive, cursor],
    queryFn: () => api.get<Page<ProductSummary>>("/products", { q: dq, category_id: cat, include_inactive: inactive, limit: 50, cursor }),
  });
  const catName = (id: string) => cats.data?.find((c) => c.id === id)?.name ?? "";
  return (
    <div>
      <PageHeader
        title={`${t("term.product")}s`}
        actions={
          <Link to="/products/new">
            <Button>New {t("term.product").toLowerCase()}</Button>
          </Link>
        }
      />
      <div className="mb-3 flex flex-wrap gap-2">
        <Input className="max-w-xs" aria-label="Search products" placeholder="Search name, style code, brand" value={q} onChange={(e) => { setQ(e.target.value); setCursor(null); }} />
        <Select className="max-w-xs" aria-label="Category" value={cat} onChange={(e) => { setCat(e.target.value); setCursor(null); }}>
          <option value="">All categories</option>
          {cats.data?.map((c) => (
            <option key={c.id} value={c.id}>
              {"— ".repeat(c.level)}
              {c.name}
            </option>
          ))}
        </Select>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={inactive} onChange={(e) => setInactive(e.target.checked)} /> Show inactive
        </label>
      </div>
      <QueryState query={list} isEmpty={(d) => d.items.length === 0} empty="No products yet — add your first one.">
        {(d) => (
          <>
            <Table
              rows={d.items}
              rowKey={(r) => r.id}
              onRowClick={(r) => nav(`/products/${r.id}`)}
              columns={[
                { key: "img", header: "", render: (r) => <AuthImage src={r.mainThumbnailUrl} alt={r.name} className="size-10 rounded object-cover" /> },
                { key: "code", header: "Style code", render: (r) => r.styleCode },
                { key: "name", header: "Name", render: (r) => <>{r.name} {r.isActive ? null : <Badge>inactive</Badge>}</> },
                { key: "brand", header: "Brand", render: (r) => r.brand ?? "" },
                { key: "cat", header: "Category", render: (r) => catName(r.categoryId) },
                { key: "variants", header: "Variants", align: "right", render: (r) => r.variantCount },
              ]}
            />
            {d.nextCursor ? (
              <Button variant="secondary" className="mt-3" onClick={() => setCursor(d.nextCursor ?? null)}>
                Next page
              </Button>
            ) : null}
          </>
        )}
      </QueryState>
    </div>
  );
}
